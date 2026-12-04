"""The shared suite's place scenarios: they pass on an example host and fail on a host that breaks
the rule each one proves."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest

from agents.conformance import PlaceHost, PlaceScenarios
from tests.support.example_host import ExampleHost, Variant

WAKE_BOUND_SECONDS = 0.5


@pytest.fixture
def place_host() -> Iterator[ExampleHost]:
    with ExampleHost().serving() as host:
        yield host


class TestExampleHost(PlaceScenarios):
    """The suite as a host runs it: one subclass and its fixture."""


def test_the_scenarios_pass_on_a_host_that_signals_other_resources_first() -> None:
    scenarios = PlaceScenarios()
    with ExampleHost(Variant.SIGNALS_THE_STANDING_FIRST).serving() as host:
        scenarios.test_a_join_and_a_leave_wake_the_member_and_move_present_hearing_34_35_36(host)


type Scenario = Callable[[PlaceScenarios, PlaceHost], None]
JOIN: Scenario = (
    PlaceScenarios.test_a_join_and_a_leave_wake_the_member_and_move_present_hearing_34_35_36
)
STAYS: Scenario = PlaceScenarios.test_two_stays_have_two_generations_hearing_37


@pytest.mark.parametrize(
    ("scenario", "broken"),
    [
        pytest.param(
            JOIN, Variant.JOIN_LEAVES_PRESENT_UNCHANGED, id=Variant.JOIN_LEAVES_PRESENT_UNCHANGED
        ),
        pytest.param(JOIN, Variant.JOIN_DOES_NOT_WAKE, id=Variant.JOIN_DOES_NOT_WAKE),
        pytest.param(JOIN, Variant.LEAVE_DOES_NOT_WAKE, id=Variant.LEAVE_DOES_NOT_WAKE),
        pytest.param(JOIN, Variant.LEAVE_KEEPS_PRESENT, id=Variant.LEAVE_KEEPS_PRESENT),
        pytest.param(
            JOIN, Variant.EARLIER_ENTRY_LISTS_THE_JOINER, id=Variant.EARLIER_ENTRY_LISTS_THE_JOINER
        ),
        pytest.param(
            STAYS,
            Variant.SECOND_STAY_REPEATS_THE_GENERATION,
            id=Variant.SECOND_STAY_REPEATS_THE_GENERATION,
        ),
    ],
)
def test_each_place_scenario_fails_against_a_host_that_breaks_its_rule(
    scenario: Scenario, broken: Variant
) -> None:
    scenarios = PlaceScenarios()
    scenarios.wake_within_seconds = WAKE_BOUND_SECONDS
    with ExampleHost(broken).serving() as host, pytest.raises(AssertionError):
        scenario(scenarios, host)
