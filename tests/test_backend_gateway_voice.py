"""The voice loop over ``GatewayBackend``: what only the gateway's own deadline and wire decide."""

import asyncio
import functools
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence

import httpx2
import pytest

from agents.backend.gateway import GatewayBackend
from agents.voice import DecisionFailed, SentenceStarted
from tests.support import voice_support
from tests.support.gateway_turn_support import a_gateway_config
from tests.support.provider_stream import a_chunk, an_event_stream
from tests.support.voice_lines import a_line
from tests.support.voice_support import RETURNED, RecordingVoice

pytestmark = pytest.mark.integration

place = voice_support.place

_REAL_TIME_BOUND_SECONDS = 10.0

type Wait = Callable[[], Awaitable[object]]
type StreamPart = bytes | Wait


def piece(text: str) -> bytes:
    """One content chunk of a streamed round."""
    return an_event_stream(a_chunk(text), done=False)


def finish() -> bytes:
    """The finish chunk and ``[DONE]``."""
    return an_event_stream(a_chunk(finish_reason="stop"))


class PacedGateway(httpx2.AsyncBaseTransport):
    """Answers every request with one streamed reply: event-stream bytes are sent as one chunk
    and a wait is awaited before the next part."""

    def __init__(self, *parts: StreamPart) -> None:
        self._parts = parts

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        await request.aread()
        headers = {"content-type": "text/event-stream"}
        return httpx2.Response(200, headers=headers, stream=_PacedBody(self._parts))


class _PacedBody(httpx2.AsyncByteStream):
    def __init__(self, parts: Sequence[StreamPart]) -> None:
        self._parts = parts

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for part in self._parts:
            if isinstance(part, bytes):
                yield part
            else:
                await part()


async def _stream_one_reply(
    parts: Sequence[StreamPart], reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> None:
    """Answer one request with ``parts`` as one chunked event stream, then close."""
    head = await reader.readuntil(b"\r\n\r\n")
    length = re.search(rb"content-length: *(\d+)", head, re.IGNORECASE)
    await reader.readexactly(int(length[1]) if length else 0)
    writer.write(
        b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
        b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
    )
    for part in parts:
        if isinstance(part, bytes):
            writer.write(b"%x\r\n%s\r\n" % (len(part), part))
            await writer.drain()
        else:
            await part()
    writer.write(b"0\r\n\r\n")
    await writer.drain()
    writer.close()
    await writer.wait_closed()


def test_playing_longer_than_the_turns_limit_plays_every_sentence_without_a_limit_failure(
    place, tmp_path
):
    trace = place.trace
    transport = PacedGateway(
        lambda: asyncio.sleep(1),
        piece("Eins. Zw"),
        lambda: asyncio.sleep(1),
        piece("ei. Dr"),
        piece("ei."),
        finish(),
    )
    backend = GatewayBackend(a_gateway_config(tmp_path), transport=transport)
    voice = RecordingVoice(trace, seconds_per_sentence=30)
    clock = []

    async def hearing(trace):
        yield a_line(1, "Erzähl.")
        await trace.until(lambda: len(trace.played) == 3)
        clock.append(asyncio.get_running_loop().time())

    assert place.run(hearing, backend, voice=voice) == RETURNED

    assert place.agent().max_duration_seconds < clock[0]
    assert trace.played == ["Eins.", "Zwei.", "Drei."]
    assert not any(isinstance(event, DecisionFailed) for event in trace.events)


def test_a_reply_streamed_slowly_over_a_real_socket_plays_the_same_sentences(place, tmp_path):
    trace = place.trace
    parts = [
        piece("Eins. Zw"),
        lambda: trace.until(lambda: SentenceStarted("Eins.") in trace.entries),
        piece("ei. Dr"),
        lambda: trace.until(lambda: SentenceStarted("Zwei.") in trace.entries),
        piece("ei."),
        finish(),
    ]

    async def hearing(trace):
        yield a_line(1, "Zähl bis drei.")
        await trace.until(lambda: len(trace.played) == 3)

    async def main():
        server = await asyncio.start_server(
            functools.partial(_stream_one_reply, parts), "127.0.0.1", 0
        )
        port = server.sockets[0].getsockname()[1]
        config = a_gateway_config(tmp_path)
        gateway = config.gateway.model_copy(update={"origin": f"http://127.0.0.1:{port}"})
        async with (
            server,
            GatewayBackend(config.model_copy(update={"gateway": gateway})) as backend,
        ):
            try:
                return await place.ended(hearing, backend, place.wake_rule(None, None))
            finally:
                server.close_clients()

    ending = asyncio.run(asyncio.wait_for(main(), _REAL_TIME_BOUND_SECONDS))

    assert ending == RETURNED
    assert trace.played == ["Eins.", "Zwei.", "Drei."]
    assert not any(isinstance(event, DecisionFailed) for event in trace.events)
