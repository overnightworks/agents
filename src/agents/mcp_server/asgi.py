"""What the person front's ASGI shell needs: header fields, the bearer reader, request body, the
replayed body, written answer, the framed error answer with the request id it echoes, the
withheld answer and the closed label a withheld answer is logged under.

The shell stands before the SDK and refuses in this order. A request with an ``Origin`` header is
403, because its clients are agents, which send none. Anything but ``POST`` is 405 with
``Allow: POST``. A body over ``MAX_EVENT_BYTES`` is 413. A body with a repeated member, ``NaN``,
``Infinity`` or a number that overflows is refused before dispatch with the JSON-RPC parse error.
Every request that is not explicitly revision 2026-07-28, an absent or older
``MCP-Protocol-Version`` and ``initialize`` included, gets ``-32022`` naming the served version.
The SDK answers the rest of the protocol: an ``Mcp-Method`` mismatch ``-32020``, a missing
``_meta`` ``-32602``, an unknown method 404."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection, Container, Sequence
from dataclasses import dataclass
from http import HTTPStatus
from typing import Final

import anyio.lowlevel
from mcp_types import ErrorData, JSONRPCError
from pydantic import JsonValue, StrictInt, TypeAdapter, ValidationError

from agents.mcp_wire import (
    JSON_MEDIA_TYPE,
    PROTOCOL_VERSION_HEADER,
    Message,
    Receive,
    Scope,
    Send,
    carries_signature_of,
)
from agents.skills import SKILLS_GET_METHOD, SKILLS_LIST_METHOD
from agents.turn import MAX_EVENT_BYTES, UnicodeText


@dataclass(frozen=True)
class HttpAnswer:
    status: HTTPStatus
    content_type: str | None
    body: bytes


HEADER_ENCODING: Final = "iso-8859-1"
_VERSION_SEPARATOR: Final = ", "
_CONTENT_TYPE_FIELD: Final = b"content-type"
_CONTENT_LENGTH_FIELD: Final = b"content-length"
_BEARER_SCHEME: Final = "bearer"
_ECHOABLE_REQUEST_ID: Final[TypeAdapter[int | str]] = TypeAdapter(StrictInt | UnicodeText)
_HEADERS_OF_STATUS: Final = {
    HTTPStatus.UNAUTHORIZED: [(b"www-authenticate", b"Bearer")],
    HTTPStatus.METHOD_NOT_ALLOWED: [(b"allow", b"POST")],
}


def field_values(scope: Scope, name: bytes) -> list[bytes]:
    return [value for field_name, value in scope["headers"] if field_name.lower() == name]


def protocol_version(scope: Scope) -> str | None:
    values = field_values(scope, PROTOCOL_VERSION_HEADER.lower().encode("ascii"))
    return _VERSION_SEPARATOR.join(v.decode(HEADER_ENCODING) for v in values) if values else None


async def read_body(receive: Receive) -> bytes | None:
    """The request body, or ``None`` once it is past ``MAX_EVENT_BYTES``."""
    body = bytearray()
    while True:
        message = await receive()
        body += message.get("body", b"")
        if len(body) > MAX_EVENT_BYTES:
            return None
        if message["type"] == "http.disconnect" or not message.get("more_body", False):
            return bytes(body)


async def write(send: Send, answer: HttpAnswer) -> None:
    headers = [(_CONTENT_LENGTH_FIELD, str(len(answer.body)).encode("ascii"))]
    if answer.content_type is not None:
        headers.append((_CONTENT_TYPE_FIELD, answer.content_type.encode("ascii")))
    headers.extend(_HEADERS_OF_STATUS.get(answer.status, []))
    await send({"type": "http.response.start", "status": int(answer.status), "headers": headers})
    await send({"type": "http.response.body", "body": answer.body})


WITHHELD: Final = HttpAnswer(HTTPStatus.INTERNAL_SERVER_ERROR, None, b"")
UNAVAILABLE: Final = HttpAnswer(HTTPStatus.SERVICE_UNAVAILABLE, None, b"")
DISCOVER_METHOD: Final = "server/discover"
LISTEN_METHOD: Final = "subscriptions/listen"
_UNKNOWN_METHOD: Final = "unknown_method"
_TOOLS_CALL: Final = "tools/call"
_SERVED_METHODS: Final = frozenset(
    {
        DISCOVER_METHOD,
        "tools/list",
        _TOOLS_CALL,
        "resources/list",
        "resources/read",
        SKILLS_LIST_METHOD,
        SKILLS_GET_METHOD,
        LISTEN_METHOD,
    }
)


async def write_stream(
    respond: Callable[[Send], Awaitable[None]],
    send: Send,
    bearers: Collection[str],
    *,
    seconds: float,
) -> bool:
    """Runs ``respond`` for at most ``seconds``, writing every frame that carries no bearer.

    Answers whether a frame was cut. The response start waits for the first body, so a bearer in
    the first frame still answers ``WITHHELD``; a later one cuts the stream with nothing written.
    Each ``send`` is one whole frame, so a bearer never spans two. The SDK's own writes carry no
    timeout, so the limit is what ends a call whose client stopped reading.
    """
    start: Message | None = None
    cut = False

    async def guarded(message: Message) -> None:
        nonlocal start, cut
        if message["type"] == "http.response.start":
            start = message
        elif any(carries_signature_of(token, message.get("body", b"")) for token in bearers):
            cut = True
            if start is not None:
                await write(send, WITHHELD)
            limit.cancel()
            await anyio.lowlevel.checkpoint()
        else:
            if start is not None:
                held, start = start, None
                await send(held)
            await send(message)

    with anyio.move_on_after(seconds) as limit:
        await respond(guarded)
    return cut


@dataclass(frozen=True)
class RequestLabel:
    """Only closed words: a served method and, for a call, the offered tool's name."""

    method: str
    tool_name: str | None = None

    def fields(self) -> dict[str, str]:
        """The label as the fields of a log line."""
        if self.tool_name is None:
            return {"method": self.method}
        return {"method": self.method, "tool_name": self.tool_name}


def request_label(document: JsonValue, offered_tools: Container[str]) -> RequestLabel:
    """The served method of a request and, for a call, its tool when it is offered."""
    if not isinstance(document, dict):
        return RequestLabel(_UNKNOWN_METHOD)
    method = document.get("method")
    if not isinstance(method, str) or method not in _SERVED_METHODS:
        return RequestLabel(_UNKNOWN_METHOD)
    if method != _TOOLS_CALL:
        return RequestLabel(method)
    params = document.get("params")
    name = params.get("name") if isinstance(params, dict) else None
    return RequestLabel(method, name if isinstance(name, str) and name in offered_tools else None)


def bearers_of(scope: Scope) -> list[str]:
    """Every credential the request presents under the ``bearer`` scheme, in the gate's grammar.

    Reads only; whether the request is admitted is the gate's decision, never this front's.
    """
    credentials: list[str] = []
    for value in field_values(scope, b"authorization"):
        parts = value.decode(HEADER_ENCODING).split()
        if len(parts) == 2 and parts[0].casefold() == _BEARER_SCHEME:
            credentials.append(parts[1])
    return credentials


def request_id(document: JsonValue) -> int | str | None:
    """The id a refusal can echo; a boolean or a non-Unicode string answers as no id at all."""
    identifier = document.get("id") if isinstance(document, dict) else None
    try:
        return _ECHOABLE_REQUEST_ID.validate_python(identifier)
    except ValidationError:
        return None


def error_answer(request_id: int | str | None, error: ErrorData) -> HttpAnswer:
    reply = JSONRPCError(jsonrpc="2.0", id=request_id, error=error)
    return HttpAnswer(
        HTTPStatus.BAD_REQUEST, JSON_MEDIA_TYPE, reply.model_dump_json(by_alias=True).encode()
    )


def replayed(body: bytes, receive: Receive) -> Receive:
    """The body the shell already read, once, then the live channel for anything after it."""
    pending = [{"type": "http.request", "body": body, "more_body": False}]

    async def replay() -> Message:
        return pending.pop() if pending else await receive()

    return replay


def answer_of(sent: Sequence[Message]) -> HttpAnswer:
    [start, *bodies] = sent
    content_type = next(
        (value.decode("ascii") for name, value in start["headers"] if name == b"content-type"),
        None,
    )
    body = b"".join(message.get("body", b"") for message in bodies)
    return HttpAnswer(HTTPStatus(start["status"]), content_type, body)
