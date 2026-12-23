"""A loopback server that answers one path as a test chooses and keeps what each request carried."""

from __future__ import annotations

import asyncio
import contextlib
import ssl
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from http import HTTPStatus


@dataclass(frozen=True)
class Received:
    """One request as it arrived: ``headers`` by their lower-case names."""

    method: str
    target: str
    headers: dict[str, str]
    body: bytes


@dataclass
class ServedAnswer:
    """Answers every request with ``body`` under ``status``, redirecting to ``location`` when set.

    An answer waits for ``release`` when it is set and never arrives while it stays unset.
    ``arrivals`` holds the event loop's time of each request that came in, answered or not, and
    ``received`` what each of them carried.
    """

    path: str
    body: bytes = b""
    status: int = 200
    location: str | None = None
    release: asyncio.Event | None = None
    port: int = 0
    arrivals: list[float] = field(default_factory=list[float])
    received: list[Received] = field(default_factory=list[Received])
    server: asyncio.Server | None = None
    tls: ssl.SSLContext | None = None

    @property
    def url(self) -> str:
        scheme = "http" if self.tls is None else "https"
        return f"{scheme}://127.0.0.1:{self.port}{self.path}"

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
                received = await _request_of(reader)
                self.arrivals.append(asyncio.get_running_loop().time())
                self.received.append(received)
                if self.release is not None:
                    await self.release.wait()
                where = f"Location: {self.location}\r\n" if self.location else ""
                head = (
                    f"HTTP/1.1 {self.status} {HTTPStatus(self.status).phrase}\r\n"
                    f"Content-Length: {len(self.body)}\r\n{where}\r\n"
                )
                writer.write(head.encode() + self.body)
                await writer.drain()
        except asyncio.IncompleteReadError, ConnectionError:
            pass
        finally:
            writer.close()


async def _request_of(reader: asyncio.StreamReader) -> Received:
    head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1")
    request_line, *header_lines = head.removesuffix("\r\n\r\n").split("\r\n")
    method, target, _ = request_line.split(" ")
    headers = {
        name.lower(): value.strip()
        for name, _, value in (line.partition(":") for line in header_lines)
    }
    body = await reader.readexactly(int(headers.get("content-length", "0")))
    return Received(method, target, headers, body)


@contextlib.asynccontextmanager
async def serving_answer(
    path: str, body: bytes = b"", status: int = 200, *, tls: ssl.SSLContext | None = None
) -> AsyncIterator[ServedAnswer]:
    """Serves ``path`` over HTTP, or over HTTPS when ``tls`` is the server's context."""
    served = ServedAnswer(path=path, body=body, status=status, tls=tls)
    server = await asyncio.start_server(served.serve, "127.0.0.1", 0, ssl=tls)
    served.port = server.sockets[0].getsockname()[1]
    served.server = server
    async with server:
        try:
            yield served
        finally:
            server.close_clients()
