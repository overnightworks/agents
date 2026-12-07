"""The in-process transport hands a streamed body over as the app wrote it."""

from __future__ import annotations

import gc
import warnings

import anyio
import httpx2
import pytest

from agents.conformance import InProcessTransport
from agents.mcp_wire import Message, Receive, Scope, Send
from tests.support import member_session_support

pytestmark = pytest.mark.integration

CHUNKS = [b"first", b"second", b"third"]
BOUND_SECONDS = 5


anyio_backend = member_session_support.anyio_backend


@pytest.mark.anyio
async def test_a_streamed_body_arrives_in_the_order_and_bounds_the_app_wrote_it() -> None:
    earlier_read = anyio.Event()
    app_saw_the_earlier_chunks_read = False

    async def app(_scope: Scope, _receive: Receive, send: Send) -> None:
        nonlocal app_saw_the_earlier_chunks_read
        await send({"type": "http.response.start", "status": 200, "headers": []})
        for chunk in CHUNKS[:-1]:
            await send({"type": "http.response.body", "body": chunk, "more_body": True})
        with anyio.move_on_after(BOUND_SECONDS):
            await earlier_read.wait()
            app_saw_the_earlier_chunks_read = True
        await send({"type": "http.response.body", "body": CHUNKS[-1]})

    read: list[bytes] = []
    with anyio.fail_after(BOUND_SECONDS * 2):
        async with anyio.create_task_group() as tasks:
            client = httpx2.AsyncClient(transport=InProcessTransport(app, tasks))
            async with client.stream("GET", "http://host.test/stream") as response:
                async for chunk in response.aiter_raw():
                    read.append(chunk)
                    if len(read) == len(CHUNKS) - 1:
                        earlier_read.set()

    assert (read, app_saw_the_earlier_chunks_read) == (CHUNKS, True)


@pytest.mark.anyio
async def test_a_closed_response_disconnects_the_app_and_drops_its_late_writes() -> None:
    disconnected: list[Message] = []

    async def app(_scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"open", "more_body": True})
        await receive()
        disconnected.append(await receive())
        await send({"type": "http.response.body", "body": b"late", "more_body": True})

    gc.collect()
    with warnings.catch_warnings(record=True) as leaks:
        warnings.simplefilter("always", ResourceWarning)
        with anyio.fail_after(BOUND_SECONDS):
            async with anyio.create_task_group() as tasks:
                client = httpx2.AsyncClient(transport=InProcessTransport(app, tasks))
                async with client.stream("GET", "http://host.test/stream"):
                    pass
        gc.collect()

    assert (disconnected, leaks) == ([{"type": "http.disconnect"}], [])
