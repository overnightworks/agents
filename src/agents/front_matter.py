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
import sys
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
# What ruamel.yaml raises for what it cannot read, besides its own ``YAMLError``: a date that does
# not exist, ``!!bool maybe``, ``!!int ''``, an omap with a key twice, an escape past the last code
# point.
_PLAIN_LIBRARY_ERRORS: Final = (
    ArithmeticError,
    AssertionError,
    AttributeError,
    LookupError,
    TypeError,
    ValueError,
)


KEY_NOT_TEXT: Final = "a front matter key must be text"
_UNREADABLE: Final = "holds a value YAML cannot read"
_PAST_THE_STACK: Final = "nests or merges too deeply to be read"
_MAX_ECHOED_KEY: Final = 64


class _Mark(Protocol):
    """Where ruamel.yaml, which leaves it untyped, says something starts."""

    index: int
    line: int


class _ParsedNode(Protocol):
    """What a parser event that starts a node holds; ``value`` is a scalar's alone."""

    anchor: str | None
    value: str
    style: str | None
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
    except RecursionError:
        # The loader composes, and flattens a chain of merges, by recursion, and gives no position.
        raise ValueError(f"front matter {_PAST_THE_STACK}") from None
    except _PLAIN_LIBRARY_ERRORS:
        # A mapping or list the loader fills late fails outside the constructor, without a position.
        raise ValueError(f"front matter {_UNREADABLE}") from None
    if not isinstance(parsed, dict):
        raise ValueError("front matter must be a mapping of keys to values")
    return parsed  # pyright: ignore[reportUnknownVariableType]


def _events(text: str) -> Iterator[Event]:
    """The parser's events as it reads them, so a refused document is not read to its end."""
    try:
        yield from _reader().parse(io.StringIO(text))  # pyright: ignore[reportUnknownMemberType]
    except (YAMLError, *_PLAIN_LIBRARY_ERRORS) as error:
        raise ValueError(_yaml_problem(error, [])) from None


@dataclass(frozen=True)
class _Anchored:
    """How deep what an anchor names is, standing as a value and as the source of a merge."""

    levels: int = 0
    merged_levels: int = 0
    is_collection: bool = False


@dataclass
class _Open:
    """A mapping or list whose end is not read yet.

    A merged one is the source of a ``<<`` merge, whose pairs become the surrounding mapping's,
    so it adds no level.
    """

    anchor: str | None
    # What stands under the anchor while this is open; a node inside may take the name over.
    entry: _Anchored
    is_mapping: bool
    merged: bool
    depth: int
    nodes: int = 0
    levels_below: int = 0
    merges_next_value: bool = False

    def hold(self, levels: int) -> None:
        self.levels_below = max(self.levels_below, levels)

    def next_node_is_key(self) -> bool:
        return self.is_mapping and self.nodes % 2 == 0

    def next_node_is_merged(self) -> bool:
        if self.is_mapping:
            return self.merges_next_value and not self.next_node_is_key()
        return self.merged


def _keys_of_a_document_within_the_depth(events: Iterable[Event]) -> list[tuple[int, str]]:
    """Each key of the top mapping with the character it starts at, or ``ValueError`` for a
    document nesting deeper than ``MAX_TOOL_INPUT_DEPTH`` or holding a mapping or list as a key;
    an alias is as deep as what it names."""
    keys: list[tuple[int, str]] = []
    path: list[_Open] = []
    anchors: dict[str, _Anchored] = {}
    for event in events:
        if isinstance(event, CollectionEndEvent):
            _close(path, anchors)
        elif isinstance(event, NodeEvent):
            _enter(event, path, anchors, keys)
    return keys


def _enter(
    event: NodeEvent,
    path: list[_Open],
    anchors: dict[str, _Anchored],
    keys: list[tuple[int, str]],
) -> None:
    """Take up one node: a key where it stands as one, its depth, and what it leaves open."""
    node = cast("_ParsedNode", event)
    parent = path[-1] if path else None
    merged = parent is not None and parent.next_node_is_merged()
    if parent is not None:
        if parent.next_node_is_key():
            _take_key(event, path, anchors, keys)
        parent.nodes += 1
    depth = 0 if parent is None else parent.depth
    opens = isinstance(event, CollectionStartEvent)
    aliased = _aliased_levels(event, anchors, merged)
    added = int(not merged) if opens else aliased
    _refuse_too_deep(node, depth + added, opens, path, keys)
    if isinstance(event, AliasEvent):
        if parent is not None:
            parent.hold(aliased)
        return
    # Until a collection ends, an alias inside it to its own anchor adds no level.
    entry = _Anchored(is_collection=opens)
    if node.anchor is not None:
        anchors[node.anchor] = entry
    if opens:
        is_mapping = isinstance(event, MappingStartEvent)
        path.append(_Open(node.anchor, entry, is_mapping, merged, depth + added))


def _refuse_too_deep(
    node: _ParsedNode,
    depth: int,
    opens: bool,
    path: list[_Open],
    keys: list[tuple[int, str]],
) -> None:
    """``ValueError`` for a node reaching past the depth, or written past what can be composed."""
    if depth > MAX_TOOL_INPUT_DEPTH:
        refusal = _in_field(keys, node.start_mark.index, TOO_DEEP_JSON) or TOO_DEEP_JSON
        raise ValueError(refusal)
    # A merged list and its mappings are written levels that add no depth, while composing
    # recurses at least once on each: none past the recursion limit loads, so none is read.
    if opens and len(path) == sys.getrecursionlimit():
        refusal = _in_field(keys, node.start_mark.index, _PAST_THE_STACK)
        raise ValueError(refusal or f"front matter {_PAST_THE_STACK}")


def _aliased_levels(event: NodeEvent, anchors: dict[str, _Anchored], merged: bool) -> int:
    """How many levels an alias adds where it stands; a node that is no alias adds none."""
    if not isinstance(event, AliasEvent):
        return 0
    named = anchors.get(cast("_ParsedNode", event).anchor or "", _Anchored())
    return named.merged_levels if merged else named.levels


def _take_key(
    event: NodeEvent,
    path: list[_Open],
    anchors: dict[str, _Anchored],
    keys: list[tuple[int, str]],
) -> None:
    """Note a key of the mapping being read: whether it merges, and its name at the top."""
    node = cast("_ParsedNode", event)
    at_top = len(path) == 1
    # A collection cannot be a key of a JSON object, and ruamel fails on some.
    named = anchors.get(node.anchor or "", _Anchored())
    aliases_one = isinstance(event, AliasEvent) and named.is_collection
    if isinstance(event, CollectionStartEvent) or aliases_one:
        refusal = None if at_top else _in_field(keys, node.start_mark.index, KEY_NOT_TEXT)
        raise ValueError(refusal or KEY_NOT_TEXT)
    is_scalar = isinstance(event, ScalarEvent)
    path[-1].merges_next_value = is_scalar and node.style is None and node.value == "<<"
    if at_top:
        keys.append((node.start_mark.index, node.value if is_scalar else ""))


def _close(path: list[_Open], anchors: dict[str, _Anchored]) -> None:
    """Count the collection that just ended into the one around it, and under its anchor."""
    closed = path.pop()
    # The mappings of a merged list added nothing to it, so as a value it is one level deeper.
    levels = closed.levels_below + (2 if closed.merged and not closed.is_mapping else 1)
    if closed.anchor is not None and anchors[closed.anchor] is closed.entry:
        merged_levels = levels - (1 if closed.is_mapping else 2)
        anchors[closed.anchor] = _Anchored(levels, max(merged_levels, 0), is_collection=True)
    if path:
        path[-1].hold(closed.levels_below if closed.merged else levels)


def _in_field(keys: list[tuple[int, str]], index: int, problem: str) -> str | None:
    """``problem`` after the top-level key it lies under, or ``None`` outside every key."""
    field = next((name for start, name in reversed(keys) if start <= index), "")
    return printable(f"{shortened(field)}: {problem}") if field else None


def shortened(key: str) -> str:
    """``key`` as a refusal echoes it, cut when long."""
    return f"{key[:_MAX_ECHOED_KEY]}..." if len(key) > _MAX_ECHOED_KEY else key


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
        refusal = _in_field(keys, mark.index, _UNREADABLE)
        return refusal or f"front matter {_UNREADABLE}{where}"
    return f"front matter is not valid YAML{where}"


def first_message(error: ValidationError) -> str:
    """The first failure of a model validation: its field in dots, and what is wrong with it,
    without the library's own ``Value error`` label."""
    first = error.errors(include_input=False, include_url=False)[0]
    field = ".".join(str(part) for part in first["loc"])
    problem = first["msg"].removeprefix(_PYDANTIC_VALUE_ERROR_LABEL)
    return f"{field}: {problem}" if field else problem
