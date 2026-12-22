"""The YAML front matter of a Markdown file: where it ends, and what it says.

An agent file and a skill file share one format: YAML front matter between two ``---`` lines,
read as YAML 1.2 by ruamel.yaml, then the body as Markdown. ``split_front_matter`` and
``parse_front_matter`` raise ``ValueError`` with a message that does not name the file; the caller
prefixes it, as it does the message ``first_message`` gives a model's first failing field.

The front matter is input from outside. Composing, constructing and validating recurse once per
level, and an alias lets a short document name a deep or endless value, so both are refused on the
parser's events, which recurse nowhere.
"""

from __future__ import annotations

import io
import re
from collections.abc import Iterable, Iterator
from itertools import cycle, repeat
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
_ALIAS: Final = "holds a YAML alias"
_MAX_ECHOED_KEY: Final = 64


class _Mark(Protocol):
    """Where ruamel.yaml, which leaves it untyped, says something starts."""

    index: int
    line: int


class _ParsedNode(Protocol):
    """What a composed node, and a parser event that starts one, holds; ``value`` is text on a
    scalar's alone."""

    value: str
    start_mark: _Mark


class _NodeConstructor(Protocol):
    """The step of ruamel.yaml's constructor, which leaves it untyped, that builds one value."""

    def construct_non_recursive_object(self, node: Node, tag: str | None = None) -> object: ...


class _Reader(Protocol):
    """What this module uses of ruamel.yaml's reader, which leaves it untyped."""

    Constructor: type[SafeConstructor]

    def parse(self, stream: io.StringIO) -> Iterator[Event]: ...

    def load(self, stream: io.StringIO) -> object: ...


class _UnreadableValue(ConstructorError):
    """A value the YAML library fails on with a plain error, which carries no position."""


class _Constructor(SafeConstructor):
    def construct_non_recursive_object(self, node: Node, tag: str | None = None) -> object:
        try:
            base = cast("_NodeConstructor", super())
            return base.construct_non_recursive_object(node, tag)
        except _PLAIN_LIBRARY_ERRORS:
            mark = cast("_ParsedNode", node).start_mark
            raise _UnreadableValue(problem_mark=mark) from None


def _reader() -> _Reader:
    """A reader for one pass: a failed load leaves its unfinished work in the instance."""
    reader = cast("_Reader", YAML(typ="safe", pure=True))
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

    Raises ``ValueError`` for whatever cannot be read, an alias and nesting deeper than
    ``MAX_TOOL_INPUT_DEPTH`` included; the message names the top-level key where there is one.
    """
    keys = _keys_of_an_accepted_document(_events(text))
    try:
        parsed = _reader().load(io.StringIO(text))
    except YAMLError as error:
        raise ValueError(_yaml_problem(error, keys)) from None
    except _PLAIN_LIBRARY_ERRORS:
        # A mapping or list the loader fills late fails outside the constructor, without a position.
        raise ValueError(f"front matter {_UNREADABLE}") from None
    if not isinstance(parsed, dict):
        raise ValueError("front matter must be a mapping of keys to values")
    return cast("dict[str, object]", parsed)


def _events(text: str) -> Iterator[Event]:
    """The parser's events as it reads them, so a refused document is not read to its end."""
    try:
        yield from _reader().parse(io.StringIO(text))
    except (YAMLError, *_PLAIN_LIBRARY_ERRORS) as error:
        raise ValueError(_yaml_problem(error, [])) from None


def _keys_of_an_accepted_document(events: Iterable[Event]) -> list[tuple[int, str]]:
    """Each key of the top mapping with the character it starts at, or ``ValueError`` for an
    alias, a mapping or list as a key, or one nesting deeper than ``MAX_TOOL_INPUT_DEPTH``."""
    keys: list[tuple[int, str]] = []
    for event, is_key, depth in _nodes(events):
        node = cast("_ParsedNode", event)
        if is_key and depth == 1:
            name = node.value if isinstance(event, ScalarEvent) else ""
            keys.append((node.start_mark.index, name))
        problem = _problem_of(event, is_key, depth)
        if problem is not None:
            raise ValueError(_in_field(keys, node.start_mark.index, problem) or problem)
    return keys


def _nodes(events: Iterable[Event]) -> Iterator[tuple[NodeEvent, bool, int]]:
    """Each event that starts a node, with whether it is a key and how many mappings and lists
    are open around it."""
    # One entry per open mapping or list, telling whether its next node is a key.
    open_collections: list[Iterator[bool]] = []
    for event in events:
        if isinstance(event, CollectionEndEvent):
            open_collections.pop()
        elif isinstance(event, NodeEvent):
            is_key = bool(open_collections) and next(open_collections[-1])
            yield event, is_key, len(open_collections)
            if isinstance(event, CollectionStartEvent):
                is_mapping = isinstance(event, MappingStartEvent)
                open_collections.append(cycle((True, False)) if is_mapping else repeat(False))


def _problem_of(event: NodeEvent, is_key: bool, depth: int) -> str | None:
    """Why a node opened inside ``depth`` mappings and lists is refused, if it is."""
    if isinstance(event, AliasEvent):
        return _ALIAS
    if not isinstance(event, CollectionStartEvent):
        return None
    # A collection cannot be a key of a JSON object, and ruamel fails on some.
    if is_key:
        return KEY_NOT_TEXT
    return TOO_DEEP_JSON if depth == MAX_TOOL_INPUT_DEPTH else None


def _in_field(keys: list[tuple[int, str]], index: int, problem: str) -> str | None:
    """``problem`` after the top-level key it lies under, or ``None`` outside every key."""
    field = next((name for start, name in reversed(keys) if start <= index), "")
    return printable(f"{shortened(field)}: {problem}") if field else None


def shortened(key: str) -> str:
    """``key`` as a refusal echoes it, cut when long."""
    return f"{key[:_MAX_ECHOED_KEY]}..." if len(key) > _MAX_ECHOED_KEY else key


def printable(message: str) -> str:
    """``message`` with each character that is not printable escaped: a newline or a terminal
    escape, and a lone surrogate, which a UTF-8 stream cannot print."""
    return "".join(
        char if char.isprintable() else char.encode("unicode_escape").decode("ascii")
        for char in message
    )


def _yaml_problem(error: Exception, keys: list[tuple[int, str]]) -> str:
    duplicate = _DUPLICATE_KEY.search(str(getattr(error, "problem", None)))
    if duplicate is not None:
        return printable(f"{shortened(duplicate[1])}: appears twice")
    mark: _Mark | None = getattr(error, "problem_mark", None)
    where = f" at line {mark.line + 1}" if mark is not None else ""
    if isinstance(error, _UnreadableValue) and mark is not None:
        refusal = _in_field(keys, mark.index, _UNREADABLE)
        return refusal or f"front matter {_UNREADABLE}{where}"
    return f"front matter is not valid YAML{where}"


def first_message(error: ValidationError, at: str | None = None) -> str:
    """The first failure of a model validation: its field in dots, each part cut when long, or
    ``at`` where given, and what is wrong with it, without the library's own ``Value error``
    label, made ``printable``."""
    first = error.errors(include_input=False, include_url=False)[0]
    field = ".".join(shortened(str(part)) for part in first["loc"]) if at is None else at
    problem = first["msg"].removeprefix(_PYDANTIC_VALUE_ERROR_LABEL)
    return printable(f"{field}: {problem}" if field else problem)
