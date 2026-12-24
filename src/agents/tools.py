"""The tool contract an app declares and every agent layer reads.

This module is the one owner of ``ToolDeclaration`` and its ``ToolEffect``. ``HandTool`` is a
declaration with the handler an app serves it with, for the person a turn acts for;
``ToolOutcome`` is what a handler answers. ``Principal``, ``JsonObject`` and ``ToolImage`` are
re-exported so an app's tools import only this module, which imports neither ``mcp_wire`` nor
anything of the MCP extra (``.importlinter`` proves it).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Final, Self, cast

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from agents.turn import JsonObject, Principal, ToolImage

__all__ = [
    "CLOSED_VALUES_MAX",
    "SCHEMA_ANNOTATIONS",
    "FillKind",
    "HandTool",
    "HandToolHandler",
    "JsonObject",
    "Principal",
    "ToolDeclaration",
    "ToolEffect",
    "ToolFacts",
    "ToolImage",
    "ToolKind",
    "ToolOutcome",
    "agent_tool",
    "closed_arguments",
    "inlined_schema",
    "is_closed",
    "not_an_agent_tool",
    "schema_words",
    "untitled_schema",
    "tool_parameters",
]

AGENT_TOOL_EXTENSION: Final = "x-agent-tool"
SCHEMA_ANNOTATIONS: Final = frozenset({"title", "description", "default", "examples", "deprecated"})
_SCHEMA_VALUED: Final = frozenset(
    {
        "items",
        "additionalProperties",
        "unevaluatedProperties",
        "unevaluatedItems",
        "propertyNames",
        "not",
        "contains",
        "if",
        "then",
        "else",
        "contentSchema",
    }
)
_SCHEMA_DROPPED: Final = frozenset({"title", "discriminator"})
_SCHEMA_MAPPED: Final = frozenset({"properties", "patternProperties", "dependentSchemas"})
_SCHEMA_LISTED: Final = frozenset({"anyOf", "allOf", "oneOf", "prefixItems"})
_SCHEMA_DEFINED: Final = _SCHEMA_MAPPED | {"$defs"}
_RECORD_DEFINITIONS: Final = "#/$defs/"
CLOSED_VALUES_MAX: Final = 256
"""The most values a closed argument holds, so it carries at most 8 bits: the smallest power of two
that holds a 32-card deck and a bid bounded from 18 to 264."""
_BOOLEAN_VALUES: Final = 2
_NULLABLE_ALTERNATIVES: Final = 2
_NULL_TYPE: Final = "null"


class ToolEffect(StrEnum):
    """Whether running a tool can change state outside the run, as the MCP person front hints it
    to a client and checks it against the route's HTTP method."""

    READ_ONLY = "read_only"
    SIDE_EFFECTING = "side_effecting"


class ToolKind(StrEnum):
    """What a tool is, which decides what its answer may depend on."""

    AT_PLACE = "at_place"
    """Acts at and answers about the place its ``place_argument`` names."""
    ENTERS_PLACE = "enters_place"
    """Takes the member to a place it does not hold; carries no free content, keeps and
    publishes nothing."""
    FROM_ARGUMENTS = "from_arguments"
    """Its answer depends only on this call's arguments."""
    READS_STORED = "reads_stored"
    """Its answer shows stored items or the member's stored state across places, so it carries its
    own sets."""


class FillKind(StrEnum):
    """An argument a runner must fill and hide from its model."""

    RETRY_KEY = "retry_key"
    VIEW_REVISION = "view_revision"


class ToolFacts(BaseModel):
    """What a tool says of itself: its kind, where it acts, which arguments the runner fills and
    whether it keeps free content of the call or publishes.

    ``place_argument`` names the argument that holds the place, of the kind ``place_kind``;
    ``filled`` names the argument the runner fills for each ``FillKind`` and hides from its model.
    ``GatewayBackend`` only carries the fact: it still sends a tool's complete parameters, the
    filled arguments included. ``keeps`` says whether the tool keeps free content of the call and
    ``publishes`` whether it publishes. A tool without facts lists no ``facts`` key, and its calls
    are the same. A declaration is refused when its facts name a place or filled argument its
    schema lacks, when an ``at_place`` or ``enters_place`` tool has no place argument, and when an
    ``enters_place`` tool keeps or publishes.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: ToolKind
    place_argument: str | None = Field(default=None, min_length=1)
    place_kind: str | None = Field(default=None, min_length=1)
    filled: dict[FillKind, str] = Field(default_factory=dict[FillKind, str])
    keeps: bool = Field(default=False, strict=True)
    publishes: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        placed = self.kind in {ToolKind.AT_PLACE, ToolKind.ENTERS_PLACE}
        if placed and self.place_argument is None:
            raise ValueError("a tool that acts at or enters a place names its place argument")
        if self.kind is ToolKind.ENTERS_PLACE and (self.keeps or self.publishes):
            raise ValueError("a tool that enters a place carries no content to keep or publish")
        return self

    def argument_names(self) -> frozenset[str]:
        """The arguments the facts name: the place argument and the filled ones."""
        named = {*self.filled.values()}
        if self.place_argument is not None:
            named.add(self.place_argument)
        return frozenset(named)


class ToolDeclaration(BaseModel):
    """One tool as a model sees it: its name, its purpose, its arguments.

    ``effect`` and ``facts`` are for the host, not the model: the gateway projection picks its
    fields explicitly, so they never reach a prompt; the person front reads ``effect`` for the MCP
    read-only hint. ``effect`` defaults to side-effecting because a tool nobody classified must be
    assumed to change state. ``parameters`` is the argument schema; ``facts`` says what the tool is.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    parameters: dict[str, Any]
    effect: ToolEffect = ToolEffect.SIDE_EFFECTING
    facts: ToolFacts | None = None

    @model_validator(mode="after")
    def _facts_name_declared_arguments(self) -> Self:
        if self.facts is not None:
            lacking = self.facts.argument_names() - declared_arguments(self.parameters).keys()
            if lacking:
                raise ValueError(f"the facts name arguments the schema lacks: {sorted(lacking)}")
        return self


def schema_alternatives(schema: JsonValue) -> tuple[JsonObject, ...]:
    """The object ``schema`` and every schema it reaches through ``anyOf``, ``oneOf`` and
    ``allOf``. An app's declared schema has every reference inlined, so none is resolved."""
    if not isinstance(schema, dict):
        return ()
    found = [schema]
    for keyword in ("anyOf", "oneOf", "allOf"):
        alternatives = schema.get(keyword)
        if isinstance(alternatives, list):
            found.extend(
                each for alternative in alternatives for each in schema_alternatives(alternative)
            )
    return tuple(found)


def declared_arguments(parameters: JsonObject) -> dict[str, list[JsonValue]]:
    """Each argument the tool's schema names, with every schema that declares it: the root's
    ``properties`` and those of its alternatives."""
    declared: dict[str, list[JsonValue]] = {}
    for alternative in schema_alternatives(parameters):
        properties = alternative.get("properties")
        if isinstance(properties, dict):
            for name, schema in properties.items():
                declared.setdefault(name, []).append(schema)
    return declared


def _integer_limit(schema: JsonObject, keyword: str, inward: int) -> int | None:
    limit = schema.get(keyword)
    if isinstance(limit, int) and not isinstance(limit, bool):
        return limit + inward
    return None


def _integer_values(schema: JsonObject) -> int | None:
    """How many integers the schema allows, or ``None`` when a side is unbounded."""
    lows = (_integer_limit(schema, "minimum", 0), _integer_limit(schema, "exclusiveMinimum", 1))
    highs = (_integer_limit(schema, "maximum", 0), _integer_limit(schema, "exclusiveMaximum", -1))
    low, high = (
        [limit for limit in lows if limit is not None],
        [limit for limit in highs if limit is not None],
    )
    if schema.get("type") != "integer" or not low or not high:
        return None
    return max(min(high) - max(low) + 1, 0)


def _plain_value_count(schema: JsonObject) -> int | None:
    enumeration = schema.get("enum")
    if isinstance(enumeration, list):
        return len(enumeration)
    if "const" in schema:
        return 1
    if schema.get("type") == "boolean":
        return _BOOLEAN_VALUES
    return _integer_values(schema)


def _value_count(schema: JsonValue) -> int | None:
    """How many values an enumeration, a single const, a boolean or a doubly bounded integer
    allows, plus the null of an ``anyOf`` that pairs exactly one of them with a null schema."""
    if not isinstance(schema, dict):
        return None
    alternatives = schema.get("anyOf")
    if isinstance(alternatives, list) and len(alternatives) == _NULLABLE_ALTERNATIVES:
        counted = [each for each in alternatives if each != {"type": _NULL_TYPE}]
        if len(counted) == 1 and isinstance(counted[0], dict):
            count = _plain_value_count(counted[0])
            if count is not None:
                return count + 1
    return _plain_value_count(schema)


def _is_closed_schema(schema: JsonValue) -> bool:
    count = _value_count(schema)
    return count is not None and count <= CLOSED_VALUES_MAX


def closed_arguments(parameters: JsonObject) -> frozenset[str]:
    """The arguments whose every declared schema is closed: an enumeration, a single const, a
    boolean or an integer bounded on both sides, or one of these made nullable by an ``anyOf`` with
    a null schema, whose null counts as a value. A closed schema holds at most
    ``CLOSED_VALUES_MAX`` values, null included, so it carries at most 8 bits. A declared argument
    is one named by the root ``properties`` or by an ``anyOf``, ``oneOf`` or ``allOf`` alternative,
    and one open schema of a name opens that argument; the member client reads a tool's
    alternatives the same way when it decides which arguments the tool declares."""
    return frozenset(
        name
        for name, schemas in declared_arguments(parameters).items()
        if all(_is_closed_schema(schema) for schema in schemas)
    )


def _admits_only_declared(parameters: JsonObject) -> bool:
    """Whether the root schema allows no argument beyond the properties it declares."""
    return parameters.get("additionalProperties") is False and not (
        parameters.keys() & {"patternProperties", "$ref"}
    )


def is_closed(declaration: ToolDeclaration) -> bool:
    """Whether the tool states that it neither keeps nor publishes, admits no argument beyond the
    ones it declares and has every declared argument closed.

    A tool without facts has stated neither, so it is not closed. The arguments its facts name, the
    place and the filled ones, count as closed. A root schema that does not forbid further
    arguments (``additionalProperties: false``, no ``patternProperties``, no ``$ref``) can admit
    free content its properties do not show, so the tool is not closed. ``route_tools`` and a
    strict record already forbid further arguments.
    """
    facts = declaration.facts
    if facts is None or facts.keeps or facts.publishes:
        return False
    parameters = declaration.parameters
    return (
        _admits_only_declared(parameters)
        and declared_arguments(parameters).keys()
        <= closed_arguments(parameters) | facts.argument_names()
    )


@dataclass(frozen=True)
class ToolOutcome:
    """What a tool answers: the text a model is shown, whether the call failed and, for a tool that
    lets the agent see, the one picture the model reads next to the text.

    ``content`` is the model's text and ``image`` is ``None`` unless the tool lets the agent see.
    ``loads`` names the deferred tools the answer loads. An answer that loads is references
    alone: its ``content`` is blank, it has no error and no image, and it names each tool once,
    only tools of the request's ``deferred_tools``. The next round's ``tool`` message holds one
    ``tool_reference`` part per name, in order, and the host gets the names on
    ``ToolResultEvent.loads``. An answer that breaks these rules, or an ``ends_turn`` that is not
    a bool, is a host defect: the call ends ``failed``, the model reads ``Error: The tool
    failed.`` and the turn goes on. The MCP person front answers the same texts, ``The tool
    failed.`` and ``The tool result was too large to return.`` (``agents.turn``), and treats an
    outcome with ``loads`` or ``ends_turn`` as that failure, since it defers no tool and ends no
    turn of the person's own agent. A handler that raises is the same defect: the model is told
    the call failed and only the exception's class name is written; ``TurnStopped`` is the one
    exception, which ends the turn unchanged. A returned ``is_error`` goes to the model as
    ``Error: `` followed by the content, and the turn goes on. A result over ``MAX_EVENT_BYTES``
    is replaced by a fixed error sentence.

    ``ends_turn`` asks the backend to end the turn after this answer's round without a further
    model request. It takes effect when every call of the round ran, no answer of the round is an
    error and this answer is the round's last; an error answer never ends a turn. The loads of an
    answer that ends the turn take no effect, since no later request exists in that turn. The MCP
    person front ends no turn of its own agent and fails an answer that asks for it.
    """

    content: str
    is_error: bool
    image: ToolImage | None = None
    loads: tuple[str, ...] = ()
    ends_turn: bool = field(default=False, kw_only=True)


type HandToolHandler = Callable[[Principal, JsonObject], Awaitable[ToolOutcome]]


@dataclass(frozen=True)
class HandTool:
    """A tool the app serves itself, in its own process, for the person a turn acts for.

    ``handler`` is ``async (Principal, JsonObject) -> ToolOutcome``; ``JsonObject`` is a
    ``dict[str, JsonValue]``, so a handler narrows a nested value with ``isinstance`` before it
    reads it.
    """

    declaration: ToolDeclaration
    handler: HandToolHandler


_NAME_KEY: Final = "name"
_EFFECT_KEY: Final = "effect"
_FACTS_KEY: Final = "facts"
_EXCLUDED_KEY: Final = "excluded"


@dataclass(frozen=True)
class ToolMark:
    """What ``agent_tool`` wrote: the tool's name, its effect class and its facts, if any."""

    name: str
    effect: ToolEffect
    facts: ToolFacts | None = None


@dataclass(frozen=True)
class ToolExclusion:
    """What ``not_an_agent_tool`` wrote: the reason a route is no tool."""

    reason: str


def agent_tool(
    *, name: str, effect: ToolEffect, facts: ToolFacts | None = None
) -> dict[str, object]:
    """The mark that makes a route a tool: pass it as FastAPI's ``openapi_extra``.

    A route becomes a tool only through its own mark; the other decision is
    ``not_an_agent_tool``, and a route holds only one of them, both stored under the one extension
    key ``x-agent-tool``. ``facts`` become the tool's facts; facts that fail validation against
    the route's arguments are refused with the other breaches of the profile. The client imports
    no FastAPI.
    """
    mark: dict[str, object] = {_NAME_KEY: name, _EFFECT_KEY: effect.value}
    if facts is not None:
        mark[_FACTS_KEY] = facts.model_dump(mode="json")
    return {AGENT_TOOL_EXTENSION: mark}


def not_an_agent_tool(*, reason: str) -> dict[str, object]:
    """The exclusion of a route, with its reason: pass it as FastAPI's ``openapi_extra``.

    An excluded route yields no tool and no mark. The generator reads the same extension key as
    for ``agent_tool``, so one route cannot hold both decisions, and it validates the reason. An
    excluded operation is never judged against the profile: its method, parameters, body,
    responses and description may be anything, which is how an upload, a stream or a browser-only
    route is left out.
    """
    return {AGENT_TOOL_EXTENSION: {_EXCLUDED_KEY: reason}}


def read_decision(extension: JsonValue) -> ToolMark | ToolExclusion | None:
    """The decision an ``x-agent-tool`` value holds, or ``None`` when it is neither shape.

    Raises ``ValueError`` for an exclusion whose reason is not a non-blank string and for facts
    that fail validation.
    """
    if not isinstance(extension, dict):
        return None
    if extension.keys() == {_EXCLUDED_KEY}:
        reason = extension[_EXCLUDED_KEY]
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("an exclusion needs a reason that is a non-blank string")
        return ToolExclusion(reason)
    if extension.keys() in ({_NAME_KEY, _EFFECT_KEY}, {_NAME_KEY, _EFFECT_KEY, _FACTS_KEY}):
        name, effect = extension[_NAME_KEY], extension[_EFFECT_KEY]
        if isinstance(name, str) and isinstance(effect, str) and effect in ToolEffect:
            facts = (
                ToolFacts.model_validate(extension[_FACTS_KEY]) if _FACTS_KEY in extension else None
            )
            return ToolMark(name, ToolEffect(effect), facts)
    return None


def inlined_schema(
    node: JsonValue, definitions: JsonObject, prefix: str, seen: tuple[str, ...] = ()
) -> JsonValue:
    """The schema with every ``$ref`` that starts with ``prefix`` replaced by its definition.

    An annotation beside a reference wins over the definition's own. Raises ``ValueError`` for a
    recursive or unresolved reference (a non-local one included), a reference that is no string, a
    definition that is no object, or a keyword beside a reference that is no annotation.
    """
    if isinstance(node, list):
        return [inlined_schema(item, definitions, prefix, seen) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" not in node:
        return {
            key: inlined_schema(value, definitions, prefix, seen) for key, value in node.items()
        }
    reference = node["$ref"]
    if not isinstance(reference, str):
        raise ValueError("a $ref must be a string")
    name = reference.removeprefix(prefix)
    if name in seen or name not in definitions:
        raise ValueError("a schema is recursive or unresolved")
    resolved = inlined_schema(definitions[name], definitions, prefix, (*seen, name))
    if not isinstance(resolved, dict):
        raise ValueError("a referenced schema must be an object")
    siblings = {key: value for key, value in node.items() if key != "$ref"}
    if siblings.keys() - SCHEMA_ANNOTATIONS:
        raise ValueError("a reference may carry only an annotation beside it")
    return {**resolved, **siblings}


def untitled_schema(node: JsonValue) -> JsonValue:
    """The schema without ``title`` and the OpenAPI ``discriminator`` at any depth.

    A ``discriminator`` mapping holds references that no inlined schema resolves, and the ``const``
    of each variant already tells them apart. A property named ``title`` or ``discriminator`` and
    data stay.
    """
    if isinstance(node, list):
        return [untitled_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    kept: JsonObject = {}
    for key, value in node.items():
        if key in _SCHEMA_DROPPED:
            continue
        if key in _SCHEMA_MAPPED and isinstance(value, dict):
            kept[key] = {name: untitled_schema(schema) for name, schema in value.items()}
        elif key in _SCHEMA_VALUED or key in _SCHEMA_LISTED:
            kept[key] = untitled_schema(value)
        else:
            kept[key] = value
    return kept


def _held_schemas(schema: JsonObject) -> Iterator[JsonValue]:
    """The values of the schema that stand where a schema does, by the keyword tables."""
    for keyword, value in schema.items():
        if keyword in _SCHEMA_DEFINED and isinstance(value, dict):
            yield from value.values()
        elif keyword in _SCHEMA_LISTED and isinstance(value, list):
            yield from value
        elif keyword in _SCHEMA_VALUED:
            yield value


def schema_words(schema: JsonValue) -> frozenset[str]:
    """The words a schema declares: the names under ``properties``, the ``enum`` entries and the
    ``const`` that are strings, at any depth, ``$defs`` included.

    Only a position that holds a schema is read, so a default, an example, a discriminator's
    mapping, a key pattern and the value of a keyword the walk does not know give no word, and a
    property or definition spelled like a keyword is only a name.
    """
    if not isinstance(schema, dict):
        return frozenset()
    properties, enumeration = schema.get("properties"), schema.get("enum")
    declared = [
        *(properties if isinstance(properties, dict) else ()),
        *(enumeration if isinstance(enumeration, list) else ()),
        schema.get("const"),
    ]
    own = frozenset(word for word in declared if isinstance(word, str))
    return own.union(*map(schema_words, _held_schemas(schema)))


def tool_parameters(record: type[BaseModel]) -> JsonObject:
    """The record as a tool's input schema: every local reference inlined, no ``$defs``, untitled.

    Untitled is ``untitled_schema``. A tool declared from a record takes its parameters from here,
    so the schema a model reads is the record's own. Raises ``ValueError`` for a recursive or
    non-local reference.
    """
    schema = cast("JsonObject", record.model_json_schema())
    definitions = cast("JsonObject", schema.pop("$defs", {}))
    return cast(
        "JsonObject", untitled_schema(inlined_schema(schema, definitions, _RECORD_DEFINITIONS))
    )
