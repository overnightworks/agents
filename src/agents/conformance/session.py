"""A runner's member session on a host's blocking portal, driven synchronously.

A host's scenarios and its other member tests open it with ``open_portal_session``: the app, its
portal, the URL its gate accepts and a bearer the gate lets in, with no place port.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator, Callable, Generator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field

import anyio
from anyio.from_thread import BlockingPortal
from pydantic import SecretStr

from agents.conformance.transport import InProcessTransport
from agents.mcp_client import MemberSession, MemberWake, Relayed, ResourceWake, open_member_session
from agents.mcp_wire import AsgiApp
from agents.member import (
    STANDING_URI,
    AcceptInvitationArguments,
    AcceptInvitationRefusal,
    CallMeta,
    DeclineInvitationArguments,
    DeclineInvitationRefusal,
    PlaceRef,
    PlaceView,
    PlaceWindow,
    RelayedCallRefusal,
    SetTurnStateArguments,
    SetTurnStateRefusal,
    Standing,
    place_window_uri,
)
from agents.member_outcomes import ArgumentLeftOut, Delivery, UnrecognisedRefusal
from agents.skills import Skill, SkillListing
from agents.tools import JsonObject, ToolOutcome


@asynccontextmanager
async def _opened(
    app: AsgiApp,
    url: str,
    bearer: Callable[[], SecretStr],
    on_argument_left_out: Callable[[ArgumentLeftOut], None],
) -> AsyncGenerator[MemberSession]:
    """The member session, whose failure the body raises leaves as itself: the task group would
    wrap it in an ``ExceptionGroup``, so it is raised once the group has ended."""
    failure: Exception | None = None
    async with anyio.create_task_group() as tasks:
        async with open_member_session(
            url,
            bearer,
            transport=InProcessTransport(app, tasks),
            on_argument_left_out=on_argument_left_out,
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
    ``of_window`` and ``of_standing`` await the window's or the standing's within that bound in
    all."""

    portal: BlockingPortal
    stream: AsyncIterator[MemberWake]
    within_seconds: float

    def of_window(self, place: PlaceRef) -> None:
        """Returns once the window of the place was signalled; fails when none is within the
        bound."""
        self._of_resource(place_window_uri(place), "the window")

    def of_standing(self, change: str) -> None:
        """Returns once the standing was signalled for the change; fails when none is within the
        bound."""
        self._of_resource(STANDING_URI, f"the standing after {change}")

    def _of_resource(self, uri: str, what: str) -> None:
        try:
            self.portal.call(self._resource_wake, uri)
        except TimeoutError:
            raise AssertionError(
                f"the member's listen was not woken for {what} within {self.within_seconds}s"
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

    async def _resource_wake(self, uri: str) -> None:
        with anyio.fail_after(self.within_seconds):
            wake = await anext(self.stream)
            while wake != ResourceWake(uri):
                wake = await anext(self.stream)


@dataclass(frozen=True)
class PortalSession:
    """A member session whose every call returns to the test's thread. It asserts that the
    standing lists a place once and holds an invitation to accept, that a place it reads is shown
    and that a view the standing lists is readable; every other outcome is the scenario's to assert.

    ``left_out`` is each optional argument the session left out of a call because the app's tool
    does not declare it.
    """

    portal: BlockingPortal
    session: MemberSession
    wake_within_seconds: float
    left_out: list[ArgumentLeftOut] = field(default_factory=list[ArgumentLeftOut])

    def standing(self, place: PlaceRef) -> Standing | None:
        """The member's standing at the place, or none when the standing lists no such place."""
        return self.portal.call(self._standing, place)

    def accept(self, place: PlaceRef) -> None:
        """Accepts the invitation the standing holds for the place, as a runner does."""
        standing = self.standing(place)
        invitation = None if standing is None else standing.invitation
        assert invitation is not None, "the standing holds one invitation to the place"  # noqa: S101 - pytest reports it
        refusal = self.accept_invitation(
            AcceptInvitationArguments(place=place, invitation=invitation.id, epoch=invitation.epoch)
        )
        assert refusal is None, f"the app accepts the invitation: {refusal}"  # noqa: S101 - pytest reports it

    def accept_invitation(
        self, arguments: AcceptInvitationArguments
    ) -> AcceptInvitationRefusal | UnrecognisedRefusal | None:
        return self.portal.call(self.session.accept, arguments)

    def decline_invitation(
        self, arguments: DeclineInvitationArguments
    ) -> Delivery | DeclineInvitationRefusal | UnrecognisedRefusal:
        return self.portal.call(self.session.decline, arguments)

    def set_turn_state(self, statement: SetTurnStateArguments) -> SetTurnStateRefusal | None:
        return self.portal.call(self.session.set_turn_state, statement)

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

    async def _standing(self, place: PlaceRef) -> Standing | None:
        standing = await self.session.read_standing()
        listed = [held for held in standing.standings if held.place == place]
        assert len(listed) <= 1, "the standing lists the place once"  # noqa: S101 - pytest reports it
        return listed[0] if listed else None

    async def _window(self, place: PlaceRef) -> PlaceWindow:
        window = await self.session.read_place(place)
        assert window is not None, "the app shows the member the place's window"  # noqa: S101 - pytest reports it
        return window

    async def _view(self, place: PlaceRef) -> PlaceView | None:
        held = await self._standing(place)
        if held is None or not held.serves_view:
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
    left_out: list[ArgumentLeftOut] = []
    with portal.wrap_async_context_manager(_opened(app, url, bearer, left_out.append)) as session:
        yield PortalSession(portal, session, wake_within_seconds, left_out)
