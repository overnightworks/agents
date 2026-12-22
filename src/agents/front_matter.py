"""The YAML front matter of a Markdown file: where it ends, and what it says.

An agent file and a skill file share one format: YAML front matter between two ``---`` lines,
read as YAML 1.2 by ruamel.yaml, then the body as Markdown. ``split_front_matter`` and
``parse_front_matter`` raise ``ValueError`` with a message that does not name the file; the caller
prefixes it, as it does the message ``first_message`` gives a model's first failing field.

The front matter is input from outside. The parser's events recurse nowhere, while composing,
constructing and validating recurse once per level, so the depth is bounded on the events.
"""

from __future__ import annotations

import io
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Final, Protocol, cast

from pydantic import ValidationError
from ruamel.yaml import YAML, YAMLError
from ruamel.yaml.constructor import ConstructorError, SafeConstructor
from ruamel.yaml.events import (
    AliasEvent,
    CollectionEndEvent,
    CollectionStartEvent,
    Event,
    MappingStartEvent,
    NodeEvent,
    ScalarEvent,
)
from ruamel.yaml.nodes import Node

from agents.turn import MAX_TOOL_INPUT_DEPTH, TOO_DEEP_JSON

_FRONT_MATTER_FENCE: Final = "---"
_PYDANTIC_VALUE_ERROR_LABEL: Final = "Value error, "
_DUPLICATE_KEY: Final = re.compile(r'found duplicate key "(.*?)" with value')
# What ruamel.yaml raises for a scalar it cannot read, besides its own ``YAMLError``: a date that
# does not exist, ``!!bool maybe``, ``!!int ''``, an escape past the last code point.
_PLAIN_LIBRARY_ERRORS: Final = (
    ArithmeticError,
    AttributeError,
    LookupError,
    TypeError,
    ValueError,
)


class _Mark(Protocol):
    """Where ruamel.yaml, which leaves it untyped, says something starts."""

    index: int
    line: int


class _ParsedNode(Protocol):
    """What a parser event that starts a node holds; ``value`` is a scalar's alone."""

    anchor: str | None
    value: str
    start_mark: _Mark


class _UnreadableValue(ConstructorError):
    """A value the YAML library fails on with a plain error, which carries no position."""


class _Constructor(SafeConstructor):
    def construct_non_recursive_object(self, node: Node, tag: str | None = None) -> object:
        try:
            return super().construct_non_recursive_object(node, tag)  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        except _PLAIN_LIBRARY_ERRORS:
            raise _UnreadableValue(problem_mark=node.start_mark) from None  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]


def _reader() -> YAML:
    """A reader for one pass: a failed load leaves its unfinished work in the instance."""
    reader = YAML(typ="safe", pure=True)
    reader.Constructor = _Constructor
    return reader


def split_front_matter(text: str) -> tuple[str, str]:
    """The front matter's YAML text and the body, which has no blank line around it."""
    lines = [line.removesuffix("\r") for line in text.split("\n")]
    if not lines or lines[0] != _FRONT_MATTER_FENCE:
        raise ValueError(f"front matter must open with a {_FRONT_MATTER_FENCE} line")
    try:
        closing = lines.index(_FRONT_MATTER_FENCE, 1)
    except ValueError as error:
        raise ValueError(f"front matter must close with a {_FRONT_MATTER_FENCE} line") from error
    return "\n".join(lines[1:closing]), _without_surrounding_blank_lines(lines[closing + 1 :])


def _without_surrounding_blank_lines(lines: list[str]) -> str:
    first = next((index for index, line in enumerate(lines) if line.strip()), len(lines))
    last = next((index for index in reversed(range(len(lines))) if lines[index].strip()), -1)
    return "\n".join(lines[first : last + 1])


def parse_front_matter(text: str) -> dict[str, object]:
    """The front matter's YAML as a mapping, as ruamel's safe loader builds it.

    Raises ``ValueError`` for whatever cannot be read, nesting deeper than
    ``MAX_TOOL_INPUT_DEPTH`` included; the message names the top-level key where there is one.
    """
    keys = _keys_of_a_document_within_the_depth(_events(text))
    try:
        # ruamel leaves ``parse`` and ``load`` untyped, so their types are partly unknown.
        parsed = _reader().load(io.StringIO(text))  # pyright: ignore[reportUnknownMemberType]
    except YAMLError as error:
        raise ValueError(_yaml_problem(error, keys)) from None
    if not isinstance(parsed, dict):
        raise ValueError("front matter must be a mapping of keys to values")
    return parsed  # pyright: ignore[reportUnknownVariableType]


def _events(text: str) -> Iterator[Event]:
    """The parser's events as it reads them, so a refused document is not read to its end."""
    try:
        yield from _reader().parse(io.StringIO(text))  # pyright: ignore[reportUnknownMemberType]
    except (YAMLError, *_PLAIN_LIBRARY_ERRORS) as error:
        raise ValueError(_yaml_problem(error, [])) from None


@dataclass
class _Open:
    """A mapping or list whose end is not read yet."""

    anchor: str | None
    is_mapping: bool
    nodes: int = 0
    levels_below: int = 0

    def hold(self, levels: int) -> None:
        self.levels_below = max(self.levels_below, levels)


def _keys_of_a_document_within_the_depth(events: Iterable[Event]) -> list[tuple[int, str]]:
    """Each key of the top mapping with the character it starts at, or ``ValueError`` for a
    document nesting deeper than ``MAX_TOOL_INPUT_DEPTH``; an alias is as deep as what it names."""
    keys: list[tuple[int, str]] = []
    path: list[_Open] = []
    levels_of_anchor: dict[str, int] = {}
    for event in events:
        if isinstance(event, CollectionEndEvent):
            closed = path.pop()
            _complete(closed.anchor, closed.levels_below + 1, path, levels_of_anchor)
        if not isinstance(event, NodeEvent):
            continue
        node = cast("_ParsedNode", event)
        if len(path) == 1 and path[0].is_mapping:
            if path[0].nodes % 2 == 0:
                name = node.value if isinstance(event, ScalarEvent) else ""
                keys.append((node.start_mark.index, name))
            path[0].nodes += 1
        opens = isinstance(event, CollectionStartEvent)
        aliased = levels_of_anchor.get(node.anchor or "", 0) if isinstance(event, AliasEvent) else 0
        if len(path) + aliased + opens > MAX_TOOL_INPUT_DEPTH:
            refusal = _in_field(keys, node.start_mark.index, TOO_DEEP_JSON)
            raise ValueError(refusal or TOO_DEEP_JSON)
        if opens:
            # Until it ends, an alias inside it to its own anchor adds no level.
            levels_of_anchor.pop(node.anchor or "", None)
            path.append(_Open(node.anchor, isinstance(event, MappingStartEvent)))
        elif isinstance(event, AliasEvent):
            _complete(None, aliased, path, levels_of_anchor)
        else:
            _complete(node.anchor, 0, path, levels_of_anchor)
    return keys


def _complete(
    anchor: str | None, levels: int, path: list[_Open], levels_of_anchor: dict[str, int]
) -> None:
    """Count one whole node into the collection around it, and under its anchor if it has one."""
    if anchor is not None:
        levels_of_anchor[anchor] = levels
    if path:
        path[-1].hold(levels)


def _in_field(keys: list[tuple[int, str]], index: int, problem: str) -> str | None:
    """``problem`` after the top-level key it lies under, or ``None`` outside every key."""
    field = next((name for start, name in reversed(keys) if start <= index), "")
    return printable(f"{field}: {problem}") if field else None


def printable(message: str) -> str:
    """``message`` with any lone surrogate escaped, which a UTF-8 stream cannot print."""
    return message.encode("utf-8", "backslashreplace").decode("utf-8")


def _yaml_problem(error: Exception, keys: list[tuple[int, str]]) -> str:
    duplicate = _DUPLICATE_KEY.search(str(getattr(error, "problem", None)))
    if duplicate is not None:
        return printable(f"{duplicate[1]}: appears twice")
    mark: _Mark | None = getattr(error, "problem_mark", None)
    where = f" at line {mark.line + 1}" if mark is not None else ""
    if isinstance(error, _UnreadableValue) and mark is not None:
        unreadable = "holds a value YAML cannot read"
        refusal = _in_field(keys, mark.index, unreadable)
        return refusal or f"front matter {unreadable}{where}"
    return f"front matter is not valid YAML{where}"


def first_message(error: ValidationError) -> str:
    """The first failure of a model validation: its field in dots, and what is wrong with it,
    without the library's own ``Value error`` label."""
    first = error.errors(include_input=False, include_url=False)[0]
    field = ".".join(str(part) for part in first["loc"])
    problem = first["msg"].removeprefix(_PYDANTIC_VALUE_ERROR_LABEL)
    return f"{field}: {problem}" if field else problem
