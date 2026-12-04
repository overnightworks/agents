"""The suite's member session: a runner's session on the host's blocking portal, driven
synchronously."""

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator, Generator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass

import anyio
from anyio.from_thread import BlockingPortal

from agents.conformance.host import AtPlaceCall, PlaceHost
from agents.conformance.transport import InProcessTransport
from agents.mcp_client import MemberSession, MemberWake, ResourceWake, open_member_session
from agents.member import AcceptInvitationArguments, PlaceRef, PlaceWindow, place_window_uri


@asynccontextmanager
async def _opened(host: PlaceHost) -> AsyncGenerator[MemberSession]:
    """The member session, whose failure the body raises leaves as itself: the task group would
    wrap it in an ``ExceptionGroup``, so it is raised once the group has ended."""
    failure: Exception | None = None
    async with anyio.create_task_group() as tasks:
        async with open_member_session(
            host.url, host.agent_bearer, transport=InProcessTransport(host.app, tasks)
        ) as session:
            try:
                yield session
            except Exception as error:
                failure = error
        tasks.cancel_scope.cancel()
    if failure is not None:
        raise failure


@dataclass(frozen=True)
class Wakes:
    """The wakes of an open listen."""

    portal: BlockingPortal
    stream: AsyncIterator[MemberWake]
    within_seconds: float

    def of_window(self, place: PlaceRef) -> None:
        """Returns once the window of the place was signalled; fails when none is within the
        bound."""
        try:
            self.portal.call(self._window_wake, place_window_uri(place))
        except TimeoutError:
            raise AssertionError(
                f"the member's listen was not woken for the window within {self.within_seconds}s"
            ) from None

    async def _window_wake(self, uri: str) -> None:
        with anyio.fail_after(self.within_seconds):
            wake = await anext(self.stream)
            while wake != ResourceWake(uri):
                wake = await anext(self.stream)


@dataclass(frozen=True)
class SuiteSession:
    """A member session whose every call returns to the test's thread."""

    portal: BlockingPortal
    session: MemberSession
    wake_within_seconds: float

    def accept(self, place: PlaceRef) -> None:
        """Accepts the invitation the standing holds for the place, as a runner does."""
        self.portal.call(self._accept, place)

    def window(self, place: PlaceRef) -> PlaceWindow:
        return self.portal.call(self._window, place)

    def call(self, call: AtPlaceCall) -> None:
        self.portal.call(self._call, call)

    @contextmanager
    def listening(self) -> Generator[Wakes]:
        with self.portal.wrap_async_context_manager(self.session.listen()) as wakes:
            yield Wakes(self.portal, wakes, self.wake_within_seconds)

    async def _accept(self, place: PlaceRef) -> None:
        standing = await self.session.read_standing()
        invitations = [
            held.invitation
            for held in standing.standings
            if held.place == place and held.invitation is not None
        ]
        assert len(invitations) == 1, "the standing holds one invitation to the place"  # noqa: S101 - pytest reports it
        refusal = await self.session.accept(
            AcceptInvitationArguments(
                place=place, invitation=invitations[0].id, epoch=invitations[0].epoch
            )
        )
        assert refusal is None, f"the app accepts the invitation: {refusal}"  # noqa: S101 - pytest reports it

    async def _window(self, place: PlaceRef) -> PlaceWindow:
        window = await self.session.read_place(place)
        assert window is not None, "the app shows the member the place's window"  # noqa: S101 - pytest reports it
        return window

    async def _call(self, call: AtPlaceCall) -> None:
        outcome = await self.session.invoke(call.name, call.arguments)
        assert not outcome.is_error, f"the at_place call succeeds: {outcome.content}"  # noqa: S101 - pytest reports it


@contextmanager
def member_session(host: PlaceHost, wake_within_seconds: float) -> Generator[SuiteSession]:
    """The host's agent account, listening and calling as a runner does."""
    with host.portal.wrap_async_context_manager(_opened(host)) as session:
        yield SuiteSession(host.portal, session, wake_within_seconds)
