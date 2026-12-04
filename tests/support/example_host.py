"""An example host of the shared suite: a place served by the library's real person front.

The front sits behind the scripted gate inside Starlette's test client, whose portal runs the
app's lifespan, as a host serves its app. The place model is the example's own: a person seated
and unseated, a seat whose delivery is cut, entries stamped with who was there, a view beside the
window, the answer parties of a relayed call, the opener's own agent, and a window ``generation``
for each stay. A ``Variant`` changes one thing; a fault breaks one rule of ``docs/hearing.md``.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from enum import StrEnum

from anyio.from_thread import BlockingPortal
from pydantic import SecretStr

from agents.conformance import AtPlaceCall
from agents.mcp_server import (
    InMemoryPlaceStore,
    PersonRequest,
    PersonTool,
    ResourceChanges,
    tell_answer_parties,
)
from agents.mcp_wire import AsgiApp
from agents.member import (
    ACCEPT_INVITATION_TOOL,
    STANDING_URI,
    AnswerParties,
    MemberStanding,
    Party,
    PartyKind,
    PlaceEntry,
    PlaceRef,
    PlaceView,
    PlaceWindow,
    StandingState,
)
from agents.tools import JsonObject, Principal, ToolKind, ToolOutcome
from tests.support.mcp_server_support import (
    HOST_MCP_URL,
    MemberApp,
    a_member,
    a_standing,
    served_app,
    serving,
    view_uri,
    window_uri,
)
from tests.support.member_session_support import SUBJECT, MemberTools, a_bearer_let_in
from tests.support.scripted_gate import ScriptedGate
from tests.support.tool_facts import facts_of

AT_PLACE_TOOL = "mark"
KIND = "call"


class Variant(StrEnum):
    """What the example does differently; the value of a fault is the id of the case that uses
    it, and ``SIGNALS_THE_STANDING_FIRST``, ``ANSWER_SHOWS_NOBODY`` and ``SERVES_NO_VIEW`` are
    other hosts the scenarios pass on. ``VIEW_LISTED_BUT_NOT_SERVED`` breaks the session's duty to
    read the view its standing lists, no rule of ``docs/hearing.md``."""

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
    ENTRY_WITHOUT_BY = "entry_without_by_hearing_34"
    RELAYED_ENTRY_WITHOUT_ORIGIN = "relayed_entry_without_origin_hearing_147"
    CUT_PARTY_IN_THE_ENTRYS_AUDIENCE = "cut_party_in_the_entrys_audience_hearing_34"
    CUT_PARTY_LEAVES_PRESENT = "cut_party_leaves_present_hearing_35"
    VIEW_DROPS_THE_CUT_SEAT = "view_drops_the_cut_seat_hearing_146"
    ANSWER_TELLS_NO_PARTIES = "answer_tells_no_parties_hearing_149"
    SHOWING_ANSWER_PRESENT_NOT_THE_WINDOWS = "showing_answer_present_not_the_windows_hearing_149"
    SHOWING_ANSWER_AUDIENCE_NOT_THE_VIEWS = "showing_answer_audience_not_the_views_hearing_149"
    ANSWER_SHOWING_NOBODY_TELLS_PARTIES = "answer_showing_nobody_tells_parties_hearing_149"
    OWN_AGENT_COUNTED_AS_AGENT_ACCOUNT = "own_agent_counted_as_agent_account_hearing_148"
    AGENT_ACCOUNT_NOT_COUNTED = "agent_account_not_counted_hearing_148"
    SIGNALS_THE_STANDING_FIRST = "signals_the_standing_first"
    ANSWER_SHOWS_NOBODY = "answer_shows_nobody"
    SERVES_NO_VIEW = "serves_no_view"
    VIEW_LISTED_BUT_NOT_SERVED = "view_listed_but_not_served"


class ExampleHost:
    """One place, one agent account and the people who come and go; a ``PlaceHost``."""

    def __init__(self, *variants: Variant) -> None:
        self._variants = frozenset(variants)
        self._resources = MemberApp()
        self._changes = ResourceChanges(InMemoryPlaceStore())
        self._gate = ScriptedGate(
            self._resources,
            tools=self._tools(),
            changes=self._changes,
            offered_tools=self._offered,
        )
        self._app = served_app(self._gate.front, self._gate)
        self._bearer = a_bearer_let_in(
            self._gate,
            agent_account=Variant.AGENT_ACCOUNT_NOT_COUNTED not in self._variants,
        )
        self._portal: BlockingPortal | None = None
        self._people = 0
        self._place = PlaceRef(kind=KIND, id="place-1")
        self._standing: StandingState | None = None
        self._opener: Party | None = None
        self._seated: list[Party] = []
        self._cut: list[Party] = []
        self._own_agent_seated = False
        self._member_present = True
        self._entries: list[PlaceEntry] = []
        self._generation = ""

    @contextmanager
    def serving(self) -> Iterator[ExampleHost]:
        with serving(self._app) as portal:
            self._portal = portal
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
        return HOST_MCP_URL

    @property
    def agent(self) -> Principal:
        return a_member(SUBJECT)

    def agent_bearer(self) -> SecretStr:
        return self._bearer

    def open_place(self) -> PlaceRef:
        self._opener = self._a_person()
        self._seated = [self._opener]
        self._cut = []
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

    def cut_delivery(self, place: PlaceRef) -> Party:
        cut = self._opener
        assert cut is not None, "a person opened the place"
        if Variant.CUT_PARTY_LEAVES_PRESENT in self._variants:
            self._seated = [seated for seated in self._seated if seated != cut]
        self._cut.append(cut)
        self._show()
        self.portal.call(self._signal, window_uri(place.id))
        return cut

    def seat_own_agent(self, place: PlaceRef) -> SecretStr:
        assert self._opener is not None, "a person opened the place"
        self._own_agent_seated = True
        self._show()
        return a_bearer_let_in(
            self._gate,
            self._opener.principal.sub,
            agent_account=Variant.OWN_AGENT_COUNTED_AS_AGENT_ACCOUNT in self._variants,
        )

    def call_at_place(self, place: PlaceRef) -> AtPlaceCall:
        return AtPlaceCall(AT_PLACE_TOOL, {"place": place.id}, shows_place=self._shows_place)

    @property
    def _shows_place(self) -> bool:
        nobody = {Variant.ANSWER_SHOWS_NOBODY, Variant.ANSWER_SHOWING_NOBODY_TELLS_PARTIES}
        return not nobody & self._variants

    async def _offered(self, principal: Principal) -> frozenset[str]:
        """The tools the example offers a principal by its seat: the agent accepts while invited
        and marks once seated, and the opener's own agent marks once it is seated."""
        if principal == self.agent:
            offered = {
                None: set[str](),
                StandingState.INVITED: {ACCEPT_INVITATION_TOOL},
                StandingState.ACTIVE: {ACCEPT_INVITATION_TOOL, AT_PLACE_TOOL},
            }
            return frozenset(offered[self._standing])
        if self._own_agent_seated and self._opener and principal == self._opener.principal:
            return frozenset({AT_PLACE_TOOL})
        return frozenset()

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

    async def _marked(self, request: PersonRequest, _arguments: JsonObject) -> ToolOutcome:
        parties = self._present()
        stamped = Variant.ENTRY_WITHOUT_AUDIENCE_AND_PRESENT not in self._variants
        reached = (
            parties
            if Variant.CUT_PARTY_IN_THE_ENTRYS_AUDIENCE in self._variants
            else tuple(party for party in parties if party not in self._cut)
        )
        by = None if Variant.ENTRY_WITHOUT_BY in self._variants else self._agent_party()
        origin = (
            Party(principal=request.principal, kind=PartyKind.AGENT)
            if request.call is not None
            and Variant.RELAYED_ENTRY_WITHOUT_ORIGIN not in self._variants
            else None
        )
        self._entries.append(
            PlaceEntry(
                seq=len(self._entries) + 1,
                kind="move",
                name="mark",
                text="marked",
                own=True,
                by=by,
                audience=reached if stamped else None,
                present=parties if stamped else None,
                origin=origin,
            )
        )
        self._show()
        await self._signal(window_uri(self._place.id))
        answer = self._answer_parties()
        if answer is not None:
            tell_answer_parties(request.scope, answer)
        return ToolOutcome("{}", is_error=False)

    async def _signal(self, uri: str) -> None:
        if Variant.SIGNALS_THE_STANDING_FIRST in self._variants:
            await self._changes.changed(self.agent, STANDING_URI)
        await self._changes.changed(self.agent, uri)

    def _show(self) -> None:
        standings = (
            ()
            if self._standing is None
            else (
                a_standing(
                    self._place.id,
                    self._standing,
                    serves_view=Variant.SERVES_NO_VIEW not in self._variants,
                ),
            )
        )
        shown: dict[str, MemberStanding | PlaceWindow | PlaceView] = {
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
            if not {Variant.SERVES_NO_VIEW, Variant.VIEW_LISTED_BUT_NOT_SERVED} & self._variants:
                shown[view_uri(self._place.id)] = PlaceView(
                    revision=1, awaits_you=False, state={}, audience=self._shown_to()
                )
        self._resources.readable[self.agent] = shown
        if self._own_agent_seated and self._opener is not None:
            own = {uri: record for uri, record in shown.items() if uri != STANDING_URI}
            self._resources.readable[self._opener.principal] = own

    def _shown_to(self) -> tuple[Party, ...]:
        """Whom the example shows the place's state to: every seat, a cut one too."""
        present = self._present()
        if Variant.VIEW_DROPS_THE_CUT_SEAT in self._variants:
            return tuple(party for party in present if party not in self._cut)
        return present

    def _answer_parties(self) -> AnswerParties | None:
        """The parties the example tells of a relayed call's answer, or none."""
        if Variant.ANSWER_TELLS_NO_PARTIES in self._variants:
            return None
        if not self._shows_place and (
            Variant.ANSWER_SHOWING_NOBODY_TELLS_PARTIES not in self._variants
        ):
            return AnswerParties(audience=(), present=())
        present = self._present()
        audience = self._shown_to()
        if Variant.SHOWING_ANSWER_PRESENT_NOT_THE_WINDOWS in self._variants:
            present = audience = (self._agent_party(),)
        if Variant.SHOWING_ANSWER_AUDIENCE_NOT_THE_VIEWS in self._variants:
            audience = tuple(party for party in present if party != self._agent_party())
        return AnswerParties(audience=audience, present=present)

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
