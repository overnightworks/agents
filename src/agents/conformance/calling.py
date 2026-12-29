"""The scenarios that prove the app's half of calling an agent to a place and sending it away, and
of the turn state the agent states at its seat."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

from agents.conformance.checks import expect, required
from agents.conformance.host import CallingHost
from agents.conformance.scenario import Scenarios
from agents.conformance.session import PortalSession
from agents.member import (
    ACCEPT_INVITATION_TOOL,
    AcceptInvitationArguments,
    AcceptInvitationRefusal,
    DeclineInvitationArguments,
    DeclineInvitationReason,
    DeclineInvitationRefusal,
    Invitation,
    PlaceRef,
    SetTurnStateArguments,
    SetTurnStateRefusal,
    StandingState,
    VideoLook,
)
from agents.member_outcomes import ArgumentLeftOut, CallFailure, Delivery
from agents.turn import StopOutcome

_UNOFFERED_LOOK = VideoLook(kind="video", name="conformance-look-no-service-offers")
_LOOKS_LEFT_OUT = ArgumentLeftOut(ACCEPT_INVITATION_TOOL, "looks")
# No id an app gives an invitation ends so.
_WRONG_ID_SUFFIX = "-wrong"


class CallingScenarios(Scenarios):
    """The scenarios a host's tests run against its own MCP endpoint for ``docs/calling.md``.

    A host subclasses this in one test module and supplies a fixture ``calling_host`` that yields
    its ``CallingHost``; each scenario cites the rules it proves and names what of them it leaves
    out. ``agents.calling`` decides the rules once and this library's tests prove its decisions; a
    scenario proves what the app does behind one: the refusal on the wire, the unchanged standing,
    the wake, the seat taken or gone. "The standing" compares the place's state and its invitation
    and nothing else, because an app derives other fields from live leases.

    A scenario awaits the standing's wake of every change it makes, the invitation, the accept, the
    decline and the send-away, each on a listen opened before that change, and opens a fresh listen
    before the next one. No scenario waits for quiet, so a second signal of the same change, or one
    the scenario did not cause, can still hide a missing wake; it never fails a correct app. The
    standing is read after the call that changed it has returned, so the run does not prove that the
    app changes it before it wakes the member.
    """

    def test_an_accept_seats_the_agent_once_calling_6_7_41(self, calling_host: CallingHost) -> None:
        """CALLING-6, CALLING-7 and the "still accepts" half of CALLING-41: the invitation wakes the
        listening member and stands; an accept with a wrong invitation id is refused
        ``stale_invitation`` and leaves the standing; the true accept, with a video look whose name
        no service offers, makes the place active; the used invitation is neither accepted nor
        declined again, and the place stays active.

        Left out: of CALLING-6 the expiry and the owner's leaving; of CALLING-7 a wrong epoch,
        expiry, the owner's presence and the free seat.
        """
        place = calling_host.open_place()
        with self._session(calling_host) as member:
            invitation = _invited(member, calling_host, place)
            stood = _held(member, place)

            wrong = member.accept_invitation(_accept_of(place, invitation, suffix=_WRONG_ID_SUFFIX))
            expect(
                wrong is AcceptInvitationRefusal.STALE_INVITATION,
                f"an accept with a wrong id is refused stale_invitation: {wrong}",
            )
            expect(_held(member, place) == stood, "a refused accept leaves the standing as it was")

            _accept_seats(member, place, _accept_of(place, invitation, looks=(_UNOFFERED_LOOK,)))

            again = member.accept_invitation(_accept_of(place, invitation))
            expect(again is not None, "a used invitation is not accepted again")
            declined = member.decline_invitation(_decline_of(place, invitation))
            expect(declined is not Delivery.SENT, "a used invitation is not declined")
            expect(
                _state(member, place) is StandingState.ACTIVE,
                "a refused second accept or decline leaves the agent seated",
            )

    def test_a_decline_ends_the_call_and_leaves_the_agent_callable_calling_30_31(
        self, calling_host: CallingHost
    ) -> None:
        """CALLING-30, CALLING-31: a decline with a wrong id is refused and leaves the standing;
        the true decline wakes the member and the place is absent; the agent is invited again with
        the same epoch, and its accept seats it.

        Left out: of CALLING-30 a wrong epoch and expiry; of CALLING-31 the inviter's row showing
        busy.
        """
        place = calling_host.open_place()
        with self._session(calling_host) as member:
            first = _invited(member, calling_host, place)
            stood = _held(member, place)

            wrong = member.decline_invitation(_decline_of(place, first, suffix=_WRONG_ID_SUFFIX))
            expect(wrong is not Delivery.NOT_SERVED, "the app serves decline_invitation")
            expect(
                wrong is DeclineInvitationRefusal.STALE_INVITATION,
                f"a decline with a wrong id is refused stale_invitation: {wrong}",
            )
            expect(_held(member, place) == stood, "a refused decline leaves the standing as it was")

            with _awaiting_the_wake_of(member, "the decline"):
                answer = member.decline_invitation(_decline_of(place, first))
                expect(
                    answer is Delivery.SENT,
                    f"the app takes the decline of the standing invitation: {answer}",
                )
            expect(_held(member, place) is None, "a declined invitation leaves the place absent")

            second = _invited(member, calling_host, place)
            expect(second.epoch == first.epoch, "a decline keeps the epoch")
            _accept_seats(member, place, _accept_of(place, second))

    def test_a_send_away_ends_the_stay_and_the_agent_is_called_again_calling_10_12(
        self, calling_host: CallingHost
    ) -> None:
        """CALLING-10, CALLING-12: a send-away wakes the member and the place is absent; the agent
        is invited again with a higher epoch; the old accept is refused and leaves the new
        invitation standing; the new accept seats the agent.

        Left out: of CALLING-10 telling the place's people.
        """
        place = calling_host.open_place()
        with self._session(calling_host) as member:
            first = _invited(member, calling_host, place)
            _accept_seats(member, place, _accept_of(place, first))

            _send_away(member, calling_host, place)
            expect(_held(member, place) is None, "a send-away leaves the place absent")

            second = _invited(member, calling_host, place)
            expect(second.epoch > first.epoch, "a send-away raises the epoch")
            stood = _held(member, place)
            old = member.accept_invitation(_accept_of(place, first))
            expect(old is not None, "the accept from before the send-away is refused")
            expect(
                _held(member, place) == stood, "the old accept leaves the new invitation standing"
            )
            _accept_seats(member, place, _accept_of(place, second))


class TurnStateScenarios(Scenarios):
    """The scenarios of ``set_turn_state``, a class of its own because an app may serve none; a
    host supplies ``calling_host`` as for ``CallingScenarios`` and the wakes are awaited as
    there."""

    def test_a_turn_state_is_taken_only_at_a_held_seat_calling_33_34_48(
        self, calling_host: CallingHost
    ) -> None:
        """CALLING-33, CALLING-34, CALLING-48: a statement is refused ``not_held`` while the agent
        is only invited; ``thinking``, a stop and none are each taken while it is seated; a
        statement is refused ``not_held`` after the send-away.

        Left out: of CALLING-33 and CALLING-48 when the runner states what, and that the app's tool
        declares ``thinking``; of CALLING-34 a paused seat and keeping and dropping the value.
        """
        place = calling_host.open_place()
        answers = SetTurnStateArguments(place=place)
        with self._session(calling_host) as member:
            invitation = _invited(member, calling_host, place)
            invited = _unseated_turn_state(member, answers)
            expect(
                invited is SetTurnStateRefusal.NOT_HELD,
                f"a turn state while only invited is refused not_held: {invited}",
            )

            _accept_seats(member, place, _accept_of(place, invitation))
            for stated, statement in (
                ("thinking", SetTurnStateArguments(place=place, thinking=True)),
                ("a stop", SetTurnStateArguments(place=place, stopped=StopOutcome.UNAVAILABLE)),
                ("none", answers),
            ):
                refusal = member.set_turn_state(statement)
                expect(refusal is None, f"the turn state {stated} is taken at a seat: {refusal}")

            _send_away(member, calling_host, place)
            gone = _unseated_turn_state(member, answers)
            expect(
                gone is SetTurnStateRefusal.NOT_HELD,
                f"a turn state after the send-away is refused not_held: {gone}",
            )


@contextmanager
def _awaiting_the_wake_of(member: PortalSession, change: str) -> Generator[None]:
    """Listens while the body makes the change, and then awaits the standing's wake of it."""
    with member.listening() as wakes:
        yield
        wakes.of_standing(change)


def _invited(member: PortalSession, host: CallingHost, place: PlaceRef) -> Invitation:
    with _awaiting_the_wake_of(member, "the invitation"):
        host.invite_agent(place)
    standing = member.standing(place)
    return required(
        None if standing is None else standing.invitation,
        "the invitation stands in the member's standing",
    )


def _send_away(member: PortalSession, host: CallingHost, place: PlaceRef) -> None:
    with _awaiting_the_wake_of(member, "the send-away"):
        host.send_agent_away(place)


def _accept_seats(
    member: PortalSession, place: PlaceRef, acceptance: AcceptInvitationArguments
) -> None:
    """The accept of the standing invitation is taken, wakes the member, which docs/connector.md
    has the app do for a changed standing, and makes the place active."""
    with _awaiting_the_wake_of(member, "the accept"):
        refusal = member.accept_invitation(acceptance)
        expect(_LOOKS_LEFT_OUT not in member.left_out, "the app's accept tool declares looks")
        expect(refusal is None, f"the app takes the accept of the standing invitation: {refusal}")
    expect(
        _state(member, place) is StandingState.ACTIVE,
        "an accepted invitation makes the place active",
    )


def _unseated_turn_state(
    member: PortalSession, statement: SetTurnStateArguments
) -> SetTurnStateRefusal | None:
    """The answer to a statement without a seat, which an app that serves no ``set_turn_state``, or
    offers it only at a seat, fails to give."""
    try:
        return member.set_turn_state(statement)
    except CallFailure as failure:
        raise AssertionError(
            f"the app serves set_turn_state and answers not_held without a seat: {failure}"
        ) from failure


def _held(member: PortalSession, place: PlaceRef) -> tuple[StandingState, Invitation | None] | None:
    standing = member.standing(place)
    return None if standing is None else (standing.state, standing.invitation)


def _state(member: PortalSession, place: PlaceRef) -> StandingState | None:
    held = _held(member, place)
    return None if held is None else held[0]


def _accept_of(
    place: PlaceRef,
    invitation: Invitation,
    *,
    suffix: str = "",
    looks: tuple[VideoLook, ...] | None = None,
) -> AcceptInvitationArguments:
    return AcceptInvitationArguments(
        place=place, invitation=invitation.id + suffix, epoch=invitation.epoch, looks=looks
    )


def _decline_of(
    place: PlaceRef, invitation: Invitation, *, suffix: str = ""
) -> DeclineInvitationArguments:
    return DeclineInvitationArguments(
        place=place,
        invitation=invitation.id + suffix,
        epoch=invitation.epoch,
        reason=DeclineInvitationReason.BUSY,
    )
