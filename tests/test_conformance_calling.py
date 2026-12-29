"""The shared suite's calling scenarios: they pass on the example host and fail on a host that
breaks the assertion each case names."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from agents.conformance import CallingHost, CallingScenarios, TurnStateScenarios
from tests.support.example_host import ExampleHost, Variant

pytestmark = pytest.mark.integration

# A host that wakes does so at once; only a host that never wakes uses up the whole bound.
WAKE_BOUND_SECONDS = 3


class TestExampleHostCalls(CallingScenarios):
    """The suite as a host runs it: one subclass and its fixture."""


class TestExampleHostStatesTurns(TurnStateScenarios):
    """The turn-state half, which a host opts into apart."""


type Scenario = Callable[[CallingHost], None]


def accept(host: CallingHost) -> None:
    _calling().test_an_accept_seats_the_agent_once_calling_6_7_41(host)


def decline(host: CallingHost) -> None:
    _calling().test_a_decline_ends_the_call_and_leaves_the_agent_callable_calling_30_31(host)


def send_away(host: CallingHost) -> None:
    _calling().test_a_send_away_ends_the_stay_and_the_agent_is_called_again_calling_10_12(host)


def turn_state(host: CallingHost) -> None:
    scenarios = TurnStateScenarios()
    scenarios.wake_within_seconds = WAKE_BOUND_SECONDS
    scenarios.test_a_turn_state_is_taken_only_at_a_held_seat_calling_33_34_48(host)


def _calling() -> CallingScenarios:
    scenarios = CallingScenarios()
    scenarios.wake_within_seconds = WAKE_BOUND_SECONDS
    return scenarios


def broken(scenario: Scenario, variant: Variant, failure: str, case: str | None = None):
    return pytest.param(scenario, variant, failure, id=case or variant.value)


@pytest.mark.parametrize(
    ("scenario", "variant", "failure"),
    [
        broken(
            accept,
            Variant.STANDING_LISTS_THE_PLACE_TWICE,
            r"lists the place once, listed \[Standing\(",
        ),
        broken(accept, Variant.INVITATION_DOES_NOT_WAKE, "standing after the invitation"),
        broken(accept, Variant.INVITATION_WAKES_BUT_DOES_NOT_STAND, "the invitation stands"),
        broken(accept, Variant.ACCEPT_TAKES_A_WRONG_ID, "accept with a wrong id is refused"),
        broken(
            accept,
            Variant.REFUSED_ACCEPT_ENDS_THE_INVITATION,
            "a refused accept leaves the standing",
        ),
        broken(accept, Variant.ACCEPT_WITH_A_LOOK_REFUSED, "the app takes the accept"),
        broken(accept, Variant.ACCEPT_TOOL_WITHOUT_LOOKS, "accept tool declares looks"),
        broken(accept, Variant.ACCEPTED_PLACE_NOT_ACTIVE, "makes the place active"),
        broken(accept, Variant.ACCEPT_DOES_NOT_WAKE, "standing after the accept"),
        broken(accept, Variant.USED_INVITATION_ACCEPTED_AGAIN, "is not accepted again"),
        broken(accept, Variant.USED_INVITATION_DECLINED, "a used invitation is not declined"),
        broken(accept, Variant.REFUSED_SECOND_ANSWER_UNSEATS, "leaves the agent seated"),
        broken(decline, Variant.SERVES_NO_DECLINE, "the app serves decline_invitation"),
        broken(decline, Variant.DECLINE_TAKES_A_WRONG_ID, "decline with a wrong id is refused"),
        broken(
            decline,
            Variant.REFUSED_DECLINE_ENDS_THE_INVITATION,
            "a refused decline leaves the standing",
        ),
        broken(decline, Variant.TRUE_DECLINE_REFUSED, "the app takes the decline"),
        broken(decline, Variant.DECLINE_LEAVES_THE_INVITATION, "leaves the place absent"),
        broken(decline, Variant.DECLINE_DOES_NOT_WAKE, "standing after the decline"),
        broken(decline, Variant.DECLINE_RAISES_THE_EPOCH, "a decline keeps the epoch"),
        broken(decline, Variant.CALL_AFTER_DECLINE_REFUSED, "the call is refused"),
        broken(send_away, Variant.SEND_AWAY_DOES_NOT_WAKE, "standing after the send-away"),
        broken(send_away, Variant.SEND_AWAY_KEEPS_THE_PLACE, "send-away leaves the place absent"),
        broken(send_away, Variant.SEND_AWAY_KEEPS_THE_EPOCH, "a send-away raises the epoch"),
        broken(send_away, Variant.CALL_AFTER_SEND_AWAY_REFUSED, "the call is refused"),
        broken(send_away, Variant.ACCEPT_TAKES_ANY_INVITATION, "before the send-away is refused"),
        broken(
            send_away,
            Variant.REFUSED_ACCEPT_ENDS_THE_INVITATION,
            "old accept leaves the new invitation standing",
            "old_accept_ends_the_new_invitation_calling_10",
        ),
        broken(turn_state, Variant.SERVES_NO_TURN_STATE, "answers not_held without a seat"),
        broken(turn_state, Variant.TURN_STATE_TAKEN_WHILE_INVITED, "while only invited"),
        broken(turn_state, Variant.TURN_STATE_REFUSED_WHILE_SEATED, "is taken at a seat"),
        broken(turn_state, Variant.TURN_STATE_TAKEN_AFTER_SEND_AWAY, "after the send-away is"),
    ],
)
def test_each_calling_scenario_fails_against_a_host_that_breaks_its_assertion(
    scenario: Scenario, variant: Variant, failure: str
) -> None:
    with ExampleHost(variant).serving() as host, pytest.raises(AssertionError, match=failure):
        scenario(host)
