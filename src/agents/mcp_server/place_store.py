"""The ports to the store that every pod of an app shares; no module here imports a store library.

``PlaceSignals`` carries an address, never content: a wake names the member and the URI or the
tool list that changed, and the pod that receives it reads the app's own truth. A listening turn
carries its direction as well. ``ListenRecord`` keeps which principal listens to which URI, on
every pod alike. ``LeaseRecord`` keeps a member's lease, which survives the pod that renewed it. A
host that runs more than one pod gives ``ResourceChanges`` and ``MemberLeases`` the implementation
in ``agents.mcp_server.redis_place_store``; a host's tests give both
``agents.conformance.InMemoryPlaceStore``.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable, Collection, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import NoReturn, Protocol

from logline import StepTimer

from agents.member import MemberFacts
from agents.turn import Principal


class PlaceStoreError(Exception):
    """The store refused or did not answer; whether a publish arrived is uncertain."""


def loop_time() -> float:
    """The running event loop's clock, the default of every place-store clock."""
    return asyncio.get_running_loop().time()


def failure_type(failure: Exception) -> str:
    """The type name a log line carries for a failure: the innermost cause of a
    ``PlaceStoreError``, which is what the store library met (a lost connection, a refusal), else
    the failure's own type; never its text."""
    if not isinstance(failure, PlaceStoreError):
        return type(failure).__name__
    root: BaseException = failure
    while root.__cause__ is not None:
        root = root.__cause__
    return type(root).__name__


@asynccontextmanager
async def store_step(timer: StepTimer, **fields: int | str) -> AsyncGenerator[StepTimer, None]:
    """One timed call of the place store: the timer's line, and on a failure the line also carries
    ``cause_type``, the name ``failure_type`` gives, since the timer's ``error_type`` is the class
    of the ``PlaceStoreError`` itself."""
    timer.add(**fields)
    async with timer as step:
        try:
            yield step
        except Exception as failure:
            step.add(cause_type=failure_type(failure))
            raise


@asynccontextmanager
async def lapse_service(
    serve: Callable[[], Awaitable[None]], *, on_stopped: Callable[[Exception], None]
) -> AsyncGenerator[None, None]:
    """``serve`` as a task for as long as the block runs, then cancelled and waited for.

    An ``Exception`` that ends ``serve`` is handed to ``on_stopped``, which writes the line and
    turns its owner dead; the service is never restarted. A cancellation or a normal return
    reaches no one.
    """

    async def serving() -> None:
        try:
            await serve()
        except Exception as failure:
            on_stopped(failure)

    service = asyncio.create_task(serving())
    try:
        yield
    finally:
        service.cancel()
        await asyncio.wait((service,))


@dataclass(frozen=True)
class ResourceChange:
    """The resource at ``uri`` of ``principal`` changed; ``origin`` names the publishing pod."""

    principal: Principal
    uri: str
    origin: str


@dataclass(frozen=True)
class ToolsChange:
    """The tools offered to ``principal`` changed; ``origin`` names the publishing pod."""

    principal: Principal
    origin: str


type PlaceSignal = ResourceChange | ToolsChange


@dataclass(frozen=True)
class ListeningTurn:
    """The answer to whether ``principal`` listens to ``uri`` turned to ``listens``; only the
    record publishes one."""

    principal: Principal
    uri: str
    listens: bool


class PlaceSignals(Protocol):
    async def publish(self, signal: PlaceSignal) -> None:
        """Sends the signal to every pod subscribed, this one included.

        Raises ``PlaceStoreError`` when the store refuses or does not answer; the delivery is then
        uncertain and nothing is retried.
        """
        ...

    def following(
        self,
        *,
        on_resync: Callable[[], None],
        on_signal: Callable[[PlaceSignal | ListeningTurn], None],
        on_failed: Callable[[Exception], None],
        ready_within: timedelta,
    ) -> AbstractAsyncContextManager[None]:
        """Follows the store's signals and turns for the caller while the context is open.

        Entering returns once the store confirmed the subscription and ``on_resync`` returned;
        without that within ``ready_within``, a positive span, it raises ``PlaceStoreError``, and
        so does a refusal. ``on_resync()`` runs at every confirmation, the first and after every
        reconnect: a signal sent while the subscription was down is lost, so every pod re-reads
        what it serves. ``on_signal`` runs for each signal and turn after it. The handlers are
        synchronous and run one at a time in arrival order; an exception of one before the entry
        returned is raised out of the entry.

        A subscription that cannot recover afterwards calls ``on_failed`` once with the
        failure, a ``PlaceStoreError`` for the store's own; the context stays entered. Leaving it
        ends the subscription.
        """
        ...


class ListenRecord(Protocol):
    """Which principal listens to which URI: the streams that honored a URI, each with a deadline
    on the store's clock. Every method but ``serve_stream_lapses`` raises ``PlaceStoreError`` when
    the store refuses or does not answer."""

    async def acknowledged(
        self, stream: str, principal: Principal, uris: Collection[str], holds_for: timedelta
    ) -> frozenset[str]:
        """Records the stream, which honored ``uris``, until ``holds_for`` from now; returns the
        URIs this call turned to yes, which are none for a stream already recorded.

        A call that raises may have committed, and published its turns.
        """
        ...

    async def ended(self, stream: str, holds_for: timedelta) -> None:
        """Shortens the stream's deadline to ``holds_for`` from now, never lengthens it."""
        ...

    async def listens_to(self, principal: Principal, uri: str) -> bool:
        """Whether a recorded stream of the principal honored the URI."""
        ...

    async def listeners(self, uri: str) -> frozenset[Principal]:
        """The principals with a recorded stream that honored the URI."""
        ...

    async def serve_stream_lapses(
        self, lapsed: Callable[[ListeningTurn], None], *, every: timedelta
    ) -> NoReturn:
        """Lapses every stream whose deadline passed, on one pod and at least once, about every
        ``every``, until cancelled. A principal's last stream of a URI turns it to no and publishes
        a ``ListeningTurn``, which is also handed to ``lapsed`` on the pod whose lapse published it.
        A stream that fails to lapse is lapsed again once its claim has run out; an outage or a
        refusal of the store is ridden out. It ends only when cancelled or on an exception that is
        no failure of the store.

        ``lapsed`` must not raise. If it does, the stream has lapsed all the same: the Redis store
        writes the handling as failed and its retry finds the stream gone, so the turn reaches
        ``lapsed`` at most once; the in-memory store's loop ends with the exception, which the
        front treats as an unexpected end.
        """
        ...


@dataclass(frozen=True)
class LeaseRenewal:
    """The answer to a renewal: ``started`` when a new lease began, and its ``generation``, a
    random text new at every start. A generation is compared by equality only: a renewal the
    store replays answers ``started=False``, so a host treats a generation other than the one it
    stored as a start."""

    started: bool
    generation: str


@dataclass(frozen=True)
class LeaseStanding:
    """A member's lease as one snapshot reads it. ``holds`` is true while the lease runs and for
    one lease span after the store lost its data, when a lease may have been lost with it;
    ``generation`` is set only while the lease runs."""

    holds: bool
    generation: str | None


@dataclass(frozen=True)
class LeaseRoster:
    """The principals whose lease runs; ``settled`` once a lease span has passed since the store
    began to keep leases, so that a principal missing from ``holders`` is gone, not lost."""

    holders: frozenset[Principal]
    settled: bool


class LeaseRecord(Protocol):
    """A member's lease and, beside it, the member's facts: both kept for a fixed span after the
    latest renewal, on the store's clock. Every method raises ``PlaceStoreError`` when the store
    refuses or does not answer."""

    async def renew(self, principal: Principal, facts: MemberFacts) -> LeaseRenewal:
        """Keeps the principal's lease for another span, starting one under a new generation when
        none runs, and keeps ``facts`` beside it for the same span, replacing earlier ones.

        A renewal that raises may have kept the lease without its facts.
        """
        ...

    async def facts(self, principals: Collection[Principal]) -> Mapping[Principal, MemberFacts]:
        """The facts of each principal that has some; a principal is left out when it never
        renewed, its lease lapsed, or the store lost its data, and an empty batch answers ``{}``
        with no store call.

        A stored value that is no ``MemberFacts`` raises ``PlaceStoreError`` with a text that
        carries none of it, and fails every batch read that includes its principal until that
        agent renews.
        """
        ...

    async def state(self, principal: Principal) -> LeaseStanding:
        """The principal's lease from one snapshot; it renews and starts nothing."""
        ...

    async def live(self) -> LeaseRoster:
        """Every principal whose lease runs, from one snapshot."""
        ...

    async def serve_lapses(self, handle: Callable[[Principal, str], Awaitable[None]]) -> NoReturn:
        """Hands every lapsed lease to ``handle`` with the principal and the lapsed generation, on
        one live pod, at least once, until cancelled.

        A claim on a lapse is extended while ``handle`` runs, and ``handle`` is not cancelled when
        the claim runs out; one that raises gets the lapse again once its claim has run out. An
        outage or a refusal of the store is ridden out; it ends only when cancelled or on an
        exception that is no failure of the store.
        """
        ...


class PlaceStore(PlaceSignals, ListenRecord, Protocol):
    """What ``ResourceChanges`` takes: the signals and the listen record of one app."""


class AgentPlaceStore(PlaceStore, LeaseRecord, Protocol):
    """The one store of a place that also keeps its members' leases."""
