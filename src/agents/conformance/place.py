"""The scenarios that prove how a join, a leave and a stay move a place's window."""

from __future__ import annotations

from typing import ClassVar

from agents.conformance.host import PlaceHost
from agents.conformance.session import member_session
from agents.member import Party, PartyKind


class PlaceScenarios:
    """The scenarios a host's tests run against its own MCP endpoint, as a runner reaches it.

    A host subclasses this in one test module and supplies a fixture ``place_host`` that yields
    its ``PlaceHost``; each scenario cites the rules of ``docs/hearing.md`` it proves. The scenarios
    are synchronous and run the member client on the host's portal. A scenario seats at most the
    parties the host's place admits: beside the opener, the agent and the parties
    ``PlaceHost.call_at_place`` seats, it adds one party of its own, a person through
    ``seat_person``.
    """

    wake_within_seconds: ClassVar[float] = 10
    """How long the member waits for a wake the host owes it; a host's subclass raises it by
    assigning it."""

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
        with member_session(place_host, self.wake_within_seconds) as member:
            member.accept(place)
            call = place_host.call_at_place(place)
            known = {entry.seq for entry in member.window(place).entries}
            member.call(call)
            written = [
                entry.seq for entry in member.window(place).entries if entry.seq not in known
            ]
            assert written, "the call writes an entry"

            with member.listening() as wakes:
                joiner = place_host.seat_person(place)
                wakes.of_window(place)
                joined = member.window(place)
                assert joined.present is not None, "the window carries present"
                assert agent in joined.present and joiner in joined.present, (
                    "present holds the member and the joiner after the join"
                )
                earlier = [entry for entry in joined.entries if entry.seq in written]
                assert earlier, "the entry written before the join is still in the window"
                assert all(
                    entry.audience is not None and entry.present is not None for entry in earlier
                ), "an entry carries its audience and its present"
                listed = [
                    party
                    for entry in earlier
                    for party in (*(entry.audience or ()), *(entry.present or ()))
                ]
                assert joiner not in listed, "an entry written before the join lists the joiner"

                place_host.unseat_person(place, joiner)
                wakes.of_window(place)
                left = member.window(place)
                assert left.present is not None, "the window carries present"
                assert joiner not in left.present, "present holds the person after the leave"
                assert agent in left.present, "present lost the member after the leave"

    def test_two_stays_have_two_generations_hearing_37(self, place_host: PlaceHost) -> None:
        """HEARING-37: the window's ``generation`` of a stay differs from that of the stay before
        it."""
        place = place_host.open_place()
        generations: list[str] = []
        with member_session(place_host, self.wake_within_seconds) as member:
            for _ in range(2):
                place_host.invite_agent(place)
                member.accept(place)
                generations.append(member.window(place).generation)
                place_host.send_agent_away(place)
        assert len(set(generations)) == 2, "two stays share a window generation"
