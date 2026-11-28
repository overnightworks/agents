"""The facts a route's mark carries become the facts of the tool the route yields."""

from __future__ import annotations

from typing import Any, Literal

import pytest
from fastapi import FastAPI

from agents.mcp_server import RouteProfileError, route_tools
from agents.tools import (
    FillKind,
    ToolEffect,
    ToolFacts,
    ToolKind,
    agent_tool,
)

MOVE_FACTS = ToolFacts(
    kind=ToolKind.AT_PLACE,
    place_argument="table",
    place_kind="table",
    filled={FillKind.RETRY_KEY: "command_id"},
    keeps=True,
)


async def move_card(table: str, command_id: str, card: Literal["a", "b"]) -> Any:
    return {}


def generated_with(facts: ToolFacts | None) -> Any:
    app = FastAPI()
    app.add_api_route(
        "/tables/{table}/moves",
        move_card,
        methods=["POST"],
        openapi_extra=agent_tool(name="move_card", effect=ToolEffect.SIDE_EFFECTING, facts=facts),
        description="Moves a card.",
    )
    return route_tools(app.openapi(), app, mark_route=lambda method, template: (method, template))


def test_a_route_mark_with_facts_gives_its_tool_those_facts() -> None:
    (tool,) = generated_with(MOVE_FACTS).tools

    assert tool.declaration.facts == MOVE_FACTS


def test_a_route_mark_without_facts_gives_its_tool_none() -> None:
    (tool,) = generated_with(None).tools

    assert tool.declaration.facts is None


def test_a_route_mark_whose_facts_name_an_argument_the_route_lacks_is_refused() -> None:
    lacking = MOVE_FACTS.model_copy(update={"place_argument": "room"})

    with pytest.raises(RouteProfileError):
        generated_with(lacking)
