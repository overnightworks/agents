"""A runner's member session on a host's blocking portal, driven synchronously.

A host's scenarios and its other member tests open it with ``open_portal_session``: the app, its
portal, the URL its gate accepts and a bearer the gate lets in, with no place port.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator, Callable, Generator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass

import anyio
from anyio.from_thread import BlockingPortal
from pydantic import SecretStr

from agents.conformance.transport import InProcessTransport
from agents.mcp_client import MemberSession, MemberWake, Relayed, ResourceWake, open_member_session
from agents.mcp_wire import AsgiApp
from agents.member import (
    AcceptInvitationArguments,
    CallMeta,
    PlaceRef,
    PlaceView,
    PlaceWindow,
    RelayedCallRefusal,
    place_window_uri,
)
from agents.skills import Skill, SkillListing
from agents.tools import JsonObject, ToolOutcome


@asynccontextmanager
async def _opened(
    app: AsgiApp, url: str, bearer: Callable[[], SecretStr]
) -> AsyncGenerator[MemberSession]:
    """The member session, whose failure the body raises leaves as itself: the task group would
    wrap it in an ``ExceptionGroup``, so it is raised once the group has ended."""
    failure: Exception | None = None
    async with anyio.create_task_group() as tasks:
        async with open_member_session(
            url, bearer, transport=InProcessTransport(app, tasks)
        ) as session:
            try:
                yield session
            except Exception as error:
                failure = error
        tasks.cancel_scope.cancel()
    if failure is not None:
        raise failure


@dataclass(frozen=True)
class PortalWakes:
    """The wakes of an open listen: ``next_wake`` awaits one for at most ``within_seconds``, and
    ``of_window`` awaits the window's within that bound in all."""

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

    def next_wake(self) -> MemberWake:
        """The next wake, a tools notice as a ``ToolsWake`` included, so a host filters it or waits
        for it; fails when none is within the bound."""
        try:
            return self.portal.call(self._next_wake)
        except TimeoutError:
            raise AssertionError(
                f"the member's listen was not woken within {self.within_seconds}s"
            ) from None

    async def _next_wake(self) -> MemberWake:
        with anyio.fail_after(self.within_seconds):
            return await anext(self.stream)

    async def _window_wake(self, uri: str) -> None:
        with anyio.fail_after(self.within_seconds):
            wake = await anext(self.stream)
            while wake != ResourceWake(uri):
                wake = await anext(self.stream)


@dataclass(frozen=True)
class PortalSession:
    """A member session whose every call returns to the test's thread. It asserts that the
    standing holds one invitation to accept, that a place it reads is shown and that a view the
    standing lists is readable; every other outcome is the scenario's to assert."""

    portal: BlockingPortal
    session: MemberSession
    wake_within_seconds: float

    def accept(self, place: PlaceRef) -> None:
        """Accepts the invitation the standing holds for the place, as a runner does."""
        self.portal.call(self._accept, place)

    def window(self, place: PlaceRef) -> PlaceWindow:
        return self.portal.call(self._window, place)

    def view(self, place: PlaceRef) -> PlaceView | None:
        """The place's view, or none when the standing lists none for it."""
        return self.portal.call(self._view, place)

    def invoke(self, name: str, arguments: JsonObject) -> ToolOutcome:
        return self.portal.call(self._invoke, name, arguments)

    def relay(
        self, name: str, arguments: JsonObject, meta: CallMeta
    ) -> Relayed[ToolOutcome] | RelayedCallRefusal:
        """The call as a runner relays it: with its meta, answered by the app or refused by its
        front."""
        return self.portal.call(self._relay, name, arguments, meta)

    def list_skills(self, cursor: str | None = None, *, listed: int = 0) -> SkillListing:
        return self.portal.call(self._list_skills, cursor, listed)

    def get_skill(self, uri: str) -> Skill:
        return self.portal.call(self.session.get_skill, uri)

    @contextmanager
    def listening(self) -> Generator[PortalWakes]:
        with self.portal.wrap_async_context_manager(self.session.listen()) as wakes:
            yield PortalWakes(self.portal, wakes, self.wake_within_seconds)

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

    async def _view(self, place: PlaceRef) -> PlaceView | None:
        standing = await self.session.read_standing()
        if not any(held.place == place and held.serves_view for held in standing.standings):
            return None
        view = await self.session.read_view(place)
        assert view is not None, "the app shows the member the view its standing lists"  # noqa: S101 - pytest reports it
        return view

    async def _invoke(self, name: str, arguments: JsonObject) -> ToolOutcome:
        return await self.session.invoke(name, arguments)

    async def _relay(
        self, name: str, arguments: JsonObject, meta: CallMeta
    ) -> Relayed[ToolOutcome] | RelayedCallRefusal:
        return await self.session.invoke(name, arguments, meta=meta)

    async def _list_skills(self, cursor: str | None, listed: int) -> SkillListing:
        return await self.session.list_skills(cursor, listed=listed)


@contextmanager
def open_portal_session(
    app: AsgiApp,
    portal: BlockingPortal,
    url: str,
    bearer: Callable[[], SecretStr],
    *,
    wake_within_seconds: float,
) -> Generator[PortalSession]:
    """A member session at the host's endpoint as the bearer's account, on the host's portal.

    ``wake_within_seconds`` bounds each wait of its listen.
    """
    with portal.wrap_async_context_manager(_opened(app, url, bearer)) as session:
        yield PortalSession(portal, session, wake_within_seconds)
