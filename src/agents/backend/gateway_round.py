"""One streamed chat round of a turn, read and judged.

The round's one line is written when its request ends; the stops it raises are the gateway
transport's.

A round is complete only at ``[DONE]`` after ``finish_reason: stop`` or ``tool_calls``; the client
judges what the gateway sends, so a provider stream the gateway cuts and closes with a finish
reason of its own reads as complete. The status 200 ends the turn as follows:

- ``stop`` with non-empty text of at most ``MAX_EVENT_BYTES``: one ``AssistantTextEvent`` per text
  piece as it arrives, then ``FinalEvent``.
- ``tool_calls`` with a whole round: the calls run in order, then the next request.
- An error event (a JSON object with an ``error`` key), with or without a following ``[DONE]``, is
  ``failed: provider_unavailable``, detail ``gateway_failed``; nothing of the event is kept, its
  message included.
- Anything else is ``failed: provider_error``, detail ``malformed_reply``, and pieces already
  yielded stand: a stream that ends or breaks before ``[DONE]``, a ``[DONE]`` with no finish
  reason, an event that is no JSON object or no chunk, a line that is no UTF-8, empty text,
  another ``finish_reason``, a lone surrogate, a longer reply, a round that is not whole.

A round is judged whole before anything runs, though its text shows as it streams. Only the
request's tool names are offered and accepted, so a call to any other name, arguments that are not
a JSON object, an empty round, a reply that names one call id twice or a call id used in an
earlier round refuses the round (``failed: provider_error``) with no handler run. After ``[DONE]``
a round reads the rest of the reply, up to 1 second and 64 KiB, so the pool keeps the connection;
a longer or slower tail closes the connection instead and costs the turn at most that second.
With ``one_call_per_reply`` the round's ``model_request.ended`` line carries ``calls_not_run``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from dataclasses import dataclass
from typing import Final

import httpx2
from logline import StepTimer
from pydantic import TypeAdapter

from agents.backend import TurnStopped
from agents.backend.gateway_request import MAX_REQUEST_BYTES
from agents.backend.gateway_transport import (
    UNREADABLE_REPLY,
    GatewayDetail,
    before,
    malformed_reply,
    refuse_after,
    request_line,
    unavailable,
)
from agents.backend.streamed_round import (
    AssembledMessage,
    MalformedRound,
    RoundErrorEvent,
    StreamedRound,
    read_round,
)
from agents.backend.tool_result import RequestedCall
from agents.tools import JsonObject
from agents.turn import NonEmptyUnicodeText, TurnUsage

_LOGGER: Final = logging.getLogger(__name__)
_MODEL_REQUEST_EVENT: Final = "model_request.ended"
_TRAILING_READ_SECONDS: Final = 1
_TRAILING_READ_BYTES: Final = 65536
_ARGUMENTS: Final = TypeAdapter(JsonObject)
_CALL_ID: Final = TypeAdapter(NonEmptyUnicodeText)
_ROUND_TEXT: Final = TypeAdapter(NonEmptyUnicodeText | None)


@dataclass(frozen=True)
class JudgedRound:
    """One judged reply: the answer when the model stopped, else the calls it asked for.

    ``text`` is the answer, or the text that came with the calls. ``served`` is the prefix of
    ``calls`` the turn runs; the rest reach the model as not run. ``calls_not_run`` counts them
    when one call per reply split the round, else it is None.
    """

    text: str
    calls: tuple[RequestedCall, ...]
    served: tuple[RequestedCall, ...] = ()
    calls_not_run: int | None = None
    usage: TurnUsage | None = None


def _add_usage(step: StepTimer, usage: TurnUsage | None) -> None:
    if usage is not None:
        step.add(
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cached_input_tokens=usage.cached_input_tokens,
            cache_write_tokens=usage.cache_write_tokens,
            cache_write_1h_tokens=usage.cache_write_1h_tokens,
        )


async def streamed_round(
    open_request: Callable[[StepTimer], contextlib.AbstractAsyncContextManager[httpx2.Response]],
    offered: frozenset[str],
    earlier_call_ids: set[str],
    deadline: float,
    one_call_per_reply: bool,
) -> AsyncGenerator[str | JudgedRound, None]:
    """Each text piece of a round as it streams, then the round, judged whole.

    Opening the request and each read run under the deadline, and no timeout spans a yield. A
    deadline reached while the app holds a piece fails the round's line when the app pulls on. The
    round's one line is written when the request ends, and a failure, the round's judgement
    included, is raised after its handler ends.
    """
    failure: TurnStopped | None = None
    completed: list[StreamedRound] = []
    async with (
        request_line(StepTimer(_MODEL_REQUEST_EVENT, _LOGGER)) as step,
        contextlib.AsyncExitStack() as stack,
    ):
        response = await before(deadline, stack.enter_async_context(open_request(step)))
        chunks = await stack.enter_async_context(contextlib.aclosing(_chunks(response, deadline)))
        reading = read_round(chunks, round_limit_bytes=MAX_REQUEST_BYTES)
        try:
            async with contextlib.aclosing(reading) as parts:
                while not isinstance(part := await anext(parts), StreamedRound):
                    step.first_output()
                    yield part
                    refuse_after(deadline)
                completed.append(part)
        except httpx2.DecodingError, MalformedRound:
            failure = malformed_reply()
        except RoundErrorEvent:
            failure = unavailable(GatewayDetail.GATEWAY_FAILED)
        if failure is not None:
            raise failure
        _add_usage(step, completed[0].usage)
        await _read_to_the_end(chunks)
        judged = _judged(completed[0], offered, earlier_call_ids, one_call_per_reply)
        if judged.calls_not_run is not None:
            step.add(calls_not_run=judged.calls_not_run)
    yield judged


async def _chunks(response: httpx2.Response, deadline: float) -> AsyncGenerator[bytes, None]:
    """The response's byte chunks, each read under the turn's deadline."""
    async with contextlib.aclosing(response.aiter_bytes()) as chunks:
        while (chunk := await before(deadline, anext(chunks, None))) is not None:
            yield chunk


async def _read_to_the_end(chunks: AsyncIterator[bytes]) -> None:
    """Take what follows ``[DONE]`` so the pool keeps the connection; a bad tail only closes it."""
    remaining = _TRAILING_READ_BYTES
    with contextlib.suppress(TimeoutError, httpx2.HTTPError, OSError):
        async with asyncio.timeout(_TRAILING_READ_SECONDS):
            async for chunk in chunks:
                remaining -= len(chunk)
                if remaining < 0:
                    return


def _judged(
    streamed: StreamedRound,
    offered: frozenset[str],
    earlier_call_ids: set[str],
    one_call_per_reply: bool,
) -> JudgedRound:
    try:
        if streamed.finish_reason == "tool_calls":
            return _calls_of(
                streamed.message, offered, earlier_call_ids, streamed.usage, one_call_per_reply
            )
        if streamed.finish_reason == "stop":
            return _answer_of(streamed.message["content"], streamed.usage)
    except UNREADABLE_REPLY:
        pass
    raise malformed_reply()


def _answer_of(text: str | None, usage: TurnUsage | None) -> JudgedRound:
    if text is None or not text.strip():
        raise malformed_reply()
    return JudgedRound(text=text, calls=(), usage=usage)


def _calls_of(
    message: AssembledMessage,
    offered: frozenset[str],
    earlier_call_ids: set[str],
    usage: TurnUsage | None,
    one_call_per_reply: bool,
) -> JudgedRound:
    """Every call of a round is judged before any is shown or run, then split into the served."""
    raw_calls = message["tool_calls"]
    if not raw_calls:
        raise malformed_reply()
    calls: list[RequestedCall] = []
    seen_ids = set(earlier_call_ids)
    for raw in raw_calls:
        function = raw["function"]
        name, call_id = function["name"], _CALL_ID.validate_python(raw["id"])
        if name not in offered or call_id in seen_ids:
            raise malformed_reply()
        seen_ids.add(call_id)
        text = function["arguments"]
        calls.append(
            RequestedCall(
                id=call_id, name=name, arguments=_ARGUMENTS.validate_json(text), arguments_text=text
            )
        )
    served, calls_not_run = (calls[:1], len(calls) - 1) if one_call_per_reply else (calls, None)
    return JudgedRound(
        text=_ROUND_TEXT.validate_python(message["content"]) or "",
        calls=tuple(calls),
        served=tuple(served),
        calls_not_run=calls_not_run,
        usage=usage,
    )
