"""The person front answers a call whose arguments do not fit the tool's record, a member tool's
or the one an app gave its own tool, as a tool error naming the failing fields, and never runs the
handler."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any, Literal

import pytest
from logline.testing import LogStream
from pydantic import Discriminator, Field, RootModel, Tag, model_validator

from agents.mcp_server.person import McpPersonFront
from agents.member import (
    ACCEPT_INVITATION_TOOL,
    CONTINUE_SPEAKING_TOOL,
    DECLINE_INVITATION_TOOL,
    GESTURE_TOOL,
    LARGEST_KEEP_DAYS,
    SET_FRAMING_TOOL,
    SET_TURN_STATE_TOOL,
    SPEAK_TOOL,
    STOP_SPEAKING_TOOL,
    StopOutcome,
)
from agents.turn import StrictModel
from tests.support.mcp_person_support import Person, call_tool
from tests.support.member_wire import (
    accept_wire,
    continue_wire,
    decline_wire,
    framing_wire,
    gesture_wire,
    speak_wire,
    stop_wire,
    turn_state_wire,
)

pytestmark = pytest.mark.integration


_REFUSED = "the arguments do not fit the tool: "
_FIGURE = {"url": "https://figure.test/f.vrm", "sha256": "0" * 64}
_FIGURE_LOOK = {"kind": "figure"} | _FIGURE
_MEMBER_TOOLS = (
    ACCEPT_INVITATION_TOOL,
    DECLINE_INVITATION_TOOL,
    SPEAK_TOOL,
    STOP_SPEAKING_TOOL,
    CONTINUE_SPEAKING_TOOL,
    GESTURE_TOOL,
    SET_FRAMING_TOOL,
    SET_TURN_STATE_TOOL,
)


@pytest.fixture
def front(person: Person) -> McpPersonFront:
    return McpPersonFront(
        [person.tool(name) for name in _MEMBER_TOOLS],
        resolve_person=person.resolve,
    )


@pytest.mark.parametrize(
    ("tool", "arguments", "failing"),
    [
        (ACCEPT_INVITATION_TOOL, accept_wire(epoch=-1), "epoch (greater_than_equal)"),
        pytest.param(
            ACCEPT_INVITATION_TOOL,
            accept_wire(keep_days=LARGEST_KEEP_DAYS + 1),
            "keep_days (less_than_equal)",
            id="a keep period above what an app's store can hold is refused",
        ),
        (DECLINE_INVITATION_TOOL, decline_wire(reason="later"), "reason (enum)"),
        (SPEAK_TOOL, speak_wire(text=5), "text (string_type)"),
        (STOP_SPEAKING_TOOL, {}, "place (missing)"),
        (CONTINUE_SPEAKING_TOOL, continue_wire(interrupted=""), "interrupted (too_short)"),
        (GESTURE_TOOL, gesture_wire(gesture="cartwheel"), "gesture (enum)"),
        (SET_FRAMING_TOOL, framing_wire(framing="closeup"), "framing (enum)"),
        (SET_TURN_STATE_TOOL, turn_state_wire(stopped="whatever"), "stopped (enum)"),
    ],
)
def test_a_member_tool_call_that_does_not_fit_its_record_is_a_tool_error_and_never_runs_the_handler(
    front: McpPersonFront,
    person: Person,
    log_lines: LogStream,
    tool: str,
    arguments: dict[str, Any],
    failing: str,
) -> None:
    result = asyncio.run(call_tool(front, tool, arguments))

    (block,) = result.content
    assert (result.is_error, block.text) == (True, _REFUSED + failing)
    assert person.calls == []
    (ended,) = log_lines.events("tool_call.ended")
    assert (ended["tool_name"], ended["outcome"], ended["reason"]) == (
        tool,
        "refused",
        "tool_error",
    )


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        (ACCEPT_INVITATION_TOOL, accept_wire(voices=["en-a", "de-b"])),
        (
            ACCEPT_INVITATION_TOOL,
            accept_wire(looks=[_FIGURE_LOOK | {"gestures": {"wave": _FIGURE}}]),
        ),
        (
            ACCEPT_INVITATION_TOOL,
            accept_wire(looks=[{"kind": "video", "name": "studio-1"}, _FIGURE_LOOK]),
        ),
        (
            ACCEPT_INVITATION_TOOL,
            accept_wire(looks=[_FIGURE_LOOK | {"room": _FIGURE}]),
        ),
        pytest.param(
            ACCEPT_INVITATION_TOOL,
            accept_wire(keep_days=LARGEST_KEEP_DAYS),
            id="the largest keep period an app's store can hold is accepted",
        ),
        (DECLINE_INVITATION_TOOL, decline_wire()),
        (SPEAK_TOOL, speak_wire(mood="happy")),
        (STOP_SPEAKING_TOOL, stop_wire()),
        (CONTINUE_SPEAKING_TOOL, continue_wire()),
        (GESTURE_TOOL, gesture_wire()),
        (SET_FRAMING_TOOL, framing_wire()),
        (SET_TURN_STATE_TOOL, turn_state_wire()),
        (SET_TURN_STATE_TOOL, turn_state_wire(stopped=None)),
    ],
)
def test_a_member_tool_call_that_fits_its_record_reaches_the_handler_as_sent(
    front: McpPersonFront, person: Person, tool: str, arguments: dict[str, Any]
) -> None:
    result = asyncio.run(call_tool(front, tool, arguments))

    assert result.is_error is not True
    assert [(name, sent) for name, _request, sent in person.calls] == [(tool, arguments)]


@pytest.mark.parametrize(
    ("arguments", "failing"),
    [
        pytest.param(
            accept_wire(
                looks=[_FIGURE_LOOK | {"gestures": {"wave": _FIGURE | {"url": "http://a.test"}}}]
            ),
            "looks.0.figure.gestures.wave.url (value_error)",
            id="a key that is a word of the gesture vocabulary is written out",
        ),
        pytest.param(
            accept_wire(looks=[_FIGURE_LOOK | {"gestures": {"cartwheel-secret": _FIGURE}}]),
            "looks.0.figure.gestures.[key] (enum)",
            id="a key outside the vocabulary is named as a key",
        ),
        pytest.param(
            accept_wire(
                looks=[
                    _FIGURE_LOOK
                    | {"gestures": {"cartwheel-secret": _FIGURE | {"url": "http://a.test"}}}
                ]
            ),
            "looks.0.figure.gestures.[key] (enum), looks.0.figure.gestures.[key].url (value_error)",
            id="a caller key that is no vocabulary word stays a key under its entry too",
        ),
        pytest.param(
            accept_wire(looks=[_FIGURE_LOOK | {"gestures": {"url": _FIGURE}}]),
            "looks.0.figure.gestures.[key] (enum)",
            id="a key spelled like a field of the value model is still named as a key",
        ),
        pytest.param(
            accept_wire(looks=[{"kind": "video", "name": "a"}, {"kind": "video", "name": "a"}]),
            "looks (value_error)",
            id="a video look named twice is refused",
        ),
        pytest.param(
            accept_wire(looks=[_FIGURE_LOOK | {"url": "http://a.test"}]),
            "looks.0.figure.url (value_error)",
            id="a failing figure look is named by its declared kind",
        ),
        pytest.param(
            accept_wire(looks=[_FIGURE_LOOK | {"room": _FIGURE | {"url": "http://a.test"}}]),
            "looks.0.figure.room.url (value_error)",
            id="the url of a figure look's room is named under its look",
        ),
        pytest.param(
            accept_wire(looks=[{"kind": "video", "name": "not a name"}]),
            "looks.0.video.name (string_pattern_mismatch)",
            id="a failing video look is named by its declared kind",
        ),
        pytest.param(
            accept_wire(looks=[{"kind": "video", "name": "a", "url": "https://a.test"}]),
            "looks.0.video.[key] (extra_forbidden)",
            id="a field of the other kind of look is named as a key",
        ),
        pytest.param(
            accept_wire(looks=[_FIGURE_LOOK | {"figure": 1}]),
            "looks.0.figure.[key] (extra_forbidden)",
            id="a key spelled like a kind where no union stands is named as a key",
        ),
        pytest.param(
            accept_wire(looks=[{"kind": "hologram-secret"}]),
            "looks.0 (union_tag_invalid)",
            id="a kind outside the union is named at its look",
        ),
        pytest.param(
            accept_wire(**{"unknown-secret": 1}),
            "[key] (extra_forbidden)",
            id="a field the record does not have is named as a key",
        ),
        pytest.param(
            accept_wire(figure=_FIGURE),
            "[key] (extra_forbidden)",
            id="an accept with a figure argument is refused",
        ),
        pytest.param(
            accept_wire(voices=["en-a", "en-a"]),
            "voices (value_error)",
            id="the voices list parses from JSON and a repeated voice is refused",
        ),
        pytest.param(
            accept_wire(voices=[1, 2]),
            "voices.0 (string_type), voices.1 (string_type)",
            id="a list whose items all fail names the items and no length failure",
        ),
        pytest.param(
            accept_wire(voices=[]),
            "voices (too_short)",
            id="a list that is really too short names its length",
        ),
        pytest.param(
            accept_wire(
                epoch="bad-value",
                looks=[
                    _FIGURE_LOOK | {"gestures": {"first-secret": _FIGURE, "second-secret": _FIGURE}}
                ],
            ),
            "epoch (int_type), looks.0.figure.gestures.[key] (enum)",
            id="every failing path once, sorted",
        ),
    ],
)
def test_the_tool_error_names_paths_and_error_types_and_never_an_input_value(
    front: McpPersonFront, person: Person, arguments: dict[str, Any], failing: str
) -> None:
    """CALLING-78. REL-13: an app refuses an unknown argument key."""
    result = asyncio.run(call_tool(front, ACCEPT_INVITATION_TOOL, arguments))

    (block,) = result.content
    assert (result.is_error, block.text) == (True, _REFUSED + failing)
    assert person.calls == []


def test_the_tool_error_names_thinking_when_a_running_turn_comes_with_a_stop_outcome(
    front: McpPersonFront, person: Person
) -> None:
    wire = turn_state_wire(thinking=True, stopped=next(iter(StopOutcome)).value)

    result = asyncio.run(call_tool(front, SET_TURN_STATE_TOOL, wire))

    (block,) = result.content
    assert (result.is_error, block.text) == (True, _REFUSED + "thinking (value_error)")
    assert person.calls == []


class _Colour(StrEnum):
    RED = "red"


class _Line(StrictModel):
    text: str


class _Note(StrictModel):
    kind: Literal["note"]
    body: str


class _Count(StrictModel):
    kind: Literal["count"]
    total: int


@dataclass
class _Marker:  # not frozen, so unhashable, as an app's own Annotated metadata may be
    note: str


type _MemoKind = Annotated[Literal["memo"], _Marker("kind")]


class _Memo(StrictModel):
    kind: _MemoKind
    body: str


class _WrappedNote(RootModel[_Note]):
    pass


class _BlackCat(StrictModel):
    pet: Literal["cat"]
    coat: Literal["black"]
    lives: int


class _WhiteCat(StrictModel):
    pet: Literal["cat"]
    coat: Literal["white"]


class _Dog(StrictModel):
    pet: Literal["dog"]


type _Cat = Annotated[_BlackCat | _WhiteCat, Field(discriminator="coat")]


type _Entry = Annotated[_Note | _Count, Field(discriminator="kind")]
type _Untagged = _Note | _Count
type _Noted = Annotated[_Note, Tag("noted")]
type _Counted[T] = Annotated[T, Tag("counted")]
type _Scores = dict[str, int]
type _ById[T] = dict[str, T]
type _Same[T] = T


def _kind_of(entry: object) -> object:
    return entry.get("kind") if isinstance(entry, dict) else getattr(entry, "kind", None)


type _Tree = int | list[_Tree] | dict[str, _Tree]


@dataclass
class _Grown[T]:
    kind: Literal["grown"]
    tree: T


class _Report(StrictModel):
    """An app's own record, shaped unlike the member tools'."""

    title: str
    line: _Line | None = None
    lines: list[_Line] = []
    scores: dict[str, int] = {}
    aliased_scores: _Scores = {}
    numbered: dict[int, int] = {}
    switches: dict[int, Literal["on"]] = {}
    nested: dict[str, dict[str, _Line]] = {}
    by_name: dict[str, list[_Line]] = {}
    colours: dict[_Colour, int] | None = None
    anything: dict[str, int] | list[int] = []
    entry: Annotated[_Note | _Count, Field(discriminator="kind")] | None = None
    one_entry: _Note | _Count = Field(_Note(kind="note", body="b"), discriminator="kind")
    entries: list[_Entry] = []
    either: _Line | _Note | None = None
    pair: tuple[int, _Line] | None = None
    span: tuple[int, int] | tuple[int, int, int] | None = None
    tree: _Tree | None = None
    wire_name: str = Field("", alias="wireName")
    by_id: _ById[_Line] = {}
    same: _Same[_Line] | None = None
    keyed_entry: Annotated[_Note | _Count, Discriminator("kind")] = _Note(kind="note", body="b")
    wrapped_entry: Annotated[_WrappedNote | _Count, Discriminator("kind")] | None = None
    aliased_union: Annotated[_Untagged | None, Discriminator("kind")] = None
    aliased_members: _Noted | _Counted[_Count] = Field(
        default=_Note(kind="note", body="b"), discriminator=Discriminator(_kind_of)
    )
    called_entry: Annotated[
        Annotated[_Note, Tag("noted")] | Annotated[_Count, Tag("counted")],
        Discriminator(_kind_of),
    ] = _Note(kind="note", body="b")
    grown_entry: Annotated[_Grown[_Tree] | _Count, Discriminator("kind")] | None = None

    aliased_kind: Annotated[_Memo | _Count, Discriminator("kind")] | None = None

    noted_entry: Annotated[_Noted | _Count, Discriminator("kind")] | None = None
    animal: Annotated[_Cat | _Dog, Field(discriminator="pet")] | None = None

    @model_validator(mode="after")
    def _title_is_not_reserved(self) -> _Report:
        if self.title == "reserved":
            raise ValueError("reserved")
        return self


_APP_TOOL = "report_waiting"


@pytest.fixture
def app_front(person: Person) -> McpPersonFront:
    return McpPersonFront(
        [person.tool(_APP_TOOL, record=_Report), person.tool("read_note")],
        resolve_person=person.resolve,
    )


@pytest.mark.parametrize(
    ("arguments", "failing"),
    [
        pytest.param({}, "title (missing)", id="a missing field"),
        pytest.param({"title": 1}, "title (string_type)", id="a wrong type"),
        pytest.param(
            {"title": "t", "caller-secret": 1},
            "[key] (extra_forbidden)",
            id="an undeclared key is not echoed",
        ),
        pytest.param(
            {"title": "t", "scores": {"caller-secret": "x"}},
            "scores.[key] (int_type)",
            id="a key of a plain dict",
        ),
        pytest.param(
            {"title": "t", "aliased_scores": {"caller-secret": "x"}},
            "aliased_scores.[key] (int_type)",
            id="a key of a dict named by a type alias",
        ),
        pytest.param(
            {"title": "t", "numbered": {"4711": "x"}},
            "numbered.[key] (int_type)",
            id="a key of a dict keyed by numbers",
        ),
        pytest.param(
            {"title": "t", "numbered": {"caller-secret": 1}},
            "numbered.[key] (int_parsing)",
            id="a key that fails its own type",
        ),
        pytest.param(
            {"title": "t", "switches": {"caller-secret": "on"}},
            "switches.[key] (int_parsing)",
            id="a key that fails its own type above a fixed value",
        ),
        pytest.param(
            {"title": "t", "nested": {"caller-secret": {"text": {"text": 1}}}},
            "nested.[key].text (string_type)",
            id="a caller key in a nested dict that is spelled like a field",
        ),
        pytest.param(
            {"title": "t", "by_name": {"caller-secret": [{"text": 1}]}},
            "by_name.[key].0.text (string_type)",
            id="a list under a dict key",
        ),
        pytest.param(
            {"title": "t", "colours": {"red": "x"}},
            "colours.red (int_type)",
            id="a key that is a word of the enum keys",
        ),
        pytest.param(
            {"title": "t", "anything": {"caller-secret": "x"}},
            "anything.[key] (int_type), anything.[key] (list_type)",
            id="a union of a dict and a list",
        ),
        pytest.param(
            {"title": "t", "line": {"text": 1}},
            "line.text (string_type)",
            id="a nested model",
        ),
        pytest.param(
            {"title": "t", "lines": [{"text": "a"}, {"text": 1}]},
            "lines.1.text (string_type)",
            id="a list of models",
        ),
        pytest.param(
            {"title": "t", "pair": [1, {"text": 1}]},
            "pair.1.text (string_type)",
            id="a model in a fixed tuple",
        ),
        pytest.param(
            {"title": "t", "span": [1, 2, "x"]},
            "span.[key] (too_long), span.[key].2 (int_type)",
            id="a union of fixed tuples of different lengths",
        ),
        pytest.param(
            {"title": "t", "entry": {"kind": "count", "total": "x"}},
            "entry.count.total (int_type)",
            id="a tagged union",
        ),
        pytest.param(
            {"title": "t", "one_entry": {"kind": "count", "total": "x"}},
            "one_entry.count.total (int_type)",
            id="a tagged union the field itself names",
        ),
        pytest.param(
            {"title": "t", "entries": [{"kind": "note", "body": 1}]},
            "entries.0.note.body (string_type)",
            id="a list of a tagged union",
        ),
        pytest.param(
            {"title": "t", "either": {"text": 1}},
            "either.[key].body (missing), either.[key].kind (missing), "
            "either.[key].text (extra_forbidden), either.[key].text (string_type)",
            id="an untagged union",
        ),
        pytest.param(
            {"title": "t", "by_id": {"mine": {"text": 1}}},
            "by_id.[key].text (string_type)",
            id="a dict named by a generic type alias",
        ),
        pytest.param(
            {"title": "t", "same": {"text": 1}},
            "same.text (string_type)",
            id="a generic type alias that is its own parameter",
        ),
        pytest.param(
            {"title": "t", "keyed_entry": {"kind": "count", "total": "x"}},
            "keyed_entry.count.total (int_type)",
            id="a tagged union the field names with a discriminator object",
        ),
        pytest.param(
            {"title": "t", "called_entry": {"kind": "counted", "total": 1}},
            "called_entry.counted.kind (literal_error)",
            id="a tagged union with a callable discriminator",
        ),
        pytest.param(
            {"title": "t", "wrapped_entry": {"kind": "count", "total": "x"}},
            "wrapped_entry.count.total (int_type)",
            id="a tagged union with a root model variant",
        ),
        pytest.param(
            {"title": "t", "aliased_union": {"kind": "count", "total": "x"}},
            "aliased_union.count.total (int_type)",
            id="a tagged union behind a type alias beside None",
        ),
        pytest.param(
            {"title": "t", "aliased_members": {"kind": "counted", "total": 1}},
            "aliased_members.counted.kind (literal_error)",
            id="tagged union members behind type aliases",
        ),
        pytest.param(
            {"title": "t", "grown_entry": {"kind": "count", "total": "x"}},
            "grown_entry.count.total (int_type)",
            id="a tagged union with a variant generic over a recursive alias",
        ),
        pytest.param(
            {"title": "t", "aliased_kind": {"kind": "memo", "body": 1}},
            "aliased_kind.memo.body (string_type)",
            id="a tagged union with a tag behind a type alias",
        ),
        pytest.param(
            {"title": "t", "noted_entry": {"kind": "note", "body": 1}},
            "noted_entry.note.body (string_type)",
            id="a tagged union with an annotated variant",
        ),
        pytest.param(
            {"title": "t", "animal": {"pet": "cat", "coat": "black", "lives": "x"}},
            "animal.cat.black.lives (int_type)",
            id="a tagged union nested in a tagged union",
        ),
        pytest.param(
            {"title": "reserved"},
            "(value_error)",
            id="a failure of the record as a whole",
        ),
        pytest.param(
            {"title": "t", "wireName": 1},
            "wireName (string_type)",
            id="a field under its alias",
        ),
    ],
)
def test_an_app_tool_refuses_arguments_that_do_not_fit_its_record_without_echoing_a_caller_key(
    app_front: McpPersonFront,
    person: Person,
    log_lines: LogStream,
    arguments: dict[str, Any],
    failing: str,
) -> None:
    result = asyncio.run(call_tool(app_front, _APP_TOOL, arguments))

    (block,) = result.content
    assert (result.is_error, block.text) == (True, _REFUSED + failing)
    assert person.calls == []
    (ended,) = log_lines.events("tool_call.ended")
    assert (ended["outcome"], ended["reason"]) == ("refused", "tool_error")


def test_an_app_tool_refuses_arguments_deep_inside_a_recursive_record(
    app_front: McpPersonFront, person: Person
) -> None:
    # deep enough that a walk which doubles per level never ends
    tree: object = "x"
    for _ in range(40):
        tree = [tree]

    result = asyncio.run(call_tool(app_front, _APP_TOOL, {"title": "t", "tree": tree}))

    (block,) = result.content
    assert result.is_error
    assert block.text.startswith(_REFUSED)
    assert person.calls == []


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        pytest.param(
            _APP_TOOL,
            {"title": "t", "scores": {"a": 1}, "entry": {"kind": "note", "body": "b"}},
            id="a fitting call of a tool with a record",
        ),
        pytest.param("read_note", {"title": 1}, id="any call of a tool without a record"),
    ],
)
def test_an_app_tool_call_the_front_does_not_refuse_reaches_the_handler_as_sent(
    app_front: McpPersonFront, person: Person, tool: str, arguments: dict[str, Any]
) -> None:
    result = asyncio.run(call_tool(app_front, tool, arguments))

    assert result.is_error is not True
    assert [(name, sent) for name, _request, sent in person.calls] == [(tool, arguments)]


def test_a_member_tool_given_a_record_is_refused_when_the_front_is_built(person: Person) -> None:
    with pytest.raises(ValueError, match="member tool"):
        McpPersonFront([person.tool(SPEAK_TOOL, record=_Report)], resolve_person=person.resolve)
