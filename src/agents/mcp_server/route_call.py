"""The in-process call of one marked route: a single ASGI request into the host's whole application.

``app`` is the object the host's server runs, never a router, so the request passes every
middleware. The inner scope is built from the outer one by an allowlist and carries no cookie,
no ``Origin`` and no outer admission: the host's gate admits the inner request on its own. The one
thing it carries on is the call the person front checked, which the route reads with
``relayed_call(scope)`` with its origin in ``relayed_origin(scope)``, and answers its parties
through with ``tell_answer_parties(scope, ...)``.

An argument the schema does not name, a path value that is missing, not a string, empty, ``.``,
``..`` or holding ``/``, and an object or array query value fail the call before any inner
request. ``path`` is the outer ``root_path`` followed by the template with each value as given,
and ``raw_path`` has each value percent-encoded as UTF-8; nothing decodes either again. An absent
or ``null`` query value is omitted, the empty string is sent as ``name=``, a string as itself and
any other scalar as its JSON text. The inner scope holds only ``type``, ``asgi``, ``http_version``,
``scheme``, ``server``, ``client`` and ``root_path`` from the outer one and, for a call the guard
passed with a ``CallMeta``, the key ``relayed_call`` and ``relayed_origin`` read, plus the call's
own method, path,
``raw_path``, query and headers: ``Authorization``, ``Host``, every ``X-Forwarded-For`` line,
``X-Forwarded-Proto`` and the generated ``Content-Length`` (and ``Content-Type: application/json``
with a body). It carries no cookie, ``Origin``, ``Accept-Encoding`` or ``state``, so a route
reading lifespan state from ``scope["state"]`` fails visibly. ``receive`` gives the body once, then
waits until the response is complete and answers ``http.disconnect``.

A 2xx gives the body text, never an image, and a 4xx a failed result with the route's body. A 3xx,
a 5xx, a body over ``MAX_EVENT_BYTES`` (no byte past it is kept), a body that is not UTF-8 and an
app that returns before its response is complete give a failed result with one fixed text; only
the status and the closed ``reason`` are logged (``route_answer.failed``). An exception the app
raises propagates to the front, which answers its own fixed text and writes the tool call's
``failed`` line.
"""

import json
import logging
import re
from dataclasses import dataclass, field
from enum import StrEnum
from http import HTTPStatus
from typing import Final
from urllib.parse import quote, urlencode

import anyio
import anyio.lowlevel
from logline import outgoing_headers

from agents.mcp_server.asgi import field_values
from agents.mcp_server.logger_name import LOGGER_NAME
from agents.mcp_server.person_request import RelayedOrigin
from agents.mcp_wire import AsgiApp, Message, Scope
from agents.member import AnswerParties, CallMeta
from agents.tools import JsonObject, ToolOutcome
from agents.turn import MAX_EVENT_BYTES

_LOG: Final = logging.getLogger(LOGGER_NAME)
ARGUMENTS_REFUSED_TEXT: Final = "the arguments do not fit the tool"
_ROUTE_FAILED_TEXT: Final = "the route did not give a usable answer"
_RELAYED_CALL_SCOPE_KEY: Final = "agents.relayed_call"
_CARRIED_SCOPE_KEYS: Final = (
    _RELAYED_CALL_SCOPE_KEY,
    "type",
    "asgi",
    "http_version",
    "scheme",
    "server",
    "client",
    "root_path",
)
_REPLAYED_FIELDS: Final = (b"authorization", b"host", b"x-forwarded-for", b"x-forwarded-proto")
_UNSAFE_SEGMENTS: Final = frozenset({"", ".", ".."})
_PLACEHOLDER: Final = re.compile(r"\{([^{}]+)\}")


@dataclass
class _RelayedCall:
    """One relayed call in its scope: the meta the front checked, its origin and the parties the
    app told."""

    meta: CallMeta
    origin: RelayedOrigin
    told: AnswerParties | None = None


def with_relayed_call(scope: Scope, call: CallMeta, origin: RelayedOrigin) -> Scope:
    """The scope with the relayed call, set only by the person front after its checks."""
    return {**scope, _RELAYED_CALL_SCOPE_KEY: _RelayedCall(call, origin)}


def _relayed(scope: Scope) -> _RelayedCall | None:
    """The call a server's scope holds, or ``None``: a request from outside holds no scope key,
    since a server builds the scope from the connection, never from a client's bytes."""
    call = scope.get(_RELAYED_CALL_SCOPE_KEY)
    return call if isinstance(call, _RelayedCall) else None


def relayed_call(scope: Scope) -> CallMeta | None:
    """The relayed call's meta the person front checked, or ``None``."""
    call = _relayed(scope)
    return None if call is None else call.meta


def relayed_origin(scope: Scope) -> RelayedOrigin | None:
    """The relayed call's origin, or ``None`` where ``relayed_call`` is."""
    call = _relayed(scope)
    return None if call is None else call.origin


def tell_answer_parties(scope: Scope, parties: AnswerParties) -> None:
    """Tells whom the answer of a relayed call showed; the front returns it on that call alone.

    A handler or a marked route tells it on every answer that passed the guard, empty sets for an
    answer that shows no person, because a runner reads the absence of parties as unknown. In a
    scope that holds no relayed call (a call without a meta, a tool that takes none, a request from
    outside) it changes nothing."""
    call = _relayed(scope)
    if call is not None:
        call.told = parties


def told_answer_parties(scope: Scope) -> AnswerParties | None:
    """The parties the handler or route told of its answer, or ``None``."""
    call = _relayed(scope)
    return None if call is None else call.told


def placeholder_names(template: str) -> frozenset[str]:
    """The names a path template holds in braces; the same grammar the call substitutes."""
    return frozenset(_PLACEHOLDER.findall(template))


@dataclass(frozen=True)
class RouteTarget:
    """A marked operation and where each of its arguments goes; ``body`` is ``None`` without one."""

    method: str
    template: str
    path: frozenset[str]
    query: tuple[str, ...]
    body: frozenset[str] | None

    @property
    def names(self) -> frozenset[str]:
        return self.path | frozenset(self.query) | (self.body or frozenset())


@dataclass(frozen=True)
class _InnerRequest:
    path: str
    raw_path: str
    query_string: str
    body: bytes | None


def _query_text(value: object) -> str | None:
    """The query text of a scalar value; ``None`` for one that is no scalar."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict | list):
        return None
    return json.dumps(value)


def _path_values(target: RouteTarget, arguments: JsonObject) -> dict[str, str] | None:
    values: dict[str, str] = {}
    for name in target.path:
        value = arguments.get(name)
        if not isinstance(value, str) or value in _UNSAFE_SEGMENTS or "/" in value:
            return None
        values[name] = value
    return values


def _query_pairs(target: RouteTarget, arguments: JsonObject) -> list[tuple[str, str]] | None:
    pairs: list[tuple[str, str]] = []
    for name in target.query:
        if arguments.get(name) is None:
            continue
        text = _query_text(arguments[name])
        if text is None:
            return None
        pairs.append((name, text))
    return pairs


def _inner_request(
    target: RouteTarget, root_path: str, arguments: JsonObject
) -> _InnerRequest | None:
    """The request to make, or ``None`` when the arguments do not fit the tool."""
    values = _path_values(target, arguments)
    pairs = _query_pairs(target, arguments)
    if set(arguments) - target.names or values is None or pairs is None:
        return None
    path = root_path + _PLACEHOLDER.sub(lambda found: values[found[1]], target.template)
    raw_path = root_path + _PLACEHOLDER.sub(
        lambda found: quote(values[found[1]], safe=""), target.template
    )
    body = None
    if target.body is not None:
        body = json.dumps({name: arguments[name] for name in target.body if name in arguments})
    query_string = urlencode(pairs, quote_via=quote)
    return _InnerRequest(path, raw_path, query_string, None if body is None else body.encode())


def _headers_of(outer: Scope, body: bytes | None) -> list[tuple[bytes, bytes]]:
    headers = [(name, value) for name in _REPLAYED_FIELDS for value in field_values(outer, name)]
    headers.append((b"content-length", str(len(body or b"")).encode("ascii")))
    headers.extend(
        (name.encode("ascii"), value.encode("ascii")) for name, value in outgoing_headers().items()
    )
    if body is not None:
        headers.append((b"content-type", b"application/json"))
    return headers


def _inner_scope(outer: Scope, target: RouteTarget, request: _InnerRequest) -> Scope:
    scope = {key: outer[key] for key in _CARRIED_SCOPE_KEYS if key in outer}
    scope.update(
        method=target.method,
        path=request.path,
        raw_path=request.raw_path.encode(),
        query_string=request.query_string.encode("ascii"),
        headers=_headers_of(outer, request.body),
    )
    return scope


@dataclass
class _Response:
    """What the app sent, kept within ``MAX_EVENT_BYTES``: no byte past the bound is stored."""

    status: int | None = None
    complete: bool = False
    overflowed: bool = False
    chunks: list[bytes] = field(default_factory=list[bytes])
    size: int = 0

    def take(self, message: Message) -> None:
        if message["type"] == "http.response.start":
            self.status = message["status"]
            return
        chunk = message.get("body", b"")
        if self.size + len(chunk) > MAX_EVENT_BYTES:
            self.overflowed = True
        else:
            self.chunks.append(chunk)
            self.size += len(chunk)
        self.complete = not message.get("more_body", False)


class _RouteFailure(StrEnum):
    """Why a route's answer is no usable result: the ``reason`` of ``route_answer.failed``."""

    NO_STATUS = "no_status"
    INCOMPLETE = "incomplete"
    TOO_LARGE = "too_large"
    STATUS = "status"
    NOT_TEXT = "not_text"


def _failure(reason: _RouteFailure, status: int | None) -> ToolOutcome:
    fields = {"reason": reason} if status is None else {"reason": reason, "status": status}
    _LOG.warning("route_answer.failed", extra=fields)
    return ToolOutcome(_ROUTE_FAILED_TEXT, is_error=True)


def _outcome(response: _Response) -> ToolOutcome:
    status = response.status
    if status is None:
        return _failure(_RouteFailure.NO_STATUS, status)
    if response.overflowed:
        return _failure(_RouteFailure.TOO_LARGE, status)
    if not response.complete:
        return _failure(_RouteFailure.INCOMPLETE, status)
    if HTTPStatus.OK <= status < HTTPStatus.MULTIPLE_CHOICES:
        is_error = False
    elif HTTPStatus.BAD_REQUEST <= status < HTTPStatus.INTERNAL_SERVER_ERROR:
        is_error = True
    else:
        return _failure(_RouteFailure.STATUS, status)
    try:
        return ToolOutcome(b"".join(response.chunks).decode("utf-8"), is_error=is_error)
    except UnicodeDecodeError:
        return _failure(_RouteFailure.NOT_TEXT, status)


def route_failed(outcome: ToolOutcome) -> bool:
    """Whether the outcome is the library's own failure of a route call: the arguments refused or
    no usable answer. It is false for an answer the route itself gave, success or error."""
    return outcome.is_error and outcome.content in (ARGUMENTS_REFUSED_TEXT, _ROUTE_FAILED_TEXT)


async def call_route(
    app: AsgiApp, outer: Scope, target: RouteTarget, arguments: JsonObject
) -> ToolOutcome:
    """Make the one request; an exception the app raises propagates to the front."""
    request = _inner_request(target, outer.get("root_path", ""), arguments)
    if request is None:
        return ToolOutcome(ARGUMENTS_REFUSED_TEXT, is_error=True)
    response = _Response()
    finished = anyio.Event()
    body_sent = False

    async def receive() -> Message:
        nonlocal body_sent
        if body_sent:
            await finished.wait()
            return {"type": "http.disconnect"}
        body_sent = True
        return {"type": "http.request", "body": request.body or b"", "more_body": False}

    async def send(message: Message) -> None:
        response.take(message)
        if response.complete:
            finished.set()
        await anyio.lowlevel.checkpoint()

    await app(_inner_scope(outer, target, request), receive, send)
    return _outcome(response)
