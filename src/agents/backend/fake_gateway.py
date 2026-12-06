"""A scripted gateway for an app's real-entry proof: a transport that answers like one. It is a
test kit: no production module outside it imports it.

Pass a ``FakeGateway`` as ``GatewayBackend(config, transport=...)``. Each request takes the
next reply; the last one repeats. ``requests`` holds what the backend sent.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field

import httpx2
from pydantic import JsonValue

from agents.backend.model_prices import model_info_of
from agents.tools import JsonObject
from agents.turn import ModelPrices


@dataclass(frozen=True)
class Reply:
    status: int = 200
    headers: Mapping[str, str] = field(default_factory=dict[str, str])
    body: bytes = b""


def _event_stream(*chunks: JsonObject, finish_reason: str, usage: JsonValue | None) -> Reply:
    finish: JsonObject = {"choices": [{"index": 0, "delta": {}, "finish_reason": finish_reason}]}
    chunks += (finish,)
    if usage is not None:
        usage_chunk: JsonObject = {"choices": [], "usage": usage}
        chunks += (usage_chunk,)
    events = [f"data: {json.dumps(chunk)}\n\n" for chunk in chunks] + ["data: [DONE]\n\n"]
    return Reply(headers={"content-type": "text/event-stream"}, body="".join(events).encode())


def _delta(**delta: JsonValue) -> JsonObject:
    return {"choices": [{"index": 0, "delta": delta}]}


def completion(*pieces: str, finish_reason: str = "stop", usage: JsonValue | None = None) -> Reply:
    """A 200 event stream: one content chunk per piece, the finish chunk and ``[DONE]``.

    A ``usage`` is sent as the gateway sends it: the last chunk, with no choice.

    ``completion()`` sends no content chunk, the same round as ``completion("")``: no text.
    """
    chunks = (_delta(content=piece) for piece in pieces)
    return _event_stream(*chunks, finish_reason=finish_reason, usage=usage)


def tool_call(call_id: str, name: str, arguments: JsonObject | str) -> JsonObject:
    """One function call of a model; a string ``arguments`` is sent as written."""
    written = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": written}}


def tool_round(
    *calls: JsonObject, content: str | None = None, usage: JsonValue | None = None
) -> Reply:
    """A 200 event stream that asks for these calls.

    An optional content chunk, one fragment per call with its whole arguments, the ``tool_calls``
    finish chunk, an optional ``usage`` chunk as in ``completion`` and ``[DONE]``.
    """
    chunks = [] if content is None else [_delta(content=content)]
    chunks += [_delta(tool_calls=[{"index": index, **call}]) for index, call in enumerate(calls)]
    return _event_stream(*chunks, finish_reason="tool_calls", usage=usage)


def picture(content: bytes) -> Reply:
    """A 200 image generation that returns these bytes as the one entry's ``b64_json``."""
    entry = {"b64_json": base64.b64encode(content).decode("ascii")}
    return Reply(body=json.dumps({"data": [entry]}).encode())


def model_entry(
    model_name: str,
    prices: ModelPrices,
    *,
    unpriced: Collection[str] = (),
    absent: Collection[str] = (),
) -> JsonObject:
    """One deployment of ``model_name`` in a ``/model/info`` answer, priced as ``prices`` says.

    Each name in ``unpriced`` is a price field of ``ModelPrices`` the entry has no price for,
    written as the gateway writes a missing price. Each name in ``absent`` is a field of
    ``ModelPrices`` whose key the entry leaves out.
    """
    return {"model_name": model_name, "model_info": model_info_of(prices, unpriced, absent)}


def model_info(*entries: JsonObject) -> Reply:
    """A 200 answer of ``GET /v1/model/info`` listing these entries."""
    return Reply(body=json.dumps({"data": list(entries)}).encode())


class FakeGateway(httpx2.AsyncBaseTransport):
    def __init__(self, *replies: Reply) -> None:
        if not replies:
            raise ValueError("a fake gateway needs at least one reply")
        self._replies = list(replies)
        self.requests: list[httpx2.Request] = []

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        await request.aread()
        self.requests.append(request)
        reply = self._replies.pop(0) if len(self._replies) > 1 else self._replies[0]
        return httpx2.Response(reply.status, headers=dict(reply.headers), content=reply.body)
