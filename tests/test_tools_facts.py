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
A_TABLE_AND_A_SEAT = an_object_schema(table=STRING_ARGUMENT, seat=STRING_ARGUMENT)
A_FLAG = {"type": "boolean"}
FILLED_AT_A_TABLE = facts_of(
    ToolKind.AT_PLACE,
    place_argument="table",
    filled={FillKind.RETRY_KEY: "command_id", FillKind.VIEW_REVISION: "version"},
)


def bounded(low: int, high: int) -> dict[str, Any]:
    return {"type": "integer", "minimum": low, "maximum": high}


def an_enum_of(count: int) -> dict[str, Any]:
    return {"enum": [f"value-{number}" for number in range(count)]}


def argument_of(schema: Any) -> dict[str, Any]:
    return an_object_schema(argument=schema)


def nullable(schema: dict[str, Any]) -> dict[str, Any]:
    return {"anyOf": [schema, {"type": "null"}]}


def alternatives(keyword: str, *branches: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, keyword: list(branches)}


@pytest.mark.parametrize(
    ("fields", "parameters"),
    [
        pytest.param(
            {"kind": ToolKind.AT_PLACE}, A_TABLE_AND_A_SEAT, id="an at-place tool without a place"
        ),
        pytest.param(
            {"kind": ToolKind.ENTERS_PLACE},
            A_TABLE_AND_A_SEAT,
            id="an enters-place tool without a place",
        ),
        pytest.param(
            {"kind": ToolKind.ENTERS_PLACE, **AT_A_TABLE, "keeps": True},
            A_TABLE_AND_A_SEAT,
            id="an enters-place tool that keeps",
        ),
        pytest.param(
            {"kind": ToolKind.ENTERS_PLACE, **AT_A_TABLE, "publishes": True},
            A_TABLE_AND_A_SEAT,
            id="an enters-place tool that publishes",
        ),
        pytest.param(
            {"kind": ToolKind.AT_PLACE, "place_argument": "room"},
            A_TABLE_AND_A_SEAT,
            id="a place argument the schema lacks",
        ),
        pytest.param(
            {"kind": ToolKind.FROM_ARGUMENTS, "filled": {FillKind.RETRY_KEY: "command_id"}},
            A_TABLE_AND_A_SEAT,
            id="a filled argument the schema lacks",
        ),
    ],
)
def test_facts_that_are_impossible_for_the_tool_are_refused(
    fields: dict[str, Any], parameters: dict[str, Any]
) -> None:
    with pytest.raises(ValidationError):
        declared(parameters, ToolFacts(**fields))


@pytest.mark.parametrize(
    "field",
    ["keeps", "publishes"],
)
@pytest.mark.parametrize("wire_value", ["no", 1], ids=["a word", "a number"])
def test_a_flag_on_the_wire_that_is_no_boolean_is_refused(field: str, wire_value: object) -> None:
    with pytest.raises(ValidationError):
        ToolFacts.model_validate({"kind": ToolKind.FROM_ARGUMENTS.value, field: wire_value})


@pytest.mark.parametrize("keyword", ["anyOf", "oneOf", "allOf"])
def test_facts_may_name_an_argument_declared_in_an_alternative(keyword: str) -> None:
    parameters = alternatives(keyword, {"properties": {"room": STRING_ARGUMENT}})

    assert declared(parameters, facts_of(ToolKind.AT_PLACE, place_argument="room")).facts


@pytest.mark.parametrize(
    ("parameters", "facts", "closed_names", "tool_closed"),
    [
        pytest.param(
            argument_of(an_enum_of(CLOSED_VALUES_MAX)),
            facts_of(),
            {"argument"},
            True,
            id="an enum within the bound",
        ),
        pytest.param(argument_of(A_FLAG), facts_of(), {"argument"}, True, id="a boolean"),
        pytest.param(
            argument_of(bounded(18, 264)),
            facts_of(),
            {"argument"},
            True,
            id="an integer bounded on both sides",
        ),
        pytest.param(
            argument_of(
                {
                    "type": "integer",
                    "exclusiveMinimum": 0,
                    "exclusiveMaximum": CLOSED_VALUES_MAX + 1,
                }
            ),
            facts_of(),
            {"argument"},
            True,
            id="an integer bounded by exclusive limits",
        ),
        pytest.param(
            argument_of({"type": "integer"}), facts_of(), set(), False, id="an unbounded integer"
        ),
        pytest.param(
            argument_of({"type": "integer", "minimum": 0}),
            facts_of(),
            set(),
            False,
            id="an integer bounded below only",
        ),
        pytest.param(
            argument_of(bounded(0, CLOSED_VALUES_MAX)),
            facts_of(),
            set(),
            False,
            id="an integer over the bound",
        ),
        pytest.param(
            argument_of(an_enum_of(CLOSED_VALUES_MAX + 1)),
            facts_of(),
            set(),
            False,
            id="an enum over the bound",
        ),
        pytest.param(
            argument_of(nullable(an_enum_of(CLOSED_VALUES_MAX - 1))),
            facts_of(),
            {"argument"},
            True,
            id="a nullable enum within the bound counting null",
        ),
        pytest.param(
            argument_of(nullable(an_enum_of(CLOSED_VALUES_MAX))),
            facts_of(),
            set(),
            False,
            id="a nullable enum over the bound counting null",
        ),
        pytest.param(
            argument_of(nullable(A_FLAG)), facts_of(), {"argument"}, True, id="a nullable boolean"
        ),
        pytest.param(
            argument_of(nullable(bounded(1, 8))),
            facts_of(),
            {"argument"},
            True,
            id="a nullable bounded integer",
        ),
        pytest.param(
            argument_of(nullable(STRING_ARGUMENT)),
            facts_of(),
            set(),
            False,
            id="a nullable free string",
        ),
        pytest.param(
            argument_of({"anyOf": [an_enum_of(2), A_FLAG]}),
            facts_of(),
            set(),
            False,
            id="a union of two closed schemas without null",
        ),
        pytest.param(
            argument_of({**an_enum_of(2), "anyOf": [STRING_ARGUMENT, A_FLAG]}),
            facts_of(),
            {"argument"},
            True,
            id="an enum beside a union that is no nullable pair stays closed",
        ),
        pytest.param(
            argument_of({**bounded(1, 8), "anyOf": [STRING_ARGUMENT, A_FLAG]}),
            facts_of(),
            {"argument"},
            True,
            id="a bounded integer beside a union that is no nullable pair stays closed",
        ),
        pytest.param(
            argument_of({**an_enum_of(2), **nullable({"type": "integer"})}),
            facts_of(),
            {"argument"},
            True,
            id="an enum beside a nullable pair with an open member stays closed",
        ),
        pytest.param(
            argument_of({"anyOf": [an_enum_of(2), A_FLAG, {"type": "null"}]}),
            facts_of(),
            set(),
            False,
            id="a union of two closed schemas and null",
        ),
        pytest.param(
            argument_of({"const": "only"}), facts_of(), {"argument"}, True, id="a single const"
        ),
        pytest.param(
            argument_of(nullable({"const": "only"})),
            facts_of(),
            {"argument"},
            True,
            id="a nullable single const",
        ),
        pytest.param(argument_of(STRING_ARGUMENT), facts_of(), set(), False, id="a free string"),
        pytest.param(
            argument_of({"type": "number", "minimum": 0, "maximum": 1}),
            facts_of(),
            set(),
            False,
            id="a number",
        ),
        pytest.param(
            argument_of(True), facts_of(), set(), False, id="a schema that allows anything"
        ),
        pytest.param(
            an_object_schema(table=STRING_ARGUMENT, command_id=STRING_ARGUMENT, version=A_FLAG),
            FILLED_AT_A_TABLE,
            {"version"},
            True,
            id="a place argument and filled arguments count as closed",
        ),
        pytest.param(
            an_object_schema(flag=A_FLAG),
            facts_of(keeps=True),
            {"flag"},
            False,
            id="a keeping tool",
        ),
        pytest.param(
            an_object_schema(flag=A_FLAG),
            facts_of(publishes=True),
            {"flag"},
            False,
            id="a publishing tool",
        ),
        pytest.param(
            an_object_schema(flag=A_FLAG), None, {"flag"}, False, id="a tool without facts"
        ),
        pytest.param(
            an_object_schema(flag=A_FLAG, note=STRING_ARGUMENT),
            facts_of(),
            {"flag"},
            False,
            id="a tool with one open argument",
        ),
        pytest.param(
            alternatives(
                "anyOf",
                {"properties": {"note": STRING_ARGUMENT}},
                {"properties": {"flag": A_FLAG}},
            ),
            facts_of(),
            {"flag"},
            False,
            id="an open argument in a root alternative",
        ),
        pytest.param(
            alternatives(
                "oneOf", {"properties": {"flag": A_FLAG}}, {"properties": {"flag": STRING_ARGUMENT}}
            ),
            facts_of(),
            set(),
            False,
            id="an argument one alternative leaves open",
        ),
        pytest.param(
            alternatives("allOf", {"properties": {"flag": A_FLAG}}),
            facts_of(),
            {"flag"},
            True,
            id="closed arguments in a root alternative",
        ),
        pytest.param(
            {"type": "object", "properties": {"flag": A_FLAG}},
            facts_of(),
            {"flag"},
            False,
            id="a root that does not forbid further arguments",
        ),
        pytest.param(
            {"type": "object"},
            facts_of(),
            set(),
            False,
            id="a bare object that allows any argument",
        ),
        pytest.param(
            {"type": "object", "additionalProperties": True},
            facts_of(),
            set(),
            False,
            id="a root that allows any further argument",
        ),
        pytest.param(
            {"type": "object", "additionalProperties": STRING_ARGUMENT},
            facts_of(),
            set(),
            False,
            id="a root that allows further free strings",
        ),
        pytest.param(
            {
                "type": "object",
                "additionalProperties": False,
                "patternProperties": {"^x": STRING_ARGUMENT},
            },
            facts_of(),
            set(),
            False,
            id="a root with pattern properties",
        ),
        pytest.param(
            {"$ref": "#/$defs/Arguments", "additionalProperties": False},
            facts_of(),
            set(),
            False,
            id="a root that is a reference",
        ),
    ],
)
def test_a_tool_is_closed_by_what_its_facts_and_schema_say(
    parameters: dict[str, Any],
    facts: ToolFacts | None,
    closed_names: set[str],
    tool_closed: bool,
) -> None:
    assert closed_arguments(parameters) == closed_names
    assert is_closed(declared(parameters, facts)) is tool_closed
