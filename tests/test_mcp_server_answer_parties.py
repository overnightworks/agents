"""A relayed call that passed the person front answers the parties its handler told, and no other
call does: through the SDK client against a served front."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from mcp_types import CallToolResult

from agents.mcp_server import Caller, McpPersonFront
from agents.mcp_wire import ANSWER_PARTIES_META_KEY
from agents.member import STOP_SPEAKING_TOOL, AnswerParties, PlaceRef, place_window_uri
from agents.tools import Principal, ToolFacts, ToolKind, ToolOutcome
from tests.support.mcp_person_support import call_tool
from tests.support.mcp_server_support import MemberApp
from tests.support.member_session_support import MemberTools
from tests.support.member_wire import (
    ADA,
    THE_MEMBER,
    answer_parties,
    answer_parties_wire,
    call_meta_wire,
    stop_wire,
    window_from,
)
from tests.support.tool_facts import facts_of

THE_CALLER = Principal.model_validate(THE_MEMBER["principal"])
THE_PLACE_URI = place_window_uri(PlaceRef(kind="room", id="r-1"))
THE_WINDOW = window_from(
    {"generation": "g", "starts_at": 1, "entries": [], "present": [ADA, THE_MEMBER]}
)
AT_THE_PLACE = facts_of(ToolKind.AT_PLACE, place_argument="table", place_kind="room")
READS_STORED = facts_of(ToolKind.READS_STORED)
ENTERS = facts_of(ToolKind.ENTERS_PLACE, place_argument="table", place_kind="room")
THE_TABLE = {"table": "r-1"}
TOLD = answer_parties()
TOLD_NOBODY = AnswerParties(audience=(), present=())


def front_of(tools: MemberTools) -> McpPersonFront:
    return McpPersonFront(
        tools.served(),
        resolve_person=lambda _scope: Caller(THE_CALLER, agent_account=True),
        resources=MemberApp(readable={THE_CALLER: {THE_PLACE_URI: THE_WINDOW}}),
    )


def called(
    tools: MemberTools, tool: str, arguments: dict[str, Any], meta: dict[str, Any] | None
) -> CallToolResult:
    return asyncio.run(call_tool(front_of(tools), tool, arguments, call_meta=meta))


def parties_of(result: CallToolResult) -> object:
    return (result.meta or {}).get(ANSWER_PARTIES_META_KEY)


@pytest.mark.parametrize(
    ("facts", "arguments"),
    [
        pytest.param(AT_THE_PLACE, THE_TABLE, id="a tool at a place"),
        pytest.param(READS_STORED, {}, id="a tool that reads stored items"),
    ],
)
@pytest.mark.parametrize(
    "outcome",
    [
        pytest.param(ToolOutcome("{}", is_error=False), id="an answer"),
        pytest.param(ToolOutcome("the store is full", is_error=True), id="an error"),
    ],
)
def test_a_relayed_call_answers_the_parties_its_handler_told_keep_18(
    facts: ToolFacts, arguments: dict[str, Any], outcome: ToolOutcome
) -> None:
    """KEEP-18: the sets go back in the result's meta whatever the result."""
    tools = MemberTools(
        app_tools={"look": facts}, told={"look": TOLD}, outcomes={"look": [outcome]}
    )

    result = called(tools, "look", arguments, call_meta_wire())

    assert result.is_error is outcome.is_error
    assert parties_of(result) == answer_parties_wire()


def test_an_answer_that_shows_no_person_tells_empty_sets_keep_18() -> None:
    """KEEP-18: empty sets are sets; the runner reads only their absence as unknown."""
    tools = MemberTools(app_tools={"look": READS_STORED}, told={"look": TOLD_NOBODY})

    result = called(tools, "look", {}, call_meta_wire())

    assert parties_of(result) == {"audience": [], "present": []}


@pytest.mark.parametrize(
    ("tool", "facts", "arguments", "meta"),
    [
        pytest.param("look", AT_THE_PLACE, THE_TABLE, None, id="a call without a meta"),
        pytest.param("enter", ENTERS, THE_TABLE, call_meta_wire(), id="a tool that takes no meta"),
        pytest.param(
            STOP_SPEAKING_TOOL,
            None,
            stop_wire(),
            call_meta_wire(),
            id="a member tool that takes none",
        ),
    ],
)
def test_a_call_that_is_no_relayed_call_answers_no_parties_though_its_handler_told_them_keep_19(
    tool: str, facts: ToolFacts | None, arguments: dict[str, Any], meta: dict[str, Any] | None
) -> None:
    """KEEP-19: the handler's telling changes nothing where no meta passed the guard."""
    tools = MemberTools(app_tools={} if facts is None else {tool: facts}, told={tool: TOLD})

    result = called(tools, tool, arguments, meta)

    assert not result.is_error
    assert parties_of(result) is None
