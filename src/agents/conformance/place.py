"""The scenarios that prove how a join, a leave, a stay and a relayed call move a place's
records."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import ClassVar

from pydantic import SecretStr

from agents.conformance.host import AtPlaceCall, PlaceHost
from agents.conformance.session import PortalSession, open_portal_session
from agents.mcp_client import Relayed
from agents.member import (
    CallMeta,
    Party,
    PartyKind,
    PlaceEntry,
    PlaceRef,
    PlaceWindow,
    RelayedCallRefusal,
)
from agents.tools import ToolOutcome

_WINDOW_CARRIES_PRESENT = "the window carries present"


class PlaceScenarios:
    """The scenarios a host's tests run against its own MCP endpoint, as a runner reaches it.

    A host subclasses this in one test module and supplies a fixture ``place_host`` that yields
    its ``PlaceHost``; each scenario cites the rules of ``docs/hearing.md`` it proves. The scenarios
    are synchronous and run the member client on the host's portal. A scenario seats at most the
    parties the host's place admits: beside the opener, the agent and the parties
    ``PlaceHost.call_at_place`` seats, it adds one party of its own, a person through
    ``seat_person``, or the opener's own agent through ``seat_own_agent``.

    The scenarios that relay a call tell it as a runner does: from the latest read of the window,
    with the people in it as the call's ``listeners`` and no one ``concerned``.
    """

    wake_within_seconds: ClassVar[float] = 10
    """How long the member waits for a wake the host owes it; a host's subclass raises it by
    assigning it."""

    def _session(
        self, place_host: PlaceHost, bearer: Callable[[], SecretStr] | None = None
    ) -> AbstractContextManager[PortalSession]:
        """The host's agent account, or the holder of ``bearer``, as a runner reaches the app."""
        return open_portal_session(
            place_host.app,
            place_host.portal,
            place_host.url,
            place_host.agent_bearer if bearer is None else bearer,
            wake_within_seconds=self.wake_within_seconds,
        )

    def test_a_join_and_a_leave_wake_the_member_and_move_present_hearing_34_35_36(
        self, place_host: PlaceHost
    ) -> None:
        """HEARING-34, HEARING-35, HEARING-36: a person's seating changes the window's ``present``
        and wakes the member, an entry written before it lists the person in neither ``audience``
        nor ``present``, and the person's leave takes them out of ``present`` and wakes the member
        again."""
        agent = Party(principal=place_host.agent, kind=PartyKind.AGENT)
        place = place_host.open_place()
        place_host.invite_agent(place)
        with self._session(place_host) as member:
            member.accept(place)
            call = place_host.call_at_place(place)
            written = _entries_written_by(member, place, lambda _read: _call_succeeds(member, call))
            _expect(bool(written), "the call writes an entry")
            written_seqs = {entry.seq for entry in written}

            with member.listening() as wakes:
                joiner = place_host.seat_person(place)
                wakes.of_window(place)
                joined = member.window(place)
                joined_present = _required(joined.present, _WINDOW_CARRIES_PRESENT)
                _expect(agent in joined_present, "present keeps the member after the join")
                _expect(joiner in joined_present, "present holds the joiner after the join")
                earlier = [entry for entry in joined.entries if entry.seq in written_seqs]
                _expect(bool(earlier), "the entry written before the join is still in the window")
                stamped = all(
                    entry.audience is not None and entry.present is not None for entry in earlier
                )
                _expect(stamped, "an entry carries its audience and its present")
                listed = [
                    party
                    for entry in earlier
                    for party in (*(entry.audience or ()), *(entry.present or ()))
                ]
                _expect(joiner not in listed, "an earlier entry leaves the joiner out")

                place_host.unseat_person(place, joiner)
                wakes.of_window(place)
                left_present = _required(member.window(place).present, _WINDOW_CARRIES_PRESENT)
                _expect(joiner not in left_present, "present drops the person after the leave")
                _expect(agent in left_present, "present keeps the member after the leave")

    def test_two_stays_have_two_generations_hearing_37(self, place_host: PlaceHost) -> None:
        """HEARING-37: the window's ``generation`` of a stay differs from that of the stay before
        it."""
        place = place_host.open_place()
        generations: list[str] = []
        with self._session(place_host) as member:
            for _ in range(2):
                place_host.invite_agent(place)
                member.accept(place)
                generations.append(member.window(place).generation)
                place_host.send_agent_away(place)
        _expect(len(set(generations)) == 2, "two stays have two window generations")

    def test_a_relayed_entry_carries_by_audience_present_and_origin_hearing_34_35_147_155(
        self, place_host: PlaceHost
    ) -> None:
        """HEARING-34, HEARING-35, HEARING-147, HEARING-155: the entry that a relayed call of the
        member wrote carries ``by``, ``audience`` and ``present`` and names the member as its
        ``origin``. No other entry is judged: whether a line the app writes without a doer carries
        them is left open."""
        agent = Party(principal=place_host.agent, kind=PartyKind.AGENT)
        place = place_host.open_place()
        place_host.invite_agent(place)
        with self._session(place_host) as member:
            member.accept(place)
            entry = _entry_a_relayed_call_writes(member, place, place_host.call_at_place(place))
            _required(entry.by, "the entry the call wrote carries by")
            _required(entry.audience, "the entry the call wrote carries its audience")
            _required(entry.present, "the entry the call wrote carries its present")
            _expect(
                entry.origin == agent, "the entry the call wrote names the member as its origin"
            )

    def test_a_cut_seat_stays_present_and_in_the_view_not_in_a_line_hearing_34_35_146_150(
        self, place_host: PlaceHost
    ) -> None:
        """HEARING-34, HEARING-35, HEARING-146, HEARING-150: while a party's delivery is cut, the
        entry a relayed call writes leaves it out of its ``audience`` and keeps it in its
        ``present``, the window's ``present`` keeps it, and so does the view's ``audience`` where
        the place serves a view."""
        place = place_host.open_place()
        place_host.invite_agent(place)
        with self._session(place_host) as member:
            member.accept(place)
            call = place_host.call_at_place(place)
            cut = place_host.cut_delivery(place)
            entry = _entry_a_relayed_call_writes(member, place, call)
            audience = _required(
                entry.audience, "the entry written during the cut carries its audience"
            )
            _expect(
                cut not in audience,
                "an entry's audience leaves out the party whose delivery is cut",
            )
            present = _required(
                entry.present, "the entry written during the cut carries its present"
            )
            _expect(cut in present, "an entry's present keeps the party whose delivery is cut")
            window_present = _required(member.window(place).present, _WINDOW_CARRIES_PRESENT)
            _expect(
                cut in window_present, "the window's present keeps the party whose delivery is cut"
            )
            view = member.view(place)
            if view is not None:
                view_audience = _required(view.audience, "the view carries its audience")
                _expect(
                    cut in view_audience,
                    "the view's audience keeps the party whose delivery is cut",
                )

    def test_a_join_refuses_a_stale_call_then_names_its_parties_hearing_36_149_153_154(
        self, place_host: PlaceHost
    ) -> None:
        """HEARING-36, HEARING-149, HEARING-153, HEARING-154: a call told from the window before a
        join is refused ``audience_changed``, and told from a read after the join it passes guarded
        and answers its parties. A call whose answer shows the place tells the window's ``present``
        and the people the place is shown to, the view's ``audience`` where the place serves a view;
        any other answer tells empty sets. The mechanism is KEEP-6, KEEP-8 and KEEP-18; this proves
        that the host's join reaches the window its own guard reads."""
        place = place_host.open_place()
        place_host.invite_agent(place)
        with self._session(place_host) as member:
            member.accept(place)
            call = place_host.call_at_place(place)
            before = member.window(place)
            joiner = place_host.seat_person(place)
            refusal = member.relay(call.name, call.arguments, _told_by(before))
            _expect(
                refusal is RelayedCallRefusal.AUDIENCE_CHANGED,
                f"a call told before a join is refused audience_changed: {refusal}",
            )

            told_after = _told_by(member.window(place))
            relayed = _passed(member.relay(call.name, call.arguments, told_after))
            _expect(relayed.guarded, "the call told after the join passes guarded")
            parties = _required(
                relayed.parties, "the answer to a passed relayed call tells its parties"
            )
            if not call.shows_place:
                _expect(not parties.present, "an answer that shows nobody tells an empty present")
                _expect(not parties.audience, "an answer that shows nobody tells an empty audience")
                return
            window_present = _required(member.window(place).present, _WINDOW_CARRIES_PRESENT)
            _expect(
                set(parties.present) == set(window_present),
                "a showing answer's present is the window's present",
            )
            _expect(joiner in parties.audience, "a showing answer's audience holds the joiner")
            view = member.view(place)
            if view is not None:
                view_audience = _required(view.audience, "the view carries its audience")
                _expect(
                    set(parties.audience) == set(view_audience),
                    "a showing answer's audience is the view's audience",
                )

    def test_a_caller_that_is_no_agent_account_reads_no_party_field_hearing_148_151(
        self, place_host: PlaceHost
    ) -> None:
        """HEARING-148, HEARING-151: the opener's own agent reads the window without ``present`` and
        its entries without ``by``, ``audience``, ``present`` or ``origin``, and its relayed call is
        refused ``not_an_agent_account``, though the member's own relayed call wrote an entry. The
        mechanism is HEARING-152, KEEP-7 and ``without_parties``."""
        place = place_host.open_place()
        own_agent = place_host.seat_own_agent(place)
        place_host.invite_agent(place)
        with (
            self._session(place_host) as member,
            self._session(place_host, lambda: own_agent) as own,
        ):
            member.accept(place)
            call = place_host.call_at_place(place)
            _entry_a_relayed_call_writes(member, place, call)

            window = own.window(place)
            _expect(
                window.present is None,
                "a caller that is no agent account reads the window without present",
            )
            _expect(bool(window.entries), "the own agent reads the entry the member's call wrote")
            fields = [
                (entry.by, entry.audience, entry.present, entry.origin) for entry in window.entries
            ]
            _expect(
                fields == [(None,) * 4] * len(fields),
                "a caller that is no agent account reads each entry without a party field",
            )
            refusal = own.relay(call.name, call.arguments, CallMeta(told_present=()))
            _expect(
                refusal is RelayedCallRefusal.NOT_AN_AGENT_ACCOUNT,
                f"a caller that is no agent account is refused not_an_agent_account: {refusal}",
            )

    def test_an_agent_account_reads_every_party_field_hearing_148_151(
        self, place_host: PlaceHost
    ) -> None:
        """HEARING-148, HEARING-151: the realm's agent account reads the window's ``present`` and,
        on the entry its relayed call wrote, ``by``, ``audience``, ``present`` and ``origin``, while
        the opener's own agent is seated at the place."""
        place = place_host.open_place()
        place_host.seat_own_agent(place)
        place_host.invite_agent(place)
        with self._session(place_host) as member:
            member.accept(place)
            entry = _entry_a_relayed_call_writes(member, place, place_host.call_at_place(place))
            _required(member.window(place).present, "an agent account reads the window's present")
            fields = (entry.by, entry.audience, entry.present, entry.origin)
            _expect(
                None not in fields,
                "an agent account reads the entry's by, audience, present and origin",
            )


def _expect(condition: bool, message: str) -> None:
    """Fails the scenario with ``message`` unless the condition holds."""
    if not condition:
        raise AssertionError(message)


def _required[Value](value: Value | None, message: str) -> Value:
    """The value, or a failure of the scenario with ``message`` when the app left it out."""
    if value is None:
        raise AssertionError(message)
    return value


def _call_succeeds(member: PortalSession, call: AtPlaceCall) -> None:
    outcome = member.invoke(call.name, call.arguments)
    _expect(not outcome.is_error, f"the at_place call succeeds: {outcome.content}")


def _told_by(window: PlaceWindow) -> CallMeta:
    """The meta of a call told from this read of the window: the people in it listen, and no one
    else is concerned."""
    present = window.present or ()
    listeners = tuple(party.principal for party in present if party.kind is PartyKind.PERSON)
    return CallMeta(told_present=present, listeners=listeners, concerned=())


def _passed(answered: Relayed[ToolOutcome] | RelayedCallRefusal) -> Relayed[ToolOutcome]:
    """The answer of a relayed call that the front let through, whatever its tool's outcome."""
    if not isinstance(answered, Relayed):
        raise AssertionError(f"the front lets the relayed call through: {answered}")
    return answered


def _entries_written_by(
    member: PortalSession, place: PlaceRef, act: Callable[[PlaceWindow], object]
) -> list[PlaceEntry]:
    """The entries that ``act`` writes; it is given the window read just before."""
    before = member.window(place)
    known = {entry.seq for entry in before.entries}
    act(before)
    return [entry for entry in member.window(place).entries if entry.seq not in known]


def _entry_a_relayed_call_writes(
    member: PortalSession, place: PlaceRef, call: AtPlaceCall
) -> PlaceEntry:
    """The one entry the call writes, relayed as told from the latest read of the window."""
    written = _entries_written_by(
        member,
        place,
        lambda before: _passed(member.relay(call.name, call.arguments, _told_by(before))),
    )
    _expect(len(written) == 1, "the relayed call writes one entry")
    return written[0]
