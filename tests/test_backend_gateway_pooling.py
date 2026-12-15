"""``GatewayBackend`` keeps one pooled client over a loopback gateway that counts connections."""

from __future__ import annotations

import asyncio

import pytest

from agents.backend.fake_gateway import FakeGateway, Reply, completion, tool_call, tool_round
from agents.backend.gateway import GatewayBackend, GatewayDetail
from agents.http_client import KEEPALIVE_EXPIRY_SECONDS
from agents.tools import ToolOutcome
from agents.turn_events import FinalEvent
from tests.support.gateway_turn_support import (
    UNAVAILABLE,
    Streamed,
    _turn,
    a_request,
    a_tool_request,
    without_rounds,
)
from tests.support.keep_alive_gateway import serving_keep_alive
from tests.support.provider_stream import a_chunk, a_person, an_event_stream
from tests.support.virtual_time import in_virtual_time
from tests.support.waiting import WAIT_SECONDS

pytestmark = pytest.mark.integration


async def _outcome_of(turn):
    (outcome,) = await asyncio.gather(turn, return_exceptions=True)
    return outcome


def test_a_cookie_the_gateway_sets_is_not_sent_back_over_a_pooled_connection(scenario):
    async def drive():
        async with serving_keep_alive(set_cookie="session=1") as gateway:
            async with GatewayBackend(scenario.config(origin=gateway.origin)) as backend:
                for _ in range(2):
                    await _turn(backend, a_request(), scenario.person()[0])
            return gateway.cookies

    assert asyncio.run(drive()) == [None, None]


def test_consecutive_turns_share_one_connection(scenario):
    async def drive():
        async with serving_keep_alive() as gateway:
            async with GatewayBackend(scenario.config(origin=gateway.origin)) as backend:
                outcomes = [await _turn(backend, a_request(), scenario.person()[0]) for _ in "ab"]
            return [stopped for _, stopped in outcomes], gateway.accepted

    assert asyncio.run(drive()) == ([None, None], 1)


def test_a_connection_idle_past_the_keepalive_expiry_is_not_reused(scenario):
    async def drive():
        async with serving_keep_alive() as gateway:
            async with GatewayBackend(scenario.config(origin=gateway.origin)) as backend:
                await _turn(backend, a_request(), scenario.person()[0])
                await asyncio.sleep(KEEPALIVE_EXPIRY_SECONDS * 1.5)
                events, stopped = await _turn(backend, a_request(), scenario.person()[0])
            return without_rounds(events)[-1], stopped, gateway.accepted

    assert asyncio.run(drive()) == (FinalEvent(text="hi"), None, 2)


def test_a_connection_the_gateway_closed_while_idle_still_serves_the_next_turn(scenario):
    async def drive():
        async with serving_keep_alive() as gateway:
            async with GatewayBackend(scenario.config(origin=gateway.origin)) as backend:
                await _turn(backend, a_request(), scenario.person()[0])
                await gateway.close_idle()
                events, stopped = await _turn(backend, a_request(), scenario.person()[0])
            return without_rounds(events)[-1], stopped, gateway.accepted

    assert asyncio.run(drive()) == (FinalEvent(text="hi"), None, 2)


def test_closing_the_backend_ends_its_connection_and_refuses_further_turns(scenario):
    """HOST-1: the host closes the backend it composed, and a turn after that raises."""

    async def drive():
        async with serving_keep_alive() as gateway:
            backend = GatewayBackend(scenario.config(origin=gateway.origin))
            await _turn(backend, a_request(), scenario.person()[0])
            await backend.aclose()
            await gateway.wait_until_ended(1)
            refusal = await _outcome_of(_turn(backend, a_request(), scenario.person()[0]))
            return isinstance(refusal, RuntimeError), gateway.ended

    assert asyncio.run(drive()) == (True, 1)


def test_a_tail_after_done_that_never_ends_does_not_hold_the_answer(scenario):
    """The gateway's tail never ends, so the answer arrives only if the backend stops reading it."""

    async def drive():
        async with serving_keep_alive(tail=True) as gateway:
            async with GatewayBackend(scenario.config(origin=gateway.origin)) as backend:
                async with asyncio.timeout(WAIT_SECONDS):
                    events, stopped = await _turn(backend, a_request(), scenario.person()[0])
                return without_rounds(events)[-1], stopped

    assert asyncio.run(drive()) == (FinalEvent(text="hi"), None)


def test_a_tail_after_done_over_the_size_bound_is_dropped_without_waiting_for_its_end(scenario):
    """On the virtual clock only the size bound can end the tail before any time passes."""
    reply = an_event_stream(a_chunk("hi"), a_chunk(finish_reason="stop"))
    backend = GatewayBackend(
        scenario.config(), transport=Streamed((reply, b"\n" * 300_000), hangs=True)
    )

    async def timed():
        clock = asyncio.get_running_loop().time
        started = clock()
        events, stopped = await _turn(backend, a_request(), scenario.person()[0])
        return without_rounds(events)[-1], stopped, clock() - started

    assert in_virtual_time(timed()) == (FinalEvent(text="hi"), None, 0)


def test_closing_the_backend_during_a_turn_refuses_its_next_round(shop):
    """HOST-1: the host closes the backend it composed, and a round after that raises."""
    gateway = FakeGateway(tool_round(tool_call("c1", "close", {})), completion("never"))
    holder = []

    async def close_the_backend():
        await holder[0].aclose()
        return ToolOutcome("closed", is_error=False)

    tool = shop.add_tool("close", answer=close_the_backend)
    backend = GatewayBackend(shop.config(), tools=[tool], transport=gateway)
    holder.append(backend)

    refusal = asyncio.run(_outcome_of(_turn(backend, a_tool_request([tool], 5), a_person())))

    assert isinstance(refusal, RuntimeError)
    assert len(gateway.requests) == 1


def test_a_redirect_is_not_followed_and_a_cookie_is_not_kept(scenario):
    gateway = FakeGateway(
        Reply(302, {"Location": "http://elsewhere.test/", "Set-Cookie": "session=1"}),
        completion("ok"),
    )
    backend = GatewayBackend(scenario.config(), transport=gateway)

    async def both_in_one_loop():
        async with backend:
            first = await _turn(backend, a_request(), scenario.person()[0])
            await _turn(backend, a_request(), scenario.person()[0])
            return first

    _, first = asyncio.run(both_in_one_loop())

    assert (first.kind, first.code, first.detail) == (*UNAVAILABLE, GatewayDetail.GATEWAY_FAILED)
    assert [sent.url.host for sent in gateway.requests] == ["gateway.test", "gateway.test"]
    assert "cookie" not in gateway.requests[1].headers
