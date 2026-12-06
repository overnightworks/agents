"""The place store in memory, a test kit: for a host's tests.

A host imports it from this module; ``agents.mcp_server`` does not re-export it and no production
module outside the kit imports it.

``InMemoryPlaceStore`` is what every pod of an app shares: a ``ResourceChanges`` of each pod takes
the same instance, as the pods of a Redis app take the same server. Time is read from the clock the
store was given, by default the running loop's, so a virtual clock moves a stream's deadline and a
lease's expiry. It imports no store library.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable, Collection, Mapping
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Final, NoReturn
from uuid import uuid4

from agents.mcp_server.place_store import (
    LeaseRenewal,
    LeaseRoster,
    LeaseStanding,
    ListeningTurn,
    PlaceSignal,
    PlaceStoreError,
    loop_time,
)
from agents.member import LEASE_SECONDS, MemberFacts
from agents.turn import Principal

type _Event = PlaceSignal | ListeningTurn


class _Resync:
    """The store confirmed the subscription, the first time or after a reconnect."""


_RESYNC: Final = _Resync()
_LAPSE_RETRY_AFTER: Final = 5.0

type _Inbound = _Event | _Resync | Exception


@dataclass
class _StreamRecord:
    principal: Principal
    uris: frozenset[str]
    due: float


@dataclass
class _Lease:
    generation: str
    due: float
    facts: MemberFacts


@dataclass
class _Lapse:
    principal: Principal
    generation: str
    due: float


@dataclass
class _Follower:
    on_resync: Callable[[], None]
    on_signal: Callable[[_Event], None]
    on_failed: Callable[[Exception], None]
    inbox: asyncio.Queue[_Inbound] = field(default_factory=asyncio.Queue[_Inbound])


class InMemoryPlaceStore:
    """A ``PlaceStore`` whose signals, listen record and subscriptions live in this object.

    A subscription confirms as soon as it is entered, unless ``confirms_subscription`` is false:
    then none confirms until ``resubscribe``. A signal published before a subscription's
    confirmation is never handed to it, as a store drops what it sent before the subscription.
    ``resubscribe`` confirms every subscription again, as after a reconnect, and
    ``fail_subscriptions`` ends them for good; both let a test drive what a store does that no call
    asks for. ``hold_signals`` keeps every subscription from handling signals and turns until
    ``release_signals``, as a slow network does.

    It is also the ``LeaseRecord`` of the same app, under the protocol's contract, and keeps no
    timer: a lease expires when ``clock`` reads past its due time, ``clock`` being the running
    loop's time unless given. A lapse reaches ``serve_lapses`` only when ``lapse_due`` runs, a
    renewal replaces a lapsed lease, or ``end_lease`` ends one; a host's scheduler steps its clock
    to ``next_lapse_at()``, the earliest time a lapse is due, a retry after a handler raised
    included, and calls ``lapse_due()`` there. ``unsettle_roster`` makes ``live`` unsettled for one
    lease span, and ``lose_leases`` drops every lease and its facts without a lapse, after which a
    principal reads as holding without a generation for one lease span, as after a lost store.
    ``end_lease`` is for a host's tests; no production code ends a lease.

    The port's calls are async and this store waits for nothing in most of them, so those carry
    ``NOSONAR(S7503)``.
    """

    def __init__(
        self, *, confirms_subscription: bool = True, clock: Callable[[], float] = loop_time
    ) -> None:
        self._confirms_subscription = confirms_subscription
        self._now = clock
        self._leases: dict[Principal, _Lease] = {}
        self._lapses: list[_Lapse] = []
        self._settles_at = float("-inf")
        self._lapse_wake = asyncio.Event()
        self._streams: dict[str, _StreamRecord] = {}
        self._followers: list[_Follower] = []
        self._released = asyncio.Event()
        self._released.set()

    async def publish(self, signal: PlaceSignal) -> None:  # NOSONAR(S7503)
        self._broadcast(signal)

    @asynccontextmanager
    async def following(
        self,
        *,
        on_resync: Callable[[], None],
        on_signal: Callable[[PlaceSignal | ListeningTurn], None],
        on_failed: Callable[[Exception], None],
        ready_within: timedelta,
    ) -> AsyncGenerator[None]:
        if ready_within <= timedelta(0):
            raise ValueError("ready_within must be positive")
        follower = _Follower(on_resync, on_signal, on_failed)
        ready: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        entered = asyncio.Event()
        self._followers.append(follower)
        if self._confirms_subscription:
            follower.inbox.put_nowait(_RESYNC)
        following = asyncio.create_task(self._follow(follower, ready, entered))
        try:
            deadline = asyncio.timeout(ready_within.total_seconds())
            try:
                async with deadline:
                    await ready
            except TimeoutError as unconfirmed:
                if not deadline.expired():
                    raise
                raise PlaceStoreError(
                    f"the subscription was not confirmed within {ready_within}"
                ) from unconfirmed
            entered.set()
            yield
        finally:
            following.cancel()
            self._followers.remove(follower)
            with suppress(asyncio.CancelledError):
                await following

    async def acknowledged(  # NOSONAR(S7503)
        self, stream: str, principal: Principal, uris: Collection[str], holds_for: timedelta
    ) -> frozenset[str]:
        if stream in self._streams:
            return frozenset()
        turned = frozenset(uri for uri in uris if principal not in self._listeners(uri))
        due = self._now() + holds_for.total_seconds()
        self._streams[stream] = _StreamRecord(principal, frozenset(uris), due)
        for uri in sorted(turned):
            self._broadcast(ListeningTurn(principal, uri, listens=True))
        return turned

    async def ended(self, stream: str, holds_for: timedelta) -> None:  # NOSONAR(S7503)
        record = self._streams.get(stream)
        shortened = self._now() + holds_for.total_seconds()
        if record is not None and record.due > shortened:
            record.due = shortened

    async def listens_to(self, principal: Principal, uri: str) -> bool:  # NOSONAR(S7503)
        return principal in self._listeners(uri)

    async def listeners(self, uri: str) -> frozenset[Principal]:  # NOSONAR(S7503)
        return self._listeners(uri)

    async def serve_stream_lapses(
        self, lapsed: Callable[[ListeningTurn], None], *, every: timedelta
    ) -> NoReturn:
        while True:
            await asyncio.sleep(every.total_seconds())
            for turn in self._lapse_round():
                lapsed(turn)

    async def renew(  # NOSONAR(S7503)
        self, principal: Principal, facts: MemberFacts
    ) -> LeaseRenewal:
        self._queue_expired()
        held = self._running(principal)
        generation = uuid4().hex if held is None else held.generation
        self._leases[principal] = _Lease(generation, self._now() + LEASE_SECONDS, facts)
        return LeaseRenewal(started=held is None, generation=generation)

    async def facts(  # NOSONAR(S7503)
        self, principals: Collection[Principal]
    ) -> Mapping[Principal, MemberFacts]:
        running = {principal: self._running(principal) for principal in principals}
        return {principal: held.facts for principal, held in running.items() if held is not None}

    async def state(self, principal: Principal) -> LeaseStanding:  # NOSONAR(S7503)
        held = self._running(principal)
        if held is None:
            return LeaseStanding(holds=self._unsettled(), generation=None)
        return LeaseStanding(holds=True, generation=held.generation)

    async def live(self) -> LeaseRoster:  # NOSONAR(S7503)
        holders = frozenset(p for p in self._leases if self._running(p) is not None)
        return LeaseRoster(holders=holders, settled=not self._unsettled())

    async def serve_lapses(self, handle: Callable[[Principal, str], Awaitable[None]]) -> NoReturn:
        while True:
            lapse = self._take_due_lapse()
            if lapse is None:
                self._lapse_wake.clear()
                await self._lapse_wake.wait()
            else:
                await self._hand_over(lapse, handle)

    async def end_lease(self, principal: Principal, generation: str) -> bool:  # NOSONAR(S7503)
        """Ends the principal's lease now and hands its lapse over once, when ``generation`` is the
        running one, and answers whether it did; any other generation changes nothing."""
        held = self._running(principal)
        if held is None or held.generation != generation:
            return False
        del self._leases[principal]
        self._lapses.append(_Lapse(principal, generation, self._now()))
        self._lapse_wake.set()
        return True

    def lapse_due(self) -> None:
        """Hands every lapse due at the clock's reading to the callers serving."""
        self._queue_expired()
        self._lapse_wake.set()

    def next_lapse_at(self) -> float | None:
        """The earliest time a lapse is due on the clock, or ``None`` when no lease runs and no
        lapse waits; a time already past means ``lapse_due`` has a lapse to hand over."""
        due = [lease.due for lease in self._leases.values()]
        due.extend(lapse.due for lapse in self._lapses)
        return min(due, default=None)

    def unsettle_roster(self) -> None:
        self._settles_at = self._now() + LEASE_SECONDS

    def lose_leases(self) -> None:
        self._leases.clear()
        self._lapses.clear()
        self.unsettle_roster()

    def resubscribe(self) -> None:
        for follower in self._followers:
            follower.inbox.put_nowait(_RESYNC)

    def fail_subscriptions(self, failure: Exception) -> None:
        for follower in self._followers:
            follower.inbox.put_nowait(failure)

    def hold_signals(self) -> None:
        self._released.clear()

    def release_signals(self) -> None:
        self._released.set()

    def _running(self, principal: Principal) -> _Lease | None:
        held = self._leases.get(principal)
        return held if held is not None and held.due > self._now() else None

    def _unsettled(self) -> bool:
        return self._now() < self._settles_at

    def _queue_expired(self) -> None:
        expired = [
            (principal, lease)
            for principal, lease in self._leases.items()
            if lease.due <= self._now()
        ]
        for principal, lease in expired:
            del self._leases[principal]
            self._lapses.append(_Lapse(principal, lease.generation, lease.due))
            self._lapse_wake.set()

    def _take_due_lapse(self) -> _Lapse | None:
        for lapse in self._lapses:
            if lapse.due <= self._now():
                self._lapses.remove(lapse)
                return lapse
        return None

    async def _hand_over(
        self, lapse: _Lapse, handle: Callable[[Principal, str], Awaitable[None]]
    ) -> None:
        handed = False
        try:
            with suppress(Exception):
                await handle(lapse.principal, lapse.generation)
                handed = True
        finally:
            if not handed:
                lapse.due = self._now() + _LAPSE_RETRY_AFTER
                self._lapses.append(lapse)

    def _lapse_round(self) -> list[ListeningTurn]:
        """One round of ``serve_stream_lapses``; a test double overrides it to fail the round."""
        now = self._now()
        turns: list[ListeningTurn] = []
        for stream in [name for name, record in self._streams.items() if record.due <= now]:
            record = self._streams.pop(stream)
            for uri in sorted(record.uris):
                if record.principal not in self._listeners(uri):
                    turns.append(ListeningTurn(record.principal, uri, listens=False))
                    self._broadcast(turns[-1])
        return turns

    def _listeners(self, uri: str) -> frozenset[Principal]:
        return frozenset(r.principal for r in self._streams.values() if uri in r.uris)

    def _broadcast(self, event: _Event) -> None:
        for follower in self._followers:
            follower.inbox.put_nowait(event)

    async def _follow(
        self, follower: _Follower, ready: asyncio.Future[None], entered: asyncio.Event
    ) -> None:
        confirmed = False
        try:
            while True:
                event = await follower.inbox.get()
                if isinstance(event, Exception):
                    raise event
                if isinstance(event, _Resync):
                    confirmed = True
                    follower.on_resync()
                    if not ready.done():
                        ready.set_result(None)
                        await entered.wait()
                elif confirmed:
                    await self._released.wait()
                    follower.on_signal(event)
        except Exception as failure:
            if ready.done():
                follower.on_failed(failure)
            else:
                ready.set_exception(failure)
