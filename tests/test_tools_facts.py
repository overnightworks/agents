"""What a tool declares of itself: its facts, which combinations are impossible, and which of its
arguments are closed."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from agents.tools import (
    CLOSED_VALUES_MAX,
    FillKind,
    ToolFacts,
    ToolKind,
    closed_arguments,
    is_closed,
)
from tests.support.tool_facts import STRING_ARGUMENT, an_object_schema, declared, facts_of

AT_A_TABLE = {"place_argument": "table", "place_kind": "table"}


def bounded(low: int, high: int) -> dict[str, Any]:
    return {"type": "integer", "minimum": low, "maximum": high}


def an_enum_of(count: int) -> dict[str, Any]:
    return {"enum": [f"value-{number}" for number in range(count)]}


@pytest.mark.parametrize(
    ("facts", "parameters"),
    [
        pytest.param(
            facts_of(ToolKind.AT_PLACE, place_argument="table"),
            an_object_schema(seat=STRING_ARGUMENT),
            id="a place argument the schema lacks",
        ),
        pytest.param(
            facts_of(filled={FillKind.RETRY_KEY: "command_id"}),
            an_object_schema(seat=STRING_ARGUMENT),
            id="a filled argument the schema lacks",
        ),
    ],
)
def test_a_declaration_naming_an_argument_its_schema_lacks_is_refused(
    facts: ToolFacts, parameters: dict[str, Any]
) -> None:
    with pytest.raises(ValidationError):
        declared(parameters, facts)


@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"kind": ToolKind.AT_PLACE}, id="an at-place tool without a place argument"),
        pytest.param(
            {"kind": ToolKind.ENTERS_PLACE}, id="an enters-place tool without a place argument"
        ),
        pytest.param(
            {"kind": ToolKind.ENTERS_PLACE, **AT_A_TABLE, "keeps": True},
            id="an enters-place tool that keeps",
        ),
        pytest.param(
            {"kind": ToolKind.ENTERS_PLACE, **AT_A_TABLE, "publishes": True},
            id="an enters-place tool that publishes",
        ),
    ],
)
def test_facts_that_cannot_hold_together_are_refused(fields: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ToolFacts(**fields)


def test_a_declaration_without_facts_is_as_it_was() -> None:
    assert declared(an_object_schema(seat=STRING_ARGUMENT)).facts is None


@pytest.mark.parametrize(
    ("schema", "is_closed_argument"),
    [
        pytest.param(an_enum_of(CLOSED_VALUES_MAX), True, id="an enum within the bound"),
        pytest.param({"type": "boolean"}, True, id="a boolean"),
        pytest.param(bounded(18, 264), True, id="an integer bounded on both sides"),
        pytest.param(
            {"type": "integer", "exclusiveMinimum": 0, "exclusiveMaximum": 10},
            True,
            id="an integer bounded by exclusive limits",
        ),
        pytest.param({"type": "integer"}, False, id="an unbounded integer"),
        pytest.param({"type": "integer", "minimum": 0}, False, id="an integer bounded below only"),
        pytest.param(bounded(0, CLOSED_VALUES_MAX), False, id="an integer over the bound"),
        pytest.param(an_enum_of(CLOSED_VALUES_MAX + 1), False, id="an enum over the bound"),
        pytest.param(STRING_ARGUMENT, False, id="a free string"),
        pytest.param({"type": "number", "minimum": 0, "maximum": 1}, False, id="a number"),
    ],
)
def test_an_argument_is_closed_by_what_its_schema_allows(
    schema: dict[str, Any], is_closed_argument: bool
) -> None:
    parameters = an_object_schema(argument=schema)

    assert (closed_arguments(parameters) == {"argument"}) is is_closed_argument


def test_filled_and_place_arguments_count_as_closed() -> None:
    facts = facts_of(
        ToolKind.AT_PLACE,
        place_argument="table",
        filled={FillKind.RETRY_KEY: "command_id", FillKind.VIEW_REVISION: "version"},
    )
    parameters = an_object_schema(
        table=STRING_ARGUMENT, command_id=STRING_ARGUMENT, version=STRING_ARGUMENT
    )

    assert is_closed(declared(parameters, facts))


@pytest.mark.parametrize(
    ("facts", "closed"),
    [
        pytest.param(None, True, id="a tool without facts"),
        pytest.param(facts_of(), True, id="a tool that neither keeps nor publishes"),
        pytest.param(facts_of(keeps=True), False, id="a tool that keeps"),
        pytest.param(facts_of(publishes=True), False, id="a tool that publishes"),
    ],
)
def test_a_tool_is_closed_only_when_it_neither_keeps_nor_publishes(
    facts: ToolFacts | None, closed: bool
) -> None:
    assert is_closed(declared(an_object_schema(flag={"type": "boolean"}), facts)) is closed


def test_a_tool_with_one_open_argument_is_not_closed() -> None:
    parameters = an_object_schema(flag={"type": "boolean"}, note=STRING_ARGUMENT)

    assert not is_closed(declared(parameters, facts_of()))
