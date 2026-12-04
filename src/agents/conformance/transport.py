"""The transport that carries the suite's member client into a host's own ASGI app."""

from __future__ import annotations

import math
from collections.abc import AsyncIterator
from contextlib import suppress

import anyio
import httpx2
from anyio.abc import TaskGroup
from anyio.streams.memory import MemoryObjectReceiveStream

from agents.mcp_wire import AsgiApp, Message, Scope

_CLIENT_ADDRESS = ("127.0.0.1", 123)


class _Body(httpx2.AsyncByteStream):
    """The app's body chunks, each as the app's ``send`` wrote it, until the app completes."""

    def __init__(
        self, messages: MemoryObjectReceiveStream[Message], disconnected: anyio.Event
    ) -> None:
        self._messages = messages
        self._disconnected = disconnected

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for message in self._messages:
            yield message.get("body", b"")

    async def aclose(self) -> None:
        self._disconnected.set()
        self._messages.close()


class InProcessTransport(httpx2.AsyncBaseTransport):
    """Carries each request to an ASGI app as a task of ``tasks`` and hands the response back as the
    app writes it.

    ``httpx2.ASGITransport`` collects a whole response before it returns it, so a stream that
    stays open, such as a listen, never answers. This transport returns once the app has started
    its response and then yields each body chunk in the order and with the bounds of the app's
    ``send``. Closing the response reaches the app as ``http.disconnect``. The scope carries no
    lifespan ``state``.
    """

    def __init__(self, app: AsgiApp, tasks: TaskGroup) -> None:
        self._app = app
        self._tasks = tasks

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        body = await request.aread()
        disconnected = anyio.Event()
        sender, messages = anyio.create_memory_object_stream[Message](math.inf)
        requested = False

        async def receive() -> Message:
            nonlocal requested
            if not requested:
                requested = True
                return {"type": "http.request", "body": body, "more_body": False}
            await disconnected.wait()
            return {"type": "http.disconnect"}

        async def send(message: Message) -> None:
            with suppress(anyio.BrokenResourceError):
                sender.send_nowait(message)
                if message["type"] == "http.response.body" and not message.get("more_body", False):
                    sender.close()

        async def serve() -> None:
            try:
                await self._app(_scope_of(request), receive, send)
            finally:
                sender.close()

        self._tasks.start_soon(serve)
        started = await messages.receive()
        return httpx2.Response(
            started["status"],
            headers=started.get("headers", []),
            stream=_Body(messages, disconnected),
        )


def _scope_of(request: httpx2.Request) -> Scope:
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": request.method,
        "headers": [(name.lower(), value) for name, value in request.headers.raw],
        "scheme": request.url.scheme,
        "path": request.url.path,
        "raw_path": request.url.raw_path.split(b"?")[0],
        "query_string": request.url.query,
        "server": (request.url.host, request.url.port),
        "client": _CLIENT_ADDRESS,
        "root_path": "",
    }
