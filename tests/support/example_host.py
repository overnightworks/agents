"""The example host of the shared suite: a place served by the library's real person front, whose
calls ``agents.calling`` decides.

The front sits behind the scripted gate inside Starlette's test client, whose portal runs the
app's lifespan, as a host serves its app. The place model is the example's own: a person seated
and unseated, a seat whose delivery is cut, entries stamped with who was there, a view beside the
window, the answer parties of a relayed call, the opener's own agent, and a window ``generation``
for each stay. The agent is invited only while it listens, and its accept, its decline and the
send-away are the book's decisions on the real clock. A ``Variant`` changes one thing; a fault
breaks one assertion of a scenario.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from datetime import UTC, datetime
from enum import StrEnum

import pytest
from pydantic import SecretStr

from agents.calling import (
    AcceptRefused,
    BookEntry,
    InviteRefusal,
    after_send_away,
    check_accept,
    check_decline,
    invite,
    standing,
)
from agents.conformance import AtPlaceCall
from agents.mcp_server import Caller, PersonRequest, PersonTool, RelayedOrigin
from agents.mcp_server.listen import ResourceChanges
from agents.mcp_server.memory_place_store import InMemoryPlaceStore
from agents.mcp_server.route_call import tell_answer_parties
from agents.member import (
    ACCEPT_INVITATION_TOOL,
    DECLINE_INVITATION_TOOL,
    SET_TURN_STATE_TOOL,
    STANDING_URI,
    AcceptInvitationArguments,
    AcceptInvitationRefusal,
    AcceptInvitationRefused,
    AnswerParties,
    CallReference,
    DeclineInvitationArguments,
    DeclineInvitationRefusal,
    DeclineInvitationRefused,
    MemberStanding,
    Party,
    PartyKind,
    PlaceEntry,
    PlaceRef,
    PlaceView,
    PlaceWindow,
    SetTurnStateRefusal,
    SetTurnStateRefused,
    StandingState,
    member_arguments,
)
from agents.tools import JsonObject, ToolKind, ToolOutcome
from tests.support.calling_facts import accept_facts, call_facts, failing_fact
from tests.support.example_endpoint import ExampleEndpoint
from tests.support.mcp_server_support import MemberApp, view_uri, window_uri
from tests.support.member_session_support import MemberTools, a_bearer_let_in
from tests.support.place_store_support import a_member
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
    EARLIER_ENTRY_LISTS_THE_JOINER = "earlier_entry_lists_the_joiner_hearing_156"
    LATER_ENTRY_LISTS_THE_LEAVER = "later_entry_lists_the_leaver_hearing_156"
    JOIN_DROPS_THE_MEMBER_FROM_PRESENT = "join_drops_the_member_from_present_hearing_35"
    LEAVE_DROPS_THE_MEMBER_FROM_PRESENT = "leave_drops_the_member_from_present_hearing_35"
    WINDOW_WITHOUT_PRESENT = "window_without_present_hearing_35"
    ENTRY_WITHOUT_AUDIENCE_AND_PRESENT = "entry_without_audience_and_present_hearing_34_156"
    SECOND_STAY_REPEATS_THE_GENERATION = "second_stay_repeats_the_generation_hearing_37"
    ENTRY_WITHOUT_BY = "entry_without_by_hearing_34"
    RELAYED_ENTRY_WITHOUT_ORIGIN = "relayed_entry_without_origin_hearing_147"
    RELAYED_ENTRY_WITHOUT_ITS_REFERENCE = "relayed_entry_without_its_reference_hearing_193"
    RELAYED_ENTRY_REPEATS_THE_FIRST_REFERENCE = (
        "relayed_entry_repeats_the_first_reference_hearing_193"
    )
    REFERENCE_KEPT_FOR_A_CALL_THAT_LACKED_ONE = (
        "reference_kept_for_a_call_that_lacked_one_hearing_193"
    )
    CUT_PARTY_IN_THE_ENTRYS_AUDIENCE = "cut_party_in_the_entrys_audience_hearing_34"
    CUT_PARTY_LEAVES_PRESENT = "cut_party_leaves_present_hearing_35_156"
    VIEW_DROPS_THE_CUT_SEAT = "view_drops_the_cut_seat_hearing_146"
    ANSWER_TELLS_NO_PARTIES = "answer_tells_no_parties_hearing_149"
    SHOWING_ANSWER_PRESENT_NOT_THE_WINDOWS = "showing_answer_present_not_the_windows_hearing_153"
    SHOWING_ANSWER_AUDIENCE_NOT_THE_VIEWS = "showing_answer_audience_not_the_views_hearing_153"
    ANSWER_SHOWING_NOBODY_TELLS_PARTIES = "answer_showing_nobody_tells_parties_hearing_154"
    OWN_AGENT_COUNTED_AS_AGENT_ACCOUNT = "own_agent_counted_as_agent_account_hearing_151"
    AGENT_ACCOUNT_NOT_COUNTED = "agent_account_not_counted_hearing_151"
    SIGNALS_THE_STANDING_FIRST = "signals_the_standing_first"
    ANSWER_SHOWS_NOBODY = "answer_shows_nobody"
    SERVES_NO_VIEW = "serves_no_view"
    VIEW_LISTED_BUT_NOT_SERVED = "view_listed_but_not_served"
    STANDING_LISTS_THE_PLACE_TWICE = "standing_lists_the_place_twice_calling_6"
    INVITATION_DOES_NOT_WAKE = "invitation_does_not_wake_calling_6"
    INVITATION_WAKES_BUT_DOES_NOT_STAND = "invitation_wakes_but_does_not_stand_calling_6"
    ACCEPT_TAKES_A_WRONG_ID = "accept_takes_a_wrong_id_calling_7"
    REFUSED_ACCEPT_ENDS_THE_INVITATION = "stale_accept_ends_the_invitation_calling_7"
    ACCEPT_WITH_A_LOOK_REFUSED = "accept_with_a_look_is_refused_calling_41"
    ACCEPT_TOOL_WITHOUT_LOOKS = "accept_tool_declares_no_looks_calling_41"
    ACCEPTED_PLACE_NOT_ACTIVE = "accepted_place_is_not_active_calling_7"
    ACCEPT_DOES_NOT_WAKE = "accept_does_not_wake"
    USED_INVITATION_ACCEPTED_AGAIN = "used_invitation_is_accepted_again_calling_7"
    USED_INVITATION_DECLINED = "used_invitation_is_declined_calling_30"
    REFUSED_SECOND_ANSWER_UNSEATS = "refused_second_answer_unseats_calling_7"
    SERVES_NO_DECLINE = "serves_no_decline_tool_calling_30"
    DECLINE_TAKES_A_WRONG_ID = "decline_takes_a_wrong_id_calling_30"
    REFUSED_DECLINE_ENDS_THE_INVITATION = "stale_decline_ends_the_invitation_calling_30"
    TRUE_DECLINE_REFUSED = "true_decline_is_refused_calling_30"
    DECLINE_LEAVES_THE_INVITATION = "decline_leaves_the_invitation_calling_30"
    DECLINE_DOES_NOT_WAKE = "decline_does_not_wake_calling_30"
    DECLINE_RAISES_THE_EPOCH = "decline_raises_the_epoch_calling_30"
    CALL_AFTER_DECLINE_REFUSED = "call_after_decline_is_refused_calling_31"
    SEND_AWAY_DOES_NOT_WAKE = "send_away_does_not_wake_calling_10"
    SEND_AWAY_KEEPS_THE_PLACE = "send_away_keeps_the_place_calling_10"
    SEND_AWAY_KEEPS_THE_EPOCH = "send_away_keeps_the_epoch_calling_10"
    CALL_AFTER_SEND_AWAY_REFUSED = "call_after_send_away_is_refused_calling_12"
    ACCEPT_TAKES_ANY_INVITATION = "old_accept_is_taken_calling_10"
    SERVES_NO_TURN_STATE = "serves_no_turn_state_tool_calling_34"
    TURN_STATE_TAKEN_WHILE_INVITED = "turn_state_taken_while_invited_calling_34"
    TURN_STATE_REFUSED_WHILE_SEATED = "turn_state_refused_while_seated_calling_33"
    TURN_STATE_TAKEN_AFTER_SEND_AWAY = "turn_state_taken_after_send_away_calling_34"


class ExampleHost(ExampleEndpoint):
    """One place, one agent account and the people who come and go; a ``PlaceHost`` and so a
    ``CallingHost``."""

    def __init__(self, *variants: Variant) -> None:
        self._variants = frozenset(variants)
        self._resources = MemberApp()
        self._changes = ResourceChanges(InMemoryPlaceStore())
        super().__init__(
            self._resources,
            tools=self._tools(),
            agent_account=Variant.AGENT_ACCOUNT_NOT_COUNTED not in self._variants,
            changes=self._changes,
            offered_tools=self._offered,
        )
        self._people = 0
        self._place = PlaceRef(kind=KIND, id="place-1")
        self._book: BookEntry | None = None
        self._seat_held = False
        self._sent_away = False
        self._refuses_calls = False
        self._opener: Party | None = None
        self._seated: list[Party] = []
        self._cut: list[Party] = []
        self._left: list[Party] = []
        self._own_agent_seated = False
        self._member_present = True
        self._entries: list[PlaceEntry] = []
        self._generation = ""
        self._kept_reference: CallReference | None = None

    def open_place(self) -> PlaceRef:
        self._opener = self._a_person()
        self._seated = [self._opener]
        self._cut = []
        self._show()
        return self._place

    def invite_agent(self, place: PlaceRef) -> None:
        listens = self.portal.call(self._changes.listens_to, self.agent, STANDING_URI)
        rights = failing_fact(InviteRefusal.NOT_A_MEMBER) if self._refuses_calls else {}
        decided = invite(
            self._book,
            call_facts(agent_listens=listens, agent_seated=self._seat_held, **rights),
            invitation_id=secrets.token_hex(8),
            now=datetime.now(UTC),
        )
        if isinstance(decided, InviteRefusal):
            raise AssertionError(f"the call is refused: {decided}")
        if Variant.INVITATION_WAKES_BUT_DOES_NOT_STAND not in self._variants:
            self._book = decided.entry
        self._show()
        if Variant.INVITATION_DOES_NOT_WAKE not in self._variants:
            self.portal.call(self._signal, STANDING_URI)

    def send_agent_away(self, place: PlaceRef) -> None:
        sent = after_send_away(self._book)
        if Variant.SEND_AWAY_KEEPS_THE_EPOCH in self._variants:
            sent = BookEntry(epoch=sent.epoch - 1)
        self._book = sent
        self._sent_away = True
        if Variant.SEND_AWAY_KEEPS_THE_PLACE not in self._variants:
            self._seat_held = False
        self._refuses_calls = Variant.CALL_AFTER_SEND_AWAY_REFUSED in self._variants
        self._show()
        if Variant.SEND_AWAY_DOES_NOT_WAKE not in self._variants:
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
        self._left.append(party)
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

    async def _offered(self, caller: Caller) -> frozenset[str]:
        """The tools the example offers a caller: the agent its member tools at all times, so that
        a late answer is refused by the app's record, and the mark once it is seated; the opener's
        own agent the mark once it is seated."""
        principal = caller.principal
        if principal == self.agent:
            offered = {ACCEPT_INVITATION_TOOL, DECLINE_INVITATION_TOOL, SET_TURN_STATE_TOOL}
            if self._seat_held:
                offered.add(AT_PLACE_TOOL)
            if Variant.SERVES_NO_DECLINE in self._variants:
                offered.remove(DECLINE_INVITATION_TOOL)
            if Variant.SERVES_NO_TURN_STATE in self._variants:
                offered.remove(SET_TURN_STATE_TOOL)
            return frozenset(offered)
        if self._own_agent_seated and self._opener and principal == self._opener.principal:
            return frozenset({AT_PLACE_TOOL})
        return frozenset()

    def _tools(self) -> list[PersonTool]:
        facts = facts_of(ToolKind.AT_PLACE, place_argument="place", place_kind=KIND)
        undeclared = (
            frozenset({"looks"})
            if Variant.ACCEPT_TOOL_WITHOUT_LOOKS in self._variants
            else frozenset[str]()
        )
        declared = MemberTools(undeclared=undeclared, app_tools={AT_PLACE_TOOL: facts}).served()
        handlers = {
            ACCEPT_INVITATION_TOOL: self._accepted,
            DECLINE_INVITATION_TOOL: self._declined,
            SET_TURN_STATE_TOOL: self._turn_stated,
            AT_PLACE_TOOL: self._marked,
        }
        if Variant.SERVES_NO_DECLINE in self._variants:
            del handlers[DECLINE_INVITATION_TOOL]
        if Variant.SERVES_NO_TURN_STATE in self._variants:
            del handlers[SET_TURN_STATE_TOOL]
        return [
            PersonTool(tool.declaration, handlers[tool.declaration.name])
            for tool in declared
            if tool.declaration.name in handlers
        ]

    async def _accepted(self, _request: PersonRequest, arguments: JsonObject) -> ToolOutcome:
        acceptance = self._as_the_app_reads(member_arguments(AcceptInvitationArguments, arguments))
        if Variant.USED_INVITATION_ACCEPTED_AGAIN in self._variants and self._seat_held:
            return ToolOutcome("{}", is_error=False)
        decided = check_accept(
            self._book,
            acceptance,
            accept_facts(agent_seated=self._seat_held),
            now=datetime.now(UTC),
        )
        if Variant.ACCEPT_WITH_A_LOOK_REFUSED in self._variants and acceptance.looks:
            decided = AcceptRefused(refusal=AcceptInvitationRefusal.BUSY)
        if isinstance(decided, AcceptRefused):
            if Variant.REFUSED_ACCEPT_ENDS_THE_INVITATION in self._variants:
                self._drop_the_invitation()
            self._unseat_on_a_second_answer()
            refused = AcceptInvitationRefused(refused=decided.refusal)
            return ToolOutcome(refused.model_dump_json(), is_error=True)
        self._book = decided.entry
        self._seat_held = Variant.ACCEPTED_PLACE_NOT_ACTIVE not in self._variants
        self._entries = []
        self._generation = (
            "generation-1"
            if Variant.SECOND_STAY_REPEATS_THE_GENERATION in self._variants
            else secrets.token_hex(8)
        )
        self._show()
        if Variant.ACCEPT_DOES_NOT_WAKE not in self._variants:
            await self._signal(STANDING_URI)
        return ToolOutcome("{}", is_error=False)

    def _as_the_app_reads(self, acceptance: AcceptInvitationArguments) -> AcceptInvitationArguments:
        """The accept as the app reads it: a faulty one reads the standing invitation's id, or its
        id and epoch, whatever the agent named."""
        standing_invitation = None if self._book is None else self._book.invitation
        if standing_invitation is None or self._book is None:
            return acceptance
        if Variant.ACCEPT_TAKES_A_WRONG_ID in self._variants:
            return acceptance.model_copy(update={"invitation": standing_invitation.id})
        if Variant.ACCEPT_TAKES_ANY_INVITATION in self._variants:
            return acceptance.model_copy(
                update={"invitation": standing_invitation.id, "epoch": self._book.epoch}
            )
        return acceptance

    async def _declined(self, _request: PersonRequest, arguments: JsonObject) -> ToolOutcome:
        decline = member_arguments(DeclineInvitationArguments, arguments)
        standing_invitation = None if self._book is None else self._book.invitation
        if Variant.DECLINE_TAKES_A_WRONG_ID in self._variants and standing_invitation is not None:
            decline = decline.model_copy(update={"invitation": standing_invitation.id})
        if Variant.USED_INVITATION_DECLINED in self._variants and self._seat_held:
            return ToolOutcome("{}", is_error=False)
        decided = check_decline(self._book, decline, now=datetime.now(UTC))
        if Variant.TRUE_DECLINE_REFUSED in self._variants:
            decided = DeclineInvitationRefusal.STALE_INVITATION
        if isinstance(decided, DeclineInvitationRefusal):
            if Variant.REFUSED_DECLINE_ENDS_THE_INVITATION in self._variants:
                self._drop_the_invitation()
            self._unseat_on_a_second_answer()
            refused = DeclineInvitationRefused(refused=decided)
            return ToolOutcome(refused.model_dump_json(), is_error=True)
        if Variant.DECLINE_LEAVES_THE_INVITATION not in self._variants:
            self._book = decided.entry
        if Variant.DECLINE_RAISES_THE_EPOCH in self._variants:
            self._book = after_send_away(self._book)
        self._refuses_calls = Variant.CALL_AFTER_DECLINE_REFUSED in self._variants
        self._show()
        if Variant.DECLINE_DOES_NOT_WAKE not in self._variants:
            await self._signal(STANDING_URI)
        return ToolOutcome("{}", is_error=False)

    def _drop_the_invitation(self) -> None:
        if self._book is not None:
            self._book = BookEntry(epoch=self._book.epoch)
            self._show()

    def _unseat_on_a_second_answer(self) -> None:
        if Variant.REFUSED_SECOND_ANSWER_UNSEATS in self._variants and self._seat_held:
            self._seat_held = False
            self._show()

    async def _turn_stated(self, _request: PersonRequest, _arguments: JsonObject) -> ToolOutcome:
        invited = self._book is not None and self._book.invitation is not None
        taken = self._seat_held
        if Variant.TURN_STATE_TAKEN_WHILE_INVITED in self._variants:
            taken = taken or invited
        if Variant.TURN_STATE_TAKEN_AFTER_SEND_AWAY in self._variants:
            taken = taken or self._sent_away
        if Variant.TURN_STATE_REFUSED_WHILE_SEATED in self._variants:
            taken = False
        if taken:
            return ToolOutcome("{}", is_error=False)
        refused = SetTurnStateRefused(refused=SetTurnStateRefusal.NOT_HELD)
        return ToolOutcome(refused.model_dump_json(), is_error=True)

    async def _marked(self, request: PersonRequest, _arguments: JsonObject) -> ToolOutcome:
        parties = self._present()
        stamped = Variant.ENTRY_WITHOUT_AUDIENCE_AND_PRESENT not in self._variants
        lists_the_left = Variant.LATER_ENTRY_LISTS_THE_LEAVER in self._variants
        named = (*parties, *self._left) if lists_the_left else parties
        reached = (
            parties
            if Variant.CUT_PARTY_IN_THE_ENTRYS_AUDIENCE in self._variants
            else tuple(party for party in parties if party not in self._cut)
        )
        by = None if Variant.ENTRY_WITHOUT_BY in self._variants else self._agent_party()
        origin = None if Variant.RELAYED_ENTRY_WITHOUT_ORIGIN in self._variants else request.origin
        self._entries.append(
            PlaceEntry(
                seq=len(self._entries) + 1,
                kind="move",
                name="mark",
                text="marked",
                own=True,
                by=by,
                audience=reached if stamped else None,
                present=named if stamped else None,
                origin=None if origin is None else origin.party,
                origin_reference=None if origin is None else self._served_reference(origin),
            )
        )
        self._show()
        await self._signal(window_uri(self._place.id))
        answer = self._answer_parties()
        if answer is not None:
            tell_answer_parties(request.scope, answer)
        return ToolOutcome("{}", is_error=False)

    def _served_reference(self, origin: RelayedOrigin) -> CallReference | None:
        """The reference the example stamps on a line of ``origin``."""
        if Variant.RELAYED_ENTRY_WITHOUT_ITS_REFERENCE in self._variants:
            return None
        if Variant.RELAYED_ENTRY_REPEATS_THE_FIRST_REFERENCE in self._variants:
            self._kept_reference = self._kept_reference or origin.reference
            return self._kept_reference
        if Variant.REFERENCE_KEPT_FOR_A_CALL_THAT_LACKED_ONE in self._variants:
            self._kept_reference = origin.reference or self._kept_reference
            return self._kept_reference
        return origin.reference

    async def _signal(self, uri: str) -> None:
        if Variant.SIGNALS_THE_STANDING_FIRST in self._variants:
            await self._changes.changed(self.agent, STANDING_URI)
        await self._changes.changed(self.agent, uri)

    def _show(self) -> None:
        stands = standing(
            self._book,
            self._place,
            held=StandingState.ACTIVE if self._seat_held else None,
            serves_view=Variant.SERVES_NO_VIEW not in self._variants,
            parent=None,
            now=datetime.now(UTC),
        )
        standings = () if stands is None else (stands,)
        if Variant.STANDING_LISTS_THE_PLACE_TWICE in self._variants:
            standings += standings
        shown: dict[str, MemberStanding | PlaceWindow | PlaceView] = {
            STANDING_URI: MemberStanding(standings=standings)
        }
        if self._seat_held:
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


@pytest.fixture
def place_host() -> Iterator[ExampleHost]:
    with ExampleHost().serving() as host:
        yield host


@pytest.fixture
def calling_host(place_host: ExampleHost) -> ExampleHost:
    """The one example host serves the calling run too."""
    return place_host
