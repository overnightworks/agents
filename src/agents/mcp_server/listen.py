"""The person front's ``subscriptions/listen``: changes per verified principal, a level trigger.

A notification only says that something changed: the client reads the resource or the tool list
afterwards, so a lost, repeated or late one leaves no stale state. An app calls
``ResourceChanges.changed`` or ``tools_changed`` only after the change is visible to a read. Both
publish an address through the place store; every pod, the publishing one included, delivers it
from its subscription to its open streams. Every open stream keeps its own pending pulses,
coalesced: a pending tools notice goes ahead of the resource pulses, which go out in arrival
order. That is why several streams of one principal each receive a change and no overflow policy
exists.

The SDK's ``ListenHandler`` checks no principal, so this module owns the handler. It registers
its stream first, so a change while the acknowledgement is being built is kept, and it checks
every pulse against ``MemberResources.current`` when the pulse is drained, queued pulses included,
so a removal ends delivery during an open stream. ``current`` therefore runs once per pulse and
must be cheap, and the check is not at the socket: after a removal up to two already-checked
URI-only frames can still reach a client that stalled, so a host relies on the read for
revocation, not on the absence of a pulse. A port that raises at the acknowledgement answers
``-32603`` with one fixed text, one that raises later ends the stream with the completion, and
both log only the exception's type.

A listen needs a streaming ``Accept``, else the front answers ``406``. A requested URI that
``current`` does not hold when the listen opens is not honored on that stream and the
acknowledgement leaves it out, so a runner that listens on one place before its seat appears
listens again once it does; a listen on ``STANDING_URI`` also covers the window or view of a place
that appears later, and receives the pulses of every place window or view ``current`` holds. A
stream ends after ``LISTEN_BOUND_SECONDS`` with a completion result carrying the subscription id.

A runner listens with ``resourceSubscriptions``, waits for the acknowledgement (the first frame,
which holds the honored URIs), retains what arrives and only then reads, so a change in a gap
between streams is never lost. A stream cut without a completion is ``SubscriptionLost`` at the
SDK's client; after that or a completion the runner listens again and reads again once
acknowledged. The SDK's ``Client.listen`` holds no task group, so whatever the runner's own loop
body raises arrives bare at its ``yield``: a runner that maps the stream's failures maps only the
stream's own, which are the opening, ``SubscriptionLost`` during iteration and its deadline.

Whether a principal listens lives in the place store, not in a pod: a stream that honored a URI is
recorded there with a deadline, and every pod's lapse service turns an ended stream's answer to no.
A pod that dies leaves a stale yes for at most ``LISTEN_BOUND_SECONDS`` plus
``LISTEN_ALLOWANCE_SECONDS`` plus the lapse's latency; after a Redis restart without persistence
every answer is no until each runner's next listen, at most ``LISTEN_BOUND_SECONDS`` away. The
answer reads what the stream's acknowledgement honored and does not re-check the member's current
resources, so a removal turns it no only once the stream has ended and the allowance has passed.
It says nothing of whether the member still holds its account and its places, which is the app's
own record: an app combines the answer with that record.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable, Collection, Sequence
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from typing import Any, Final
from uuid import uuid4

import anyio
from logline import StepTimer
from mcp.server.context import ServerRequestContext
from mcp.shared.subscriptions import (
    SUBSCRIPTION_ID_META_KEY,
    ResourceUpdated,
    ToolsListChanged,
    event_to_notification,
)
from mcp_types import (
    ErrorData,
    ServerNotification,
    SubscriptionFilter,
    SubscriptionsAcknowledgedNotification,
    SubscriptionsAcknowledgedNotificationParams,
    SubscriptionsListenRequestParams,
    SubscriptionsListenResult,
)

from agents.background import background_service
from agents.mcp_server.asgi import LISTEN_METHOD
from agents.mcp_server.logger_name import LOGGER_NAME
from agents.mcp_server.person_request import Caller
from agents.mcp_server.place_store import (
    ListeningTurn,
    PlaceSignal,
    PlaceStore,
    PlaceStoreError,
    ResourceChange,
    ToolsChange,
    failure_type,
    store_step,
)
from agents.mcp_server.resources import MemberResources, failure_answer, served_uris
from agents.member import (
    LISTEN_ALLOWANCE_SECONDS,
    LISTEN_BOUND_SECONDS,
    STANDING_URI,
    place_ref_from_view_uri,
    place_ref_from_window_uri,
)
from agents.turn import Principal

_LOG: Final = logging.getLogger(LOGGER_NAME)

LAPSE_POLL_SECONDS: Final = 1
_END_CAP_SECONDS: Final = 5
_SUBSCRIPTION_READY_WITHIN: Final = timedelta(seconds=10)
_HOLDS_OPEN: Final = timedelta(seconds=LISTEN_BOUND_SECONDS + LISTEN_ALLOWANCE_SECONDS)
_HOLDS_ENDED: Final = timedelta(seconds=LISTEN_ALLOWANCE_SECONDS)

type _Pulse = ResourceUpdated | ToolsListChanged


class _ListenStream:
    """One listen stream: its pending pulses, a repeated one staying once at its first arrival,
    and what it honors from its acknowledgement on: URIs, and whether the tool list.

    ``identity`` names it in the place store; ``recorded`` is set before the store is asked to
    record it, because a call that failed may have committed.
    """

    def __init__(self) -> None:
        self.identity = uuid4().hex
        self.recorded = False
        self._pulses: dict[_Pulse, None] = {}
        self._arrived = anyio.Event()
        self._honored: dict[str, None] = {}
        self._honors_tools = False
        self._ended = False

    def add(self, pulse: _Pulse) -> None:
        self._pulses[pulse] = None
        self._arrived.set()

    def end(self) -> None:
        self._ended = True
        self._arrived.set()

    @property
    def ended(self) -> bool:
        return self._ended

    async def next(self) -> _Pulse | None:
        """The pending tools notice, which goes ahead of every resource pulse and goes ahead again
        when it arrives again, else the oldest pending pulse; ``None`` once the stream was ended."""
        while not self._pulses and not self._ended:
            await self._arrived.wait()
            self._arrived = anyio.Event()
        if self._ended:
            return None
        notice = ToolsListChanged()
        pulse = notice if notice in self._pulses else next(iter(self._pulses))
        del self._pulses[pulse]
        return pulse

    def resync(self) -> None:
        """Pulses everything the stream honored: each URI, and the tool list if it honored that."""
        for uri in self._honored:
            self.add(ResourceUpdated(uri))
        if self._honors_tools:
            self.add(ToolsListChanged())

    @property
    def honored(self) -> Collection[str]:
        return self._honored.keys()

    @property
    def honors_tools(self) -> bool:
        return self._honors_tools

    def honor(self, uris: Collection[str], *, tools: bool) -> None:
        self._honored = dict.fromkeys(uris)
        self._honors_tools = tools


class ResourceChanges:
    """How an app says that a member's resource or tool offer changed; no argument of a request
    reaches it.

    ``changed`` and ``tools_changed`` publish through the place store and raise
    ``PlaceStoreError`` when it fails; the change is then uncertain to have reached the other pods,
    and a member sees it at the next listen's read. The front enters ``following`` in its own
    ``running()``.

    ``listens_to`` and ``listeners`` read the place store on every pod alike and raise
    ``PlaceStoreError`` when it fails; a host that gets the error does not offer the agent. An app
    that offers an agent only while it can answer an invitation asks for ``STANDING_URI``; several
    streams of one principal count while any of them counts.

    ``listening_changed`` is called with the principal, the URI and the new answer whenever
    it turns: with ``True`` on the request task whose acknowledgement turned it to yes, and, on
    every pod, with the turn's direction on the signal task. The signal-task calls follow the
    store's turns in order and miss none while the subscription stands; the request-task ``True``
    is an early copy and may come before an older ``False``. A direction may repeat, so a host
    applies it idempotently, and it is called for every URI the acknowledgement honored, so a host
    picks the ones it offers on. A host's state follows the signal-task calls. A host rebuilds
    its view from ``listeners`` when ``listening_resynced`` is called, after every confirmed
    subscription, and applies the calls that arrive during the rebuild after it. Neither callable
    may block, a host schedules its own work from it; an exception of either writes
    ``host_callback.failed`` by type and never reaches a listen.

    Every call of the store is one timed line (``place_publish.ended``,
    ``listen_acknowledgement.ended``, ``listen_end.ended``, ``listening_lookup.ended``,
    ``listeners_lookup.ended``); ``listening.opened`` is written once by the pod whose
    acknowledgement turned a URI to yes and ``listening.lapsed`` once by the pod whose lapse
    turned it to no. No line carries a URI or content.
    """

    def __init__(
        self,
        store: PlaceStore,
        *,
        listening_changed: Callable[[Principal, str, bool], None] | None = None,
        listening_resynced: Callable[[], None] | None = None,
    ) -> None:
        self._store = store
        self._origin = uuid4().hex
        self._streams: dict[Principal, set[_ListenStream]] = {}
        self._listening_changed = listening_changed
        self._listening_resynced = listening_resynced
        self._ending: set[asyncio.Task[None]] = set()
        self._dead = False
        self._listens_ended = False
        self._confirmed = False

    async def changed(self, recipient: Principal, uri: str) -> None:
        """Signal every registered stream of the recipient on every pod; a stream that has ended
        and waits out its allowance never reads the pulse.

        Runs on the front's event loop or through ``anyio.from_thread.run``, and only after the
        change is visible to the read.
        """
        async with store_step(StepTimer("place_publish.ended", _LOG), signal_kind="resource"):
            await self._store.publish(ResourceChange(recipient, uri, self._origin))

    async def tools_changed(self, recipient: Principal) -> None:
        """Signal every registered stream of the recipient on every pod that the tools offered to
        it changed; only a stream that honored ``toolsListChanged`` writes it.

        Runs on the front's event loop or through ``anyio.from_thread.run``, and only after the new
        offer is visible to ``offered_tools``.

        A publish that starts after another one's await has returned reaches the recipient's
        streams on every pod after it. A stream writes its pending tools notice ahead of its
        pending resource pulses, so a host whose change moves a member's offer awaits this call to
        its end before it starts the ``changed`` of the same change. Not ordered: publishes that
        are not run one after another, a resource pulse already taken for writing when the notice
        arrives, and a notice lost to a ``PlaceStoreError``.

        A stream sends its resource pulses by first arrival, a repeated URI keeping its first place.
        A runner that keeps its list lists tools again when a notice arrives during a turn and after
        a call answers ``the tool is not offered now``.
        """
        async with store_step(StepTimer("place_publish.ended", _LOG), signal_kind="tools"):
            await self._store.publish(ToolsChange(recipient, self._origin))

    @property
    def dead(self) -> bool:
        """Whether the front is dead: the subscription failed for good, so that no change arrives
        any more, or the lapse service ended unexpectedly, so that no lapse turns an answer to no
        any more. A host fails its liveness probe while this is true, so that its platform restarts
        the pod."""
        return self._dead

    @asynccontextmanager
    async def following(self) -> AsyncGenerator[None, None]:
        """The store's subscription for as long as the block runs.

        Yields once the store confirmed the subscription, within ``_SUBSCRIPTION_READY_WITHIN``,
        and raises ``PlaceStoreError`` if it is refused or not confirmed by then. A failure after
        it writes ``place_subscription.failed`` with the type of the cause, ends every open stream
        and turns ``dead``; the block stays entered. The subscription runs outside the SDK
        manager's task group, so its failure never reaches one. A task serves the place store's
        lapses, about every ``LAPSE_POLL_SECONDS``, until the block ends; the store rides out its
        own outages and refusals. An exception that is no failure of the store ends the task with
        one ``listen_lapse_service.stopped`` error line, is not retried, and turns ``dead`` like a
        subscription that failed for good: a pod whose lapses stopped would answer ``listens_to``
        yes for streams that are gone.

        The exit waits for the ends of listens still in flight, each capped at ``_END_CAP_SECONDS``.
        A second cancellation stops that wait at once, and a stream whose end is then not recorded
        lapses by its open deadline: ``LISTEN_BOUND_SECONDS`` plus ``LISTEN_ALLOWANCE_SECONDS``.
        """
        async with self._store.following(
            on_resync=self._resubscribed,
            on_signal=self._received,
            on_failed=self._die,
            ready_within=_SUBSCRIPTION_READY_WITHIN,
        ):
            try:
                async with background_service(
                    partial(
                        self._store.serve_stream_lapses,
                        self._lapsed,
                        every=timedelta(seconds=LAPSE_POLL_SECONDS),
                    ),
                    on_stopped=self._lapse_service_stopped,
                ):
                    yield
            finally:
                if self._ending:
                    await asyncio.wait(tuple(self._ending))

    def _lapse_service_stopped(self, failure: Exception) -> None:
        _LOG.error(
            "listen_lapse_service.stopped",
            extra={"error_type": failure_type(failure)},
            exc_info=failure,
        )
        self._turn_dead()

    @staticmethod
    def _lapsed(turn: ListeningTurn) -> None:
        _LOG.info("listening.lapsed", extra={"sub": turn.principal.sub})

    def _resubscribed(self) -> None:
        self._resync()
        self._resynced()
        if self._confirmed:
            _LOG.info("place_subscription.renewed", extra={"stream_count": self._stream_count()})
        self._confirmed = True

    def _received(self, event: PlaceSignal | ListeningTurn) -> None:
        if isinstance(event, ListeningTurn):
            self._signal(event.principal, event.uri, listens=event.listens)
        else:
            self._deliver(event)

    def _deliver(self, signal: PlaceSignal) -> None:
        pulse: _Pulse
        if isinstance(signal, ResourceChange):
            pulse = ResourceUpdated(signal.uri)
        else:
            pulse = ToolsListChanged()
        for stream in self._streams.get(signal.principal, ()):
            stream.add(pulse)

    def _resync(self) -> None:
        for streams in self._streams.values():
            for stream in streams:
                stream.resync()

    def _stream_count(self) -> int:
        return sum(len(streams) for streams in self._streams.values())

    def _die(self, failure: Exception) -> None:
        _LOG.error("place_subscription.failed", extra={"error_type": failure_type(failure)})
        self._turn_dead()

    def end_listens(self) -> None:
        """Completes every open listen of this pod as at ``LISTEN_BOUND_SECONDS``, one not yet
        acknowledged included, and every listen that arrives later at once, never recorded as
        listening; the front stays alive and answers every other request. There is no way back.

        A host calls it on the front's event loop when its stop begins, and its server must refuse
        new connections right after it, else a member can listen here again at once. Each recorded
        listen's end is recorded as at the time limit, so the member still counts as listening for
        ``LISTEN_ALLOWANCE_SECONDS``, in which it listens again on another pod.
        """
        self._listens_ended = True
        for streams in self._streams.values():
            for stream in streams:
                stream.end()

    def _turn_dead(self) -> None:
        self._dead = True
        self.end_listens()

    async def listens_to(self, principal: Principal, uri: str) -> bool:
        """Whether a stream of the principal on any pod honored the URI and has not lapsed.

        A stream not yet acknowledged and one honoring only other URIs do not count; the URI
        asked is compared as it is, so a place window is not the standing, and a stream that honored
        only the tool list counts for no URI. A stream lapses ``LISTEN_ALLOWANCE_SECONDS`` after it
        ends, at the next lapse round. Raises ``PlaceStoreError`` when the store fails.
        """
        async with store_step(StepTimer("listening_lookup.ended", _LOG)):
            return await self._store.listens_to(principal, uri)

    async def listeners(self, uri: str) -> frozenset[Principal]:
        """The principals for whom ``listens_to`` answers yes for the URI. Raises
        ``PlaceStoreError`` when the store fails."""
        async with store_step(StepTimer("listeners_lookup.ended", _LOG)) as step:
            principals = await self._store.listeners(uri)
            step.add(principal_count=len(principals))
            return principals

    @asynccontextmanager
    async def opened(self, recipient: Principal) -> AsyncGenerator[_ListenStream, None]:
        """One stream for as long as it is open; one that was recorded in the place store is ended
        there when the block ends, cancelled or not."""
        stream = _ListenStream()
        if self._listens_ended:
            stream.end()
        self._streams.setdefault(recipient, set()).add(stream)
        try:
            yield stream
        finally:
            self._forget(recipient, stream)
            if stream.recorded:
                await self._end_record(stream)

    async def acknowledged(
        self,
        recipient: Principal,
        stream: _ListenStream,
        honored: Collection[str],
        *,
        tools: bool,
    ) -> None:
        """The stream honors the URIs, and the tool list when ``tools``, from now on: a stream
        that honored a URI is recorded in the place store first, and the answers it turned to yes
        are called here, on the request task.

        Raises ``PlaceStoreError`` when the store fails; the stream then honors nothing and the
        record may exist, which its end lapses.
        """
        turned: frozenset[str] = frozenset()
        if honored:
            stream.recorded = True
            async with store_step(
                StepTimer("listen_acknowledgement.ended", _LOG), uri_count=len(honored)
            ) as step:
                step.handled()
                turned = await self._store.acknowledged(
                    stream.identity, recipient, honored, _HOLDS_OPEN
                )
                step.add(turned_count=len(turned))
        stream.honor(honored, tools=tools)
        for uri in honored:
            if uri in turned:
                _LOG.info("listening.opened", extra={"sub": recipient.sub})
                self._signal(recipient, uri, listens=True)

    async def _end_record(self, stream: _ListenStream) -> None:
        """Ends the stream in the store in a task of its own, so a cancellation of the listen
        never cuts it; its failure is its line."""
        ending = asyncio.create_task(self._end_in_store(stream))
        self._ending.add(ending)
        ending.add_done_callback(self._ending.discard)
        await asyncio.shield(ending)

    async def _end_in_store(self, stream: _ListenStream) -> None:
        with suppress(PlaceStoreError, TimeoutError):  # the failed line is the record
            async with store_step(StepTimer("listen_end.ended", _LOG)) as step:
                step.handled()
                await asyncio.wait_for(
                    self._store.ended(stream.identity, _HOLDS_ENDED), _END_CAP_SECONDS
                )

    def _forget(self, recipient: Principal, stream: _ListenStream) -> None:
        streams = self._streams[recipient]
        streams.discard(stream)
        if not streams:
            del self._streams[recipient]

    def _signal(self, recipient: Principal, uri: str, *, listens: bool) -> None:
        if (changed := self._listening_changed) is not None:
            _call_host("listening_changed", lambda: changed(recipient, uri, listens))

    def _resynced(self) -> None:
        if (resynced := self._listening_resynced) is not None:
            _call_host("listening_resynced", resynced)


def _call_host(name: str, call: Callable[[], None]) -> None:
    try:
        call()
    except Exception as failure:
        _LOG.error(
            "host_callback.failed", extra={"callback": name, "error_type": failure_type(failure)}
        )


def _wanted(uri: str, honored: Collection[str]) -> bool:
    """Its own URI was honored, or the standing was and the URI is a place window or view."""
    return uri in honored or (
        STANDING_URI in honored
        and (place_ref_from_window_uri(uri) is not None or place_ref_from_view_uri(uri) is not None)
    )


def _honored(requested: Sequence[str], readable: Collection[str]) -> list[str]:
    """The requested URIs the caller may read, in request order and without duplicates."""
    return list(dict.fromkeys(uri for uri in requested if uri in readable))


@dataclass(frozen=True)
class _Stream:
    """One request's stream, every frame carrying the subscription id the client chose."""

    context: ServerRequestContext[Any]

    @property
    def _meta(self) -> dict[str, Any]:
        return {SUBSCRIPTION_ID_META_KEY: self.context.request_id}

    async def acknowledge(self, honored: Sequence[str], *, tools: bool) -> None:
        await self._send(
            SubscriptionsAcknowledgedNotification(
                params=SubscriptionsAcknowledgedNotificationParams(
                    notifications=SubscriptionFilter(
                        tools_list_changed=True if tools else None,
                        resource_subscriptions=list(honored) or None,
                    ),
                    _meta=self._meta,
                )
            )
        )

    async def pulse(self, pulse: _Pulse) -> None:
        await self._send(event_to_notification(pulse, self._meta))

    def completed(self) -> SubscriptionsListenResult:
        return SubscriptionsListenResult(_meta=self._meta)

    async def _send(
        self, notification: ServerNotification | SubscriptionsAcknowledgedNotification
    ) -> None:
        await self.context.session.send_notification(
            notification, related_request_id=self.context.request_id
        )


async def _deliver(
    resources: MemberResources,
    caller: Caller,
    open_stream: _ListenStream,
    stream: _Stream,
) -> None:
    """Writes each wanted pulse, a resource's only while the caller may still read it, until a
    port failure or the end of the stream ends it."""
    while (pulse := await open_stream.next()) is not None:
        if isinstance(pulse, ToolsListChanged):
            if open_stream.honors_tools:
                await stream.pulse(pulse)
            continue
        if not _wanted(pulse.uri, open_stream.honored):
            continue
        try:
            still_readable = pulse.uri in await served_uris(resources, caller)
        except Exception as failure:
            failure_answer(LISTEN_METHOD, failure)
            return
        if still_readable:
            await stream.pulse(pulse)


async def on_subscriptions_listen(
    resources: MemberResources,
    changes: ResourceChanges,
    caller: Caller,
    context: ServerRequestContext[Any],
    params: SubscriptionsListenRequestParams,
    *,
    announces_tools: bool,
) -> SubscriptionsListenResult | ErrorData:
    """One stream for the verified principal; it ends at ``LISTEN_BOUND_SECONDS``, or earlier when
    ``changes`` ends the listens, and one ended before its record is never recorded.

    ``toolsListChanged`` is honored when asked and ``announces_tools``; no other list-changed
    flag is. A stream that honored a URI is recorded in the place store before its
    acknowledgement is written, and a store that fails answers like a port that fails. No
    exception of the port reaches the SDK; a cancellation propagates.
    """
    stream = _Stream(context)
    async with changes.opened(caller.principal) as open_stream:
        with anyio.move_on_after(LISTEN_BOUND_SECONDS):
            if open_stream.ended:
                return stream.completed()
            try:
                readable = await served_uris(resources, caller)
            except Exception as failure:
                return failure_answer(LISTEN_METHOD, failure)
            honored = _honored(params.notifications.resource_subscriptions or (), readable)
            tools = announces_tools and params.notifications.tools_list_changed is True
            if open_stream.ended:
                return stream.completed()
            try:
                await changes.acknowledged(caller.principal, open_stream, honored, tools=tools)
            except PlaceStoreError as failure:
                return failure_answer(LISTEN_METHOD, failure)
            await stream.acknowledge(honored, tools=tools)
            await _deliver(resources, caller, open_stream, stream)
    return stream.completed()
