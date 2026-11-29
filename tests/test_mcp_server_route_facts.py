"""The facts a route's mark carries become the facts of the tool the route yields."""

from __future__ import annotations

from typing import Any, Literal

import pytest
from pydantic import ValidationError

from agents.tools import FillKind, ToolEffect, ToolFacts, ToolKind, read_decision
from tests.support.route_registration import Registration, application, generated, refused

MOVE_FACTS = ToolFacts(
    kind=ToolKind.AT_PLACE,
    place_argument="table",
    place_kind="table",
    filled={FillKind.RETRY_KEY: "command_id"},
    keeps=True,
)


async def move_card(table: str, command_id: str, card: Literal["a", "b"]) -> Any:
    return {}


def moves(facts: ToolFacts | None) -> Registration:
    return Registration(
        "POST",
        "/tables/{table}/moves",
        move_card,
        tool="move_card",
        effect=ToolEffect.SIDE_EFFECTING,
        facts=facts,
    )


def test_a_route_mark_with_facts_gives_its_tool_those_facts() -> None:
    (tool,) = generated(application(moves(MOVE_FACTS))).tools

    assert tool.declaration.facts == MOVE_FACTS


def test_a_route_mark_without_facts_gives_its_tool_none() -> None:
    (tool,) = generated(application(moves(None))).tools

    assert tool.declaration.facts is None


def test_a_route_mark_whose_facts_name_an_argument_the_route_lacks_is_refused() -> None:
    lacking = MOVE_FACTS.model_copy(update={"place_argument": "room"})

    assert "POST /tables/{table}/moves" in str(refused(application(moves(lacking))))


def test_a_hand_written_mark_whose_facts_are_null_is_refused() -> None:
    with pytest.raises(ValidationError):
        read_decision({"name": "move_card", "effect": "side_effecting", "facts": None})
