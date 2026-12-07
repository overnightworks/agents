"""The shared suite's keeping scenarios: they pass on an example host and fail on a host that breaks
the rule each one proves."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest

from agents.conformance import KeepHost, KeepScenarios
from tests.support.keeping_host import KeepingHost, KeepVariant

pytestmark = pytest.mark.integration


@pytest.fixture
def keep_host() -> Iterator[KeepingHost]:
    with KeepingHost().serving() as host:
        yield host


class TestExampleHost(KeepScenarios):
    """The suite as a host runs it: one subclass and its fixture."""


type Scenario = Callable[[KeepScenarios, KeepHost], None]
REFUSAL: Scenario = (
    KeepScenarios.test_a_keeping_call_without_its_sets_is_refused_and_keeps_nothing_keep_25
)
LISTENER: Scenario = KeepScenarios.test_a_listeners_erase_deletes_the_item_keep_21_26_28
CONCERNED: Scenario = (
    KeepScenarios.test_an_erase_of_a_person_in_concerned_alone_deletes_the_item_keep_21_26_28
)
AGENT: Scenario = KeepScenarios.test_an_erase_of_the_agents_account_deletes_the_item_keep_21_27_28


@pytest.mark.parametrize(
    ("scenario", "broken", "failure"),
    [
        pytest.param(
            LISTENER,
            KeepVariant.FORGETS_THE_LISTENERS,
            "the dry run of the opener rises after the keep",
            id=KeepVariant.FORGETS_THE_LISTENERS,
        ),
        pytest.param(
            CONCERNED,
            KeepVariant.FORGETS_THE_CONCERNED,
            "the dry run of the bystander rises after the keep",
            id=KeepVariant.FORGETS_THE_CONCERNED,
        ),
        pytest.param(
            REFUSAL,
            KeepVariant.DECLARES_NO_KEEPS,
            "a keeping call that lacks concerned is refused people_missing",
            id=KeepVariant.DECLARES_NO_KEEPS,
        ),
        pytest.param(
            LISTENER,
            KeepVariant.ERASE_REDACTS_THE_PERSON,
            "the dry run of the bystander reads what it read before the keep",
            id=KeepVariant.ERASE_REDACTS_THE_PERSON,
        ),
        pytest.param(
            CONCERNED,
            KeepVariant.ERASE_REDACTS_THE_PERSON,
            "the dry run of the opener reads what it read before the keep",
            id="erase_redacts_the_person_in_concerned_keep_26",
        ),
        pytest.param(
            AGENT,
            KeepVariant.ERASE_OF_THE_AGENT_SPARES_THE_ITEMS,
            "the dry run of the opener reads what it read before the keep",
            id=KeepVariant.ERASE_OF_THE_AGENT_SPARES_THE_ITEMS,
        ),
        pytest.param(
            LISTENER,
            KeepVariant.ERASE_COUNTS_WHAT_IT_DELETED_AGAIN,
            "a second erase of the opener reads zero in both lists",
            id=KeepVariant.ERASE_COUNTS_WHAT_IT_DELETED_AGAIN,
        ),
    ],
)
def test_each_keep_scenario_fails_against_a_host_that_breaks_its_rule(
    scenario: Scenario, broken: KeepVariant, failure: str
) -> None:
    """KEEP-21, KEEP-25, KEEP-26, KEEP-27, KEEP-28: the scenario that proves a rule fails on a host
    that breaks it."""
    with KeepingHost(broken).serving() as host, pytest.raises(AssertionError, match=failure):
        scenario(KeepScenarios(), host)
