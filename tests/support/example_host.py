"""An example host of the shared suite: a place served by the library's real person front.

The front sits behind the scripted gate inside Starlette's test client, whose portal runs the
app's lifespan, as a host serves its app. The place model is the example's own: a person seated
and unseated, entries stamped with who was there, and a window ``generation`` for each stay. A
``Variant`` changes one thing; a fault breaks one rule of ``docs/hearing.md``.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from enum import StrEnum

from anyio.from_thread import BlockingPortal
from pydantic import SecretStr
from starlette.testclient import TestClient

from agents.conformance import AtPlaceCall
from agents.mcp_server import InMemoryPlaceStore, PersonRequest, PersonTool, ResourceChanges
from agents.mcp_wire import MCP_ENDPOINT_PATH, AsgiApp
from agents.member import (
    ACCEPT_INVITATION_TOOL,
    STANDING_URI,
    MemberStanding,
    Party,
    PartyKind,
    PlaceEntry,
    PlaceRef,
    PlaceWindow,
    StandingState,
)
from agents.tools import JsonObject, Principal, ToolKind, ToolOutcome
from tests.support.mcp_server_support import (
    MemberApp,
    a_member,
    a_standing,
    served_app,
    window_uri,
)
from tests.support.member_session_support import SUBJECT, MemberTools, a_bearer_let_in
from tests.support.scripted_gate import ScriptedGate
from tests.support.tool_facts import facts_of

ORIGIN = "http://host.test"
AT_PLACE_TOOL = "mark"
KIND = "call"


class Variant(StrEnum):
    """What the example does differently; each value is the id of the case that uses it."""

    JOIN_LEAVES_PRESENT_UNCHANGED = "join_leaves_present_unchanged_hearing_36"
    JOIN_DOES_NOT_WAKE = "join_does_not_wake_hearing_36"
    LEAVE_DOES_NOT_WAKE = "leave_does_not_wake_hearing_36"
    LEAVE_KEEPS_PRESENT = "leave_keeps_present_hearing_35"
    EARLIER_ENTRY_LISTS_THE_JOINER = "earlier_entry_lists_the_joiner_hearing_35"
    JOIN_DROPS_THE_MEMBER_FROM_PRESENT = "join_drops_the_member_from_present_hearing_35"
    LEAVE_DROPS_THE_MEMBER_FROM_PRESENT = "leave_drops_the_member_from_present_hearing_35"
    WINDOW_WITHOUT_PRESENT = "window_without_present_hearing_35"
    ENTRY_WITHOUT_AUDIENCE_AND_PRESENT = "entry_without_audience_and_present_hearing_34_35"
    SECOND_STAY_REPEATS_THE_GENERATION = "second_stay_repeats_the_generation_hearing_37"
    SIGNALS_THE_STANDING_FIRST = "signals_the_standing_first"


class ExampleHost:
    """One place, one agent account and the people who come and go; a ``PlaceHost``."""

    def __init__(self, *variants: Variant) -> None:
        self._variants = frozenset(variants)
        self._resources = MemberApp()
        self._changes = ResourceChanges(InMemoryPlaceStore())
        self._gate = ScriptedGate(
            self._resources, tools=self._tools(), changes=self._changes, agent_account=True
        )
        self._app = served_app(self._gate.front, self._gate)
        self._bearer = a_bearer_let_in(self._gate)
        self._portal: BlockingPortal | None = None
        self._people = 0
        self._place = PlaceRef(kind=KIND, id="place-1")
        self._standing: StandingState | None = None
        self._seated: list[Party] = []
        self._member_present = True
        self._entries: list[PlaceEntry] = []
        self._generation = ""

    @contextmanager
    def serving(self) -> Iterator[ExampleHost]:
        with TestClient(self._app, base_url=ORIGIN) as client:
            self._portal = client.portal
            yield self

    @property
    def app(self) -> AsgiApp:
        return self._app

    @property
    def portal(self) -> BlockingPortal:
        assert self._portal is not None, "the host is serving"
        return self._portal

    @property
    def url(self) -> str:
        return f"{ORIGIN}{MCP_ENDPOINT_PATH}"

    @property
    def agent(self) -> Principal:
        return a_member(SUBJECT)

    def agent_bearer(self) -> SecretStr:
        return self._bearer

    def open_place(self) -> PlaceRef:
        self._seated = [self._a_person()]
        return self._place

    def invite_agent(self, place: PlaceRef) -> None:
        self._standing = StandingState.INVITED
        self._show()
        self.portal.call(self._signal, STANDING_URI)

    def send_agent_away(self, place: PlaceRef) -> None:
        self._standing = None
        self._show()
        self.portal.call(self._signal, STANDING_URI)

    def seat_person(self, place: PlaceRef) -> Party:
        joiner = self._a_person()
        self._member_present = Variant.JOIN_DROPS_THE_MEMBER_FROM_PRESENT not in self._variants
        if Variant.JOIN_LEAVES_PRESENT_UNCHANGED not in self._variants:
            self._seated.append(joiner)
        if Variant.EARLIER_ENTRY_LISTS_THE_JOINER in self._variants:
            self._entries = [self._listing(entry, joiner) for entry in self._entries]
        self._show()
        if Variant.JOIN_DOES_NOT_WAKE not in self._variants:
            self.portal.call(self._signal, window_uri(place.id))
        return joiner

    def unseat_person(self, place: PlaceRef, party: Party) -> None:
        if Variant.LEAVE_KEEPS_PRESENT not in self._variants:
            self._seated = [seated for seated in self._seated if seated != party]
        if Variant.LEAVE_DROPS_THE_MEMBER_FROM_PRESENT in self._variants:
            self._member_present = False
        self._show()
        if Variant.LEAVE_DOES_NOT_WAKE not in self._variants:
            self.portal.call(self._signal, window_uri(place.id))

    def call_at_place(self, place: PlaceRef) -> AtPlaceCall:
        return AtPlaceCall(AT_PLACE_TOOL, {"place": place.id})

    def _tools(self) -> list[PersonTool]:
        facts = facts_of(ToolKind.AT_PLACE, place_argument="place", place_kind=KIND)
        declared = MemberTools(app_tools={AT_PLACE_TOOL: facts}).served()
        handlers = {ACCEPT_INVITATION_TOOL: self._accepted, AT_PLACE_TOOL: self._marked}
        return [
            PersonTool(tool.declaration, handlers[tool.declaration.name])
            for tool in declared
            if tool.declaration.name in handlers
        ]

    async def _accepted(self, _request: PersonRequest, _arguments: JsonObject) -> ToolOutcome:
        self._standing = StandingState.ACTIVE
        self._entries = []
        self._generation = (
            "generation-1"
            if Variant.SECOND_STAY_REPEATS_THE_GENERATION in self._variants
            else secrets.token_hex(8)
        )
        self._show()
        await self._signal(STANDING_URI)
        return ToolOutcome("{}", is_error=False)

    async def _marked(self, _request: PersonRequest, _arguments: JsonObject) -> ToolOutcome:
        parties = self._present()
        stamped = Variant.ENTRY_WITHOUT_AUDIENCE_AND_PRESENT not in self._variants
        self._entries.append(
            PlaceEntry(
                seq=len(self._entries) + 1,
                kind="move",
                name="mark",
                text="marked",
                own=True,
                by=self._agent_party(),
                audience=parties if stamped else None,
                present=parties if stamped else None,
            )
        )
        self._show()
        await self._signal(window_uri(self._place.id))
        return ToolOutcome("{}", is_error=False)

    async def _signal(self, uri: str) -> None:
        if Variant.SIGNALS_THE_STANDING_FIRST in self._variants:
            await self._changes.changed(self.agent, STANDING_URI)
        await self._changes.changed(self.agent, uri)

    def _show(self) -> None:
        standings = () if self._standing is None else (a_standing(self._place.id, self._standing),)
        shown: dict[str, MemberStanding | PlaceWindow] = {
            STANDING_URI: MemberStanding(standings=standings)
        }
        if self._standing is StandingState.ACTIVE:
            shown[window_uri(self._place.id)] = PlaceWindow(
                generation=self._generation,
                starts_at=1,
                entries=tuple(self._entries),
                present=None
                if Variant.WINDOW_WITHOUT_PRESENT in self._variants
                else self._present(),
            )
        self._resources.readable[self.agent] = shown

    def _present(self) -> tuple[Party, ...]:
        member = (self._agent_party(),) if self._member_present else ()
        return (*self._seated, *member)

    def _agent_party(self) -> Party:
        return Party(principal=self.agent, kind=PartyKind.AGENT)

    def _a_person(self) -> Party:
        self._people += 1
        return Party(principal=a_member(f"person-{self._people}"), kind=PartyKind.PERSON)

    @staticmethod
    def _listing(entry: PlaceEntry, joiner: Party) -> PlaceEntry:
        return entry.model_copy(
            update={
                "audience": (*(entry.audience or ()), joiner),
                "present": (*(entry.present or ()), joiner),
            }
        )
