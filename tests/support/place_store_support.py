"""Test builders around the in-memory ports: a place store a test drives by hand and one that fails
on demand, and a lapse service.

``DrivenPlaceStore`` is the package's ``InMemoryPlaceStore`` with the steps only this repository's
tests take; ``PlaceStoreFake`` adds the faults a suite makes it show. Time is the running loop's
unless given, so the virtual clock moves a stream's or a lease's deadline.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable, Collection, Mapping
from contextlib import asynccontextmanager, suppress
from datetime import timedelta
from functools import partial
from typing import Final, NoReturn

from agents.mcp_server.memory_place_store import InMemoryPlaceStore
from agents.mcp_server.place_store import (
    LeaseRecord,
    LeaseRenewal,
    LeaseRoster,
    LeaseStanding,
    ListeningTurn,
    ListenRecord,
    PlaceSignal,
    PlaceStoreError,
    loop_time,
)
from agents.member import MemberFacts
from agents.turn import Principal

ISSUER: Final = "https://issuer.test"


def a_member(sub: str = "alice", iss: str = ISSUER) -> Principal:
    return Principal(iss=iss, sub=sub)


def a_member_facts(owner: str = "owner", name: str = "Alice") -> MemberFacts:
    return MemberFacts(owner=owner, name=name)


async def settled() -> None:
    """One virtual second: every task that can run has run, and no real time passed."""
    await asyncio.sleep(1)


def refused_with_a_cause() -> PlaceStoreError:
    """The failure a store library's refusal becomes: a ``PlaceStoreError`` over its cause."""
    refusal = PlaceStoreError("the secret detail")
    refusal.__cause__ = PermissionError("the secret detail")
    return refusal


@asynccontextmanager
async def lapsing(record: ListenRecord, *, every: timedelta) -> AsyncGenerator[list[ListeningTurn]]:
    """``record.serve_stream_lapses`` as a task for the block, which yields what it handed to
    ``lapsed``; the block's end cancels the loop, and one that ended on its own raises here."""
    turns: list[ListeningTurn] = []
    serving = asyncio.create_task(record.serve_stream_lapses(turns.append, every=every))
    try:
        yield turns
    finally:
        serving.cancel()
        with suppress(asyncio.CancelledError):
            await serving


@asynccontextmanager
async def serving_lapses(
    record: LeaseRecord, *, refusals: int = 0
) -> AsyncGenerator[list[tuple[Principal, str]]]:
    """``record.serve_lapses`` as a task for the block, which yields every lapse it handed over; the
    handler raises on its first ``refusals`` calls, and the block's end cancels the service."""
    handled: list[tuple[Principal, str]] = []

    async def handle(principal: Principal, generation: str) -> None:
        handled.append((principal, generation))
        if len(handled) <= refusals:
            raise RuntimeError("the host failed")

    serving = asyncio.create_task(record.serve_lapses(handle))
    try:
        yield handled
    finally:
        serving.cancel()
        with suppress(asyncio.CancelledError):
            await serving


class DrivenPlaceStore(InMemoryPlaceStore):
    """An ``InMemoryPlaceStore`` whose subscriptions, signals and lapses a test steps by hand.

    ``resubscribe`` confirms every subscription again, as after a reconnect, and the first
    confirmation too when ``confirms_subscription`` is false. ``hold_signals`` keeps every
    subscription from handling signals, turns, reconfirmations and failures until
    ``release_signals``, which replays them in the order they came, as a slow network does. A
    lapse reaches ``serve_lapses`` when ``lapse_due`` runs or at the next renewal of any lease;
    a scheduler steps its clock to ``next_lapse_at()``, the earliest time a lapse is due, a retry
    after a handler raised included, and calls ``lapse_due()`` there; a retry needs no call.
    """

    def __init__(
        self, *, confirms_subscription: bool = True, clock: Callable[[], float] = loop_time
    ) -> None:
        super().__init__(confirms_subscription=confirms_subscription, clock=clock)
        self._held: list[Callable[[], None]] | None = None

    def resubscribe(self) -> None:
        for follower in self._followers:
            self._hold_or_run(partial(self._confirm, follower))

    def hold_signals(self) -> None:
        self._held = []

    def release_signals(self) -> None:
        held, self._held = self._held or [], None
        for step in held:
            step()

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

    def fail_subscriptions(self, failure: Exception) -> None:
        self._deliver_to_followers_now_present(failure)

    def _broadcast(self, event: PlaceSignal | ListeningTurn) -> None:
        self._deliver_to_followers_now_present(event)

    def _deliver_to_followers_now_present(
        self, message: PlaceSignal | ListeningTurn | Exception
    ) -> None:
        """Hands the message to the subscriptions present now, when the hold ends if one is
        held, and then only to those of them still subscribed, never to a later one."""
        recipients = tuple(self._followers)

        def deliver() -> None:
            for follower in recipients:
                if follower in self._followers:
                    follower.inbox.put_nowait(message)

        self._hold_or_run(deliver)

    def _hold_or_run(self, step: Callable[[], None]) -> None:
        if self._held is None:
            step()
        else:
            self._held.append(step)


class PlaceStoreFake(DrivenPlaceStore):
    """A ``DrivenPlaceStore`` that fails the calls a test names.

    ``publish_failure`` makes every publish raise; ``ended_takes`` is the seconds the record's
    ``ended`` waits before it answers. A ``*_failure`` raises from that call of the record;
    ``acknowledged_failure`` raises after the acknowledgement committed and published, the way a
    lost reply does. ``serve_failure`` ends ``serve_stream_lapses`` at its next round with that
    exception. ``published`` holds the signals published and ``stream_calls`` the calls a
    stream made to the record. ``signal_tasks`` are the tasks that handle the subscriptions'
    signals, which tells a host's callable which task called it.

    ``lease_failure`` makes ``renew``, ``state``, ``facts`` and ``live`` raise. ``serve_failures``
    are raised by the next calls of ``serve_lapses``, one each. ``serving`` is true while a call of
    ``serve_lapses`` runs, and ``serve_call_count`` counts them.
    """

    def __init__(self, *, confirms_subscription: bool = True) -> None:
        super().__init__(confirms_subscription=confirms_subscription)
        self.publish_failure: Exception | None = None
        self.acknowledged_failure: PlaceStoreError | None = None
        self.ended_failure: PlaceStoreError | None = None
        self.ended_takes: float = 0
        self.serve_failure: Exception | None = None
        self.read_failure: PlaceStoreError | None = None
        self.lease_failure: PlaceStoreError | None = None
        self.serve_failures: list[Exception] = []
        self.serve_call_count = 0
        self.serving = False
        self.published: list[PlaceSignal] = []
        self.stream_calls: list[str] = []
        self.signal_tasks: set[asyncio.Task[object]] = set()

    async def publish(self, signal: PlaceSignal) -> None:
        if self.publish_failure is not None:
            raise self.publish_failure
        self.published.append(signal)
        await super().publish(signal)

    @asynccontextmanager
    async def following(
        self,
        *,
        on_resync: Callable[[], None],
        on_signal: Callable[[PlaceSignal | ListeningTurn], None],
        on_failed: Callable[[Exception], None],
        ready_within: timedelta,
    ) -> AsyncGenerator[None]:
        def resynced() -> None:
            task = asyncio.current_task()
            assert task is not None
            self.signal_tasks.add(task)
            on_resync()

        async with super().following(
            on_resync=resynced,
            on_signal=on_signal,
            on_failed=on_failed,
            ready_within=ready_within,
        ):
            yield

    async def acknowledged(
        self, stream: str, principal: Principal, uris: Collection[str], holds_for: timedelta
    ) -> frozenset[str]:
        self.stream_calls.append("acknowledged")
        turned = await super().acknowledged(stream, principal, uris, holds_for)
        if self.acknowledged_failure is not None:
            raise self.acknowledged_failure
        return turned

    async def ended(self, stream: str, holds_for: timedelta) -> None:
        if self.ended_takes:
            await asyncio.sleep(self.ended_takes)
        self.stream_calls.append("ended")
        if self.ended_failure is not None:
            raise self.ended_failure
        await super().ended(stream, holds_for)

    async def listens_to(self, principal: Principal, uri: str) -> bool:
        if self.read_failure is not None:
            raise self.read_failure
        return await super().listens_to(principal, uri)

    async def listeners(self, uri: str) -> frozenset[Principal]:
        if self.read_failure is not None:
            raise self.read_failure
        return await super().listeners(uri)

    async def renew(self, principal: Principal, facts: MemberFacts) -> LeaseRenewal:
        self._lease_reads()
        return await super().renew(principal, facts)

    async def facts(self, principals: Collection[Principal]) -> Mapping[Principal, MemberFacts]:
        if principals:
            self._lease_reads()
        return await super().facts(principals)

    async def state(self, principal: Principal) -> LeaseStanding:
        self._lease_reads()
        return await super().state(principal)

    async def live(self) -> LeaseRoster:
        self._lease_reads()
        return await super().live()

    async def serve_lapses(self, handle: Callable[[Principal, str], Awaitable[None]]) -> NoReturn:
        self.serve_call_count += 1
        if self.serve_failures:
            raise self.serve_failures.pop(0)
        self.serving = True
        try:
            await super().serve_lapses(handle)
        finally:
            self.serving = False

    def _lease_reads(self) -> None:
        if self.lease_failure is not None:
            raise self.lease_failure

    def _lapse_round(self) -> list[ListeningTurn]:
        if self.serve_failure is not None:
            raise self.serve_failure
        return super()._lapse_round()
