"""A loopback server that serves platform's sharing list as a test chooses and counts requests."""

from __future__ import annotations

import asyncio
import contextlib
import json
import ssl
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime

ISSUER = "https://id.test"

_REASONS = {200: "OK", 302: "Found", 404: "Not Found", 503: "Service Unavailable"}


def sharing_body(**changes: object) -> bytes:
    """A valid version 1 list; ``changes`` replace its keys, a ``datetime`` as its ISO text."""
    body: dict[str, object] = {
        "version": 1,
        "issuer": ISSUER,
        "valid_until": "2026-11-29T12:01:00Z",
        "agents": ["ada"],
        "public": ["ada"],
        "agent_accounts": ["agent-1"],
    }
    return json.dumps(body | changes, default=datetime.isoformat).encode()


@dataclass
class ServedSharingList:
    """Answers every request with ``body`` under ``status``, redirecting to ``location`` when set.

    An answer waits for ``release`` when it is set and never arrives while it stays unset.
    ``arrivals`` holds the event loop's time of each request that came in, answered or not.
    """

    body: bytes = b""
    status: int = 200
    location: str | None = None
    release: asyncio.Event | None = None
    port: int = 0
    arrivals: list[float] = field(default_factory=list[float])
    server: asyncio.Server | None = None
    tls: ssl.SSLContext | None = None

    @property
    def url(self) -> str:
        scheme = "http" if self.tls is None else "https"
        return f"{scheme}://127.0.0.1:{self.port}/sharing.json"

    @property
    def requests(self) -> int:
        return len(self.arrivals)

    def stop(self) -> None:
        """Close the listener and every open connection: the next request meets no server."""
        assert self.server is not None
        self.server.close()
        self.server.close_clients()

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                await reader.readuntil(b"\r\n\r\n")
                self.arrivals.append(asyncio.get_running_loop().time())
                if self.release is not None:
                    await self.release.wait()
                where = f"Location: {self.location}\r\n" if self.location else ""
                head = (
                    f"HTTP/1.1 {self.status} {_REASONS[self.status]}\r\n"
                    f"Content-Length: {len(self.body)}\r\n{where}\r\n"
                )
                writer.write(head.encode() + self.body)
                await writer.drain()
        except asyncio.IncompleteReadError, ConnectionError:
            pass
        finally:
            writer.close()


@contextlib.asynccontextmanager
async def serving_sharing_list(
    body: bytes = b"", status: int = 200, *, tls: ssl.SSLContext | None = None
) -> AsyncIterator[ServedSharingList]:
    """Serves over HTTP, or over HTTPS when ``tls`` is the server's context."""
    served = ServedSharingList(body=body, status=status, tls=tls)
    server = await asyncio.start_server(served.serve, "127.0.0.1", 0, ssl=tls)
    served.port = server.sockets[0].getsockname()[1]
    served.server = server
    async with server:
        try:
            yield served
        finally:
            server.close_clients()
