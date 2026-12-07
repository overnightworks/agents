"""The facts a route's mark carries become the facts of the tool the route yields."""

from __future__ import annotations

from typing import Any, Literal

import pytest

from agents.tools import FillKind, ToolEffect, ToolFacts, ToolKind
from tests.support.route_registration import Registration, application, generated, refused

pytestmark = pytest.mark.integration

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


@pytest.mark.parametrize(
    "facts", [MOVE_FACTS, None], ids=["facts given to the tool", "no facts, none given"]
)
def test_a_route_mark_gives_its_tool_the_facts_it_carries(facts: ToolFacts | None) -> None:
    (tool,) = generated(application(moves(facts))).tools

    assert tool.declaration.facts == facts


def test_a_route_mark_whose_facts_name_an_argument_the_route_lacks_is_refused() -> None:
    lacking = MOVE_FACTS.model_copy(update={"place_argument": "room"})

    assert "POST /tables/{table}/moves" in str(refused(application(moves(lacking))))


def test_a_hand_edited_mark_whose_facts_are_null_is_refused() -> None:
    app = application(moves(MOVE_FACTS))
    document = app.openapi()
    document["paths"]["/tables/{table}/moves"]["post"]["x-agent-tool"]["facts"] = None

    assert "POST /tables/{table}/moves" in str(refused(app, document))
