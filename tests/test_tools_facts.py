"""What a tool declares of itself: its facts, which combinations are impossible, and which of its
calls carry only closed values."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from agents.tools import (
    FillKind,
    ToolFacts,
    ToolKind,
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
    ("schema", "closed"),
    [
        pytest.param(an_enum_of(256), True, id="an enum at the bound"),
        pytest.param(an_enum_of(257), False, id="an enum over the bound"),
        pytest.param({"const": "only"}, True, id="a single const"),
        pytest.param(A_FLAG, True, id="a boolean"),
        pytest.param(bounded(1, 256), True, id="an integer bounded on both sides at the bound"),
        pytest.param(bounded(0, 256), False, id="an integer over the bound"),
        pytest.param(
            {"type": "integer", "exclusiveMinimum": 0, "exclusiveMaximum": 257},
            True,
            id="an integer bounded by exclusive limits",
        ),
        pytest.param({"type": "integer", "minimum": 0}, False, id="an integer bounded below only"),
        pytest.param({"type": "integer", "maximum": 8}, False, id="an integer bounded above only"),
        pytest.param({"type": "number", "minimum": 0, "maximum": 1}, False, id="a number"),
        pytest.param(STRING_ARGUMENT, False, id="a free string"),
        pytest.param(True, False, id="a schema that allows anything"),
        pytest.param(
            nullable(an_enum_of(255)), True, id="a nullable enum at the bound counting null"
        ),
        pytest.param(
            nullable(an_enum_of(256)), False, id="a nullable enum over the bound counting null"
        ),
        pytest.param(nullable(STRING_ARGUMENT), False, id="a nullable free string"),
        pytest.param(
            {"anyOf": [an_enum_of(2), A_FLAG]},
            False,
            id="a union of two closed schemas without null",
        ),
        pytest.param(
            {"anyOf": [an_enum_of(2), A_FLAG, {"type": "null"}]},
            False,
            id="a union of two closed schemas and null",
        ),
        pytest.param(
            {**an_enum_of(2), "anyOf": [STRING_ARGUMENT, A_FLAG]},
            True,
            id="an enum beside a union that is no nullable pair",
        ),
        pytest.param(
            {**an_enum_of(2), **nullable({"type": "integer"})},
            True,
            id="an enum beside a nullable pair with an open member",
        ),
    ],
)
def test_a_tool_is_closed_only_when_the_schema_of_its_argument_is_closed(
    schema: Any, closed: bool
) -> None:
    assert is_closed(declared(an_object_schema(argument=schema), facts_of())) is closed


@pytest.mark.parametrize(
    ("parameters", "facts", "closed"),
    [
        pytest.param(
            an_object_schema(table=STRING_ARGUMENT, command_id=STRING_ARGUMENT, version=A_FLAG),
            FILLED_AT_A_TABLE,
            True,
            id="a place argument and filled arguments count as closed",
        ),
        pytest.param(
            an_object_schema(flag=A_FLAG),
            facts_of(keeps=True),
            False,
            id="a keeping tool",
        ),
        pytest.param(
            an_object_schema(flag=A_FLAG),
            facts_of(publishes=True),
            False,
            id="a publishing tool",
        ),
        pytest.param(an_object_schema(flag=A_FLAG), None, False, id="a tool without facts"),
        pytest.param(
            an_object_schema(flag=A_FLAG, note=STRING_ARGUMENT),
            facts_of(),
            False,
            id="a tool with one open argument",
        ),
        pytest.param(
            alternatives(
                "oneOf", {"properties": {"flag": A_FLAG}}, {"properties": {"flag": STRING_ARGUMENT}}
            ),
            facts_of(),
            False,
            id="an argument one alternative leaves open",
        ),
        pytest.param(
            alternatives("allOf", {"properties": {"flag": A_FLAG}}),
            facts_of(),
            True,
            id="closed arguments in a root alternative",
        ),
        pytest.param(
            {"type": "object", "properties": {"flag": A_FLAG}},
            facts_of(),
            False,
            id="a root that does not forbid further arguments",
        ),
        pytest.param(
            {"type": "object", "additionalProperties": STRING_ARGUMENT},
            facts_of(),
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
            False,
            id="a root with pattern properties",
        ),
        pytest.param(
            {"$ref": "#/$defs/Arguments", "additionalProperties": False},
            facts_of(),
            False,
            id="a root that is a reference",
        ),
    ],
)
def test_a_tool_is_closed_by_what_its_facts_and_schema_say(
    parameters: dict[str, Any], facts: ToolFacts | None, closed: bool
) -> None:
    assert is_closed(declared(parameters, facts)) is closed
