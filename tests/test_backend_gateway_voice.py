"""The voice loop over ``GatewayBackend``: what only the gateway's own deadline and wire decide."""

import asyncio

import pytest

from agents.backend.gateway import GatewayBackend
from agents.voice import DecisionFailed, SentenceStarted
from tests.support import voice_support
from tests.support.gateway_turn_support import Streamed, a_gateway_config
from tests.support.keep_alive_gateway import serving_keep_alive
from tests.support.provider_stream import a_chunk, an_event_stream
from tests.support.voice_lines import a_line
from tests.support.voice_support import RETURNED, RecordingVoice

pytestmark = pytest.mark.integration

place = voice_support.place

_REAL_TIME_BOUND_SECONDS = 10.0

EVENT_STREAM = {"content-type": "text/event-stream"}


def piece(text: str) -> bytes:
    """One content chunk of a streamed round."""
    return an_event_stream(a_chunk(text), done=False)


def finish() -> bytes:
    """The finish chunk and ``[DONE]``."""
    return an_event_stream(a_chunk(finish_reason="stop"))


def test_playing_longer_than_the_turns_limit_plays_every_sentence_without_a_limit_failure(
    place, tmp_path
):
    trace = place.trace
    transport = Streamed(
        (
            lambda: asyncio.sleep(1),
            piece("Eins. Zw"),
            lambda: asyncio.sleep(1),
            piece("ei. Dr"),
            piece("ei."),
            finish(),
        ),
        headers=EVENT_STREAM,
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
        async with (
            serving_keep_alive(parts=tuple(parts)) as gateway,
            GatewayBackend(a_gateway_config(tmp_path, origin=gateway.origin)) as backend,
        ):
            return await place.ended(hearing, backend, place.wake_rule(None, None))

    ending = asyncio.run(asyncio.wait_for(main(), _REAL_TIME_BOUND_SECONDS))

    assert ending == RETURNED
    assert trace.played == ["Eins.", "Zwei.", "Drei."]
    assert not any(isinstance(event, DecisionFailed) for event in trace.events)
