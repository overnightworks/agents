"""The shared suite's place scenarios: they pass on an example host and fail on a host that breaks
the rule each one proves."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from agents.conformance import PlaceHost, PlaceScenarios
from tests.support.example_host import ExampleHost, Variant

pytestmark = pytest.mark.integration

# A host that wakes does so at once; only a host that never wakes uses up the whole bound.
WAKE_BOUND_SECONDS = 3


class TestExampleHost(PlaceScenarios):
    """The suite as a host runs it: one subclass and its fixture."""


def test_the_scenarios_pass_on_a_host_that_signals_other_resources_first() -> None:
    scenarios = PlaceScenarios()
    with ExampleHost(Variant.SIGNALS_THE_STANDING_FIRST).serving() as host:
        scenarios.test_a_join_and_a_leave_wake_the_member_and_move_present_hearing_34_35_36_156(
            host
        )


type Scenario = Callable[[PlaceScenarios, PlaceHost], None]
SUITE = PlaceScenarios
JOIN: Scenario = SUITE.test_a_join_and_a_leave_wake_the_member_and_move_present_hearing_34_35_36_156
NOT_WOKEN = "was not woken for the window"
STAYS: Scenario = SUITE.test_two_stays_have_two_generations_hearing_37
RECORD: Scenario = (
    SUITE.test_a_relayed_entry_carries_by_audience_present_and_origin_hearing_34_147_155_156
)
TWO_CALLS: Scenario = SUITE.test_two_relayed_calls_each_carry_their_own_reference_hearing_193
NO_REFERENCE: Scenario = (
    SUITE.test_a_call_without_a_reference_writes_an_entry_with_its_origin_alone_hearing_193
)
CUT: Scenario = (
    SUITE.test_a_cut_seat_stays_present_and_in_the_view_not_in_a_line_hearing_34_35_146_150_156
)
GUARD: Scenario = (
    SUITE.test_a_join_refuses_a_stale_call_then_names_its_parties_hearing_36_149_153_154
)
NO_ACCOUNT: Scenario = (
    SUITE.test_a_caller_that_is_no_agent_account_reads_no_party_field_hearing_148_151
)
ACCOUNT: Scenario = SUITE.test_an_agent_account_reads_every_party_field_hearing_148_151
CUT_PARTY = "the party whose delivery is cut"


@pytest.mark.parametrize(
    ("scenario", "broken", "failure"),
    [
        pytest.param(
            JOIN,
            Variant.JOIN_LEAVES_PRESENT_UNCHANGED,
            "present holds the joiner after the join",
            id=Variant.JOIN_LEAVES_PRESENT_UNCHANGED,
        ),
        pytest.param(JOIN, Variant.JOIN_DOES_NOT_WAKE, NOT_WOKEN, id=Variant.JOIN_DOES_NOT_WAKE),
        pytest.param(JOIN, Variant.LEAVE_DOES_NOT_WAKE, NOT_WOKEN, id=Variant.LEAVE_DOES_NOT_WAKE),
        pytest.param(
            JOIN,
            Variant.LEAVE_KEEPS_PRESENT,
            "present drops the person after the leave",
            id=Variant.LEAVE_KEEPS_PRESENT,
        ),
        pytest.param(
            JOIN,
            Variant.EARLIER_ENTRY_LISTS_THE_JOINER,
            "an earlier entry leaves the joiner out",
            id=Variant.EARLIER_ENTRY_LISTS_THE_JOINER,
        ),
        pytest.param(
            JOIN,
            Variant.JOIN_DROPS_THE_MEMBER_FROM_PRESENT,
            "present keeps the member after the join",
            id=Variant.JOIN_DROPS_THE_MEMBER_FROM_PRESENT,
        ),
        pytest.param(
            JOIN,
            Variant.LEAVE_DROPS_THE_MEMBER_FROM_PRESENT,
            "present keeps the member after the leave",
            id=Variant.LEAVE_DROPS_THE_MEMBER_FROM_PRESENT,
        ),
        pytest.param(
            JOIN,
            Variant.WINDOW_WITHOUT_PRESENT,
            "the window carries present",
            id=Variant.WINDOW_WITHOUT_PRESENT,
        ),
        pytest.param(
            JOIN,
            Variant.ENTRY_WITHOUT_AUDIENCE_AND_PRESENT,
            "an entry carries its audience and its present",
            id=Variant.ENTRY_WITHOUT_AUDIENCE_AND_PRESENT,
        ),
        pytest.param(
            STAYS,
            Variant.SECOND_STAY_REPEATS_THE_GENERATION,
            "two stays have two window generations",
            id=Variant.SECOND_STAY_REPEATS_THE_GENERATION,
        ),
        pytest.param(
            RECORD,
            Variant.ENTRY_WITHOUT_BY,
            "carries by",
            id=Variant.ENTRY_WITHOUT_BY,
        ),
        pytest.param(
            RECORD,
            Variant.RELAYED_ENTRY_WITHOUT_ORIGIN,
            "names the member as its origin",
            id=Variant.RELAYED_ENTRY_WITHOUT_ORIGIN,
        ),
        pytest.param(
            RECORD,
            Variant.LATER_ENTRY_LISTS_THE_LEAVER,
            "an entry written after a leave leaves the leaver out",
            id=Variant.LATER_ENTRY_LISTS_THE_LEAVER,
        ),
        pytest.param(
            TWO_CALLS,
            Variant.RELAYED_ENTRY_WITHOUT_ITS_REFERENCE,
            "carries the reference of its own call",
            id=Variant.RELAYED_ENTRY_WITHOUT_ITS_REFERENCE,
        ),
        pytest.param(
            TWO_CALLS,
            Variant.RELAYED_ENTRY_REPEATS_THE_FIRST_REFERENCE,
            "carries the reference of its own call",
            id=Variant.RELAYED_ENTRY_REPEATS_THE_FIRST_REFERENCE,
        ),
        pytest.param(
            NO_REFERENCE,
            Variant.REFERENCE_KEPT_FOR_A_CALL_THAT_LACKED_ONE,
            "a call without a reference carries none",
            id=Variant.REFERENCE_KEPT_FOR_A_CALL_THAT_LACKED_ONE,
        ),
        pytest.param(
            CUT,
            Variant.CUT_PARTY_IN_THE_ENTRYS_AUDIENCE,
            f"audience leaves out {CUT_PARTY}",
            id=Variant.CUT_PARTY_IN_THE_ENTRYS_AUDIENCE,
        ),
        pytest.param(
            CUT,
            Variant.CUT_PARTY_LEAVES_PRESENT,
            f"present keeps {CUT_PARTY}",
            id=Variant.CUT_PARTY_LEAVES_PRESENT,
        ),
        pytest.param(
            CUT,
            Variant.VIEW_DROPS_THE_CUT_SEAT,
            f"view's audience keeps {CUT_PARTY}",
            id=Variant.VIEW_DROPS_THE_CUT_SEAT,
        ),
        pytest.param(
            CUT,
            Variant.VIEW_LISTED_BUT_NOT_SERVED,
            "the view its standing lists",
            id=Variant.VIEW_LISTED_BUT_NOT_SERVED,
        ),
        pytest.param(
            GUARD,
            Variant.JOIN_LEAVES_PRESENT_UNCHANGED,
            "refused audience_changed",
            id="join_leaves_the_guard_passing_hearing_36",
        ),
        pytest.param(
            GUARD,
            Variant.ANSWER_TELLS_NO_PARTIES,
            "tells its parties",
            id=Variant.ANSWER_TELLS_NO_PARTIES,
        ),
        pytest.param(
            GUARD,
            Variant.SHOWING_ANSWER_PRESENT_NOT_THE_WINDOWS,
            "present is the window's present",
            id=Variant.SHOWING_ANSWER_PRESENT_NOT_THE_WINDOWS,
        ),
        pytest.param(
            GUARD,
            Variant.SHOWING_ANSWER_AUDIENCE_NOT_THE_VIEWS,
            "audience is the view's audience",
            id=Variant.SHOWING_ANSWER_AUDIENCE_NOT_THE_VIEWS,
        ),
        pytest.param(
            GUARD,
            Variant.ANSWER_SHOWING_NOBODY_TELLS_PARTIES,
            "shows nobody tells an empty present",
            id=Variant.ANSWER_SHOWING_NOBODY_TELLS_PARTIES,
        ),
        pytest.param(
            NO_ACCOUNT,
            Variant.OWN_AGENT_COUNTED_AS_AGENT_ACCOUNT,
            "reads the window without present",
            id=Variant.OWN_AGENT_COUNTED_AS_AGENT_ACCOUNT,
        ),
        pytest.param(
            ACCOUNT,
            Variant.AGENT_ACCOUNT_NOT_COUNTED,
            "front lets the relayed call through",
            id=Variant.AGENT_ACCOUNT_NOT_COUNTED,
        ),
    ],
)
def test_each_place_scenario_fails_against_a_host_that_breaks_its_rule(
    scenario: Scenario, broken: Variant, failure: str
) -> None:
    scenarios = PlaceScenarios()
    scenarios.wake_within_seconds = WAKE_BOUND_SECONDS
    with ExampleHost(broken).serving() as host, pytest.raises(AssertionError, match=failure):
        scenario(scenarios, host)


@pytest.mark.parametrize(
    "other_host",
    [
        pytest.param(Variant.ANSWER_SHOWS_NOBODY, id="the call's answer shows nobody"),
        pytest.param(Variant.SERVES_NO_VIEW, id="the place serves no view"),
    ],
)
def test_the_scenarios_pass_on_a_host_whose_call_or_place_has_the_other_branch(
    other_host: Variant,
) -> None:
    for scenario in (GUARD, CUT):
        with ExampleHost(other_host).serving() as host:
            scenario(PlaceScenarios(), host)
