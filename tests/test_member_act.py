"""The ``act`` marker of a place's line: a written line that says what someone did."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from agents.member import PlaceEntry
from tests.support.voice_lines import a_line, read_back_over_the_wire


def an_act() -> PlaceEntry:
    return a_line(1, "Ada plays", kind="move", spoken=False, act=True)


def test_an_act_line_survives_the_wire_with_its_marker() -> None:
    assert read_back_over_the_wire(an_act()).act is True


@pytest.mark.parametrize("spoken", [False, True])
def test_a_line_that_is_no_act_dumps_without_the_key(spoken: bool) -> None:
    dumped = json.loads(a_line(1, "Ada says", spoken=spoken).model_dump_json())

    assert "act" not in dumped


def test_a_spoken_line_is_refused_with_act() -> None:
    spoken_act = {**an_act().model_dump(), "spoken": True}

    with pytest.raises(ValidationError):
        PlaceEntry.model_validate(spoken_act)


@pytest.mark.parametrize(
    ("line", "said"),
    [
        pytest.param(a_line(1, "Ada says"), True, id="a-spoken-line-of-someone-else"),
        pytest.param(a_line(1, "Ada writes", spoken=False), True, id="a-written-line"),
        pytest.param(a_line(1, "I say", own=True), False, id="the-members-own-line"),
        pytest.param(an_act(), False, id="an-act"),
    ],
)
def test_only_a_line_someone_else_said_may_call_the_member(line: PlaceEntry, said: bool) -> None:
    assert line.said_by_a_person is said
