"""A member session whose tools list was still on its way when the app announced a change to its
tools: an argument the app does not declare is left out, and the omission is told."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from pydantic import SecretStr

from agents.member import (
    ACCEPT_INVITATION_TOOL,
    SPEAK_TOOL,
    PlaceRef,
)
from agents.member_outcomes import ArgumentLeftOut
from tests.support.member_session_support import (
    LIMIT_SECONDS,
    GateFront,
    MemberTools,
    a_figure_look,
    accepting,
    opened,
)
from tests.support.scripted_gate import (
    LIST_TOOLS,
    LISTEN,
    GateReply,
    ScriptedGate,
    acknowledging,
    listing,
)

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.integration,
    pytest.mark.gate_front(GateFront.TOOLS),
]


@pytest.mark.parametrize(
    ("tools", "tool", "argument", "calls"),
    [
        pytest.param(
            {"undeclared": frozenset({"looks"})},
            ACCEPT_INVITATION_TOOL,
            "looks",
            lambda session, place: session.accept(accepting(place, looks=(a_figure_look(),))),
            id="an-accept-with-a-look",
        ),
        pytest.param(
            {"undeclared": frozenset({"keeps_queue"})},
            SPEAK_TOOL,
            "keeps_queue",
            lambda session, place: session.speak(
                place, "hello", interrupted="hold-1", keeps_queue=True
            ),
            id="a-speak-that-keeps-the-queue",
        ),
    ],
    indirect=["tools"],
)
async def test_an_undeclared_argument_is_left_out_though_a_tools_notice_came_while_listing(
    gate: ScriptedGate,
    bearer: SecretStr,
    tools: MemberTools,
    call_place: PlaceRef,
    tool: str,
    argument: str,
    calls: Any,
) -> None:
    listing_started, noticed, notice_taken = asyncio.Event(), asyncio.Event(), asyncio.Event()
    left_out: list[ArgumentLeftOut] = []

    async def notifies_while_listing(reply: GateReply) -> None:
        async with asyncio.timeout(LIMIT_SECONDS):
            await listing_started.wait()
        await reply.tools_notice()
        noticed.set()

    async def lists_after_the_notice(reply: GateReply) -> None:
        listing_started.set()
        async with asyncio.timeout(LIMIT_SECONDS):
            await notice_taken.wait()
        await listing(*tools.served())(reply)

    gate.script(LISTEN, acknowledging(tools=True, then=notifies_while_listing))
    gate.script(LIST_TOOLS, lists_after_the_notice)

    async with opened(gate, bearer, on_argument_left_out=left_out.append) as session:
        async with session.listen() as stream:
            call = asyncio.create_task(calls(session, call_place))
            async with asyncio.timeout(LIMIT_SECONDS):
                await noticed.wait()
                await anext(stream)
            notice_taken.set()
            await call

    assert [argument in sent for sent in tools.called(tool)] == [False]
    assert ArgumentLeftOut(tool, argument) in left_out
