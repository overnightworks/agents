"""The gateway path's stops, the turn's deadline and one request on the pool.

The app's key is read here and sent as the bearer; it is written to no exception or log record.
This module writes no line itself: a request's line is the timer its caller builds.

A request goes out as ``POST`` (``GET`` for the model list) with no redirect followed, no cookie
stored or sent and no proxy variable read, and HTTPS trusts the configured ``ca_file`` alone
(``agents.http_client``). The key is one printable ASCII line of at most 1024 bytes; any other
content is ``failed: provider_unavailable``, detail ``key_unusable``.

The status of the gateway's answer decides how the request ends:

- 200 passes to the caller to read.
- 429 is ``refused: busy``; ``retry_after_s`` comes from the ``Retry-After`` delay-seconds, at most
  ``MAX_RETRY_AFTER_S``, and an HTTP-date or no header gives none.
- 422 whose error ``type`` is ``budget_exceeded`` (a spent person or app budget) is
  ``refused: budget_spent``, decided from the status and the checked error type, never the
  message; the body is read within ``MAX_EVENT_BYTES`` only to find it.
- Another 4xx is ``failed: provider_unavailable``, detail ``gateway_refused``, with no body read.
- 1xx, a 2xx other than 200, 3xx and 5xx are ``failed: provider_unavailable``, detail
  ``gateway_failed``, with no body read and a ``Retry-After`` ignored.
- A connection refused or reset or lost while the stream runs, a TLS failure and an origin the
  HTTP library refuses are ``failed: provider_unavailable``, detail ``connection_failed``.

A person or app over budget reads as ``budget_spent``, no outage. ``detail`` is the reason of the
request's line.
"""

from __future__ import annotations

import asyncio
import contextlib
import ssl
import time
from collections.abc import AsyncGenerator, Awaitable, Coroutine, Mapping
from enum import StrEnum
from http import HTTPStatus
from pathlib import Path
from typing import Final

import httpx2
from logline import StepTimer
from pydantic import JsonValue

from agents.backend import MAX_RETRY_AFTER_S, TurnStopKind, TurnStopped
from agents.backend.streamed_round import checked_error_of
from agents.config import ChatGateway
from agents.http_client import is_bearer_value, policy_client
from agents.turn import MAX_EVENT_BYTES, FailureCode, RejectionCode, loaded_json

_BUDGET_EXCEEDED: Final = "budget_exceeded"
_MAX_KEY_BYTES: Final = 1024
UNREADABLE_REPLY: Final = (
    ValueError,
    KeyError,
    IndexError,
    TypeError,
    AttributeError,
    RecursionError,
)


class GatewayDetail(StrEnum):
    """Why a request stopped: the reason of its line."""

    KEY_UNUSABLE = "key_unusable"
    GATEWAY_REFUSED = "gateway_refused"
    GATEWAY_FAILED = "gateway_failed"
    CONNECTION_FAILED = "connection_failed"
    MALFORMED_REPLY = "malformed_reply"


def read_key(key_file: Path) -> str:
    try:
        with key_file.open("rb") as file:
            raw = file.read(_MAX_KEY_BYTES + 1)
    except OSError:
        raise unavailable(GatewayDetail.KEY_UNUSABLE) from None
    line = raw.decode("ascii", errors="replace").removesuffix("\n")
    if len(raw) > _MAX_KEY_BYTES or not is_bearer_value(line):
        raise unavailable(GatewayDetail.KEY_UNUSABLE)
    return line


class GatewayStop(TurnStopped):
    """A stop the gateway path's own code raises, with the context and frames of where it arose."""


def unavailable(detail: GatewayDetail) -> TurnStopped:
    return GatewayStop(TurnStopKind.FAILED, FailureCode.PROVIDER_UNAVAILABLE, detail=detail)


@contextlib.asynccontextmanager
async def opened(
    client: httpx2.AsyncClient, path: str, key: str, step: StepTimer, *, content: str | None = None
) -> AsyncGenerator[httpx2.Response, None]:
    """The gateway's 200 response, open while it is read; a connection lost meanwhile is raised.

    The host's ``logline.configure`` puts the trace on the request. The response's status goes on
    the request's line, and so does ``connect_ms`` when the request opened a new connection,
    whether or not a response came.
    """
    headers = {"Authorization": f"Bearer {key}"}
    if content is not None:
        headers["Content-Type"] = "application/json"
    connecting = _ConnectTimes()
    try:
        # ssl.SSLError is an OSError.
        async with client.stream(
            "GET" if content is None else "POST",
            path,
            content=content,
            headers=headers,
            extensions={"trace": connecting.note},
        ) as response:
            step.add(status=response.status_code)
            await _raise_unless_ok(response)
            yield response
    except httpx2.HTTPError, httpx2.InvalidURL, OSError:
        raise unavailable(GatewayDetail.CONNECTION_FAILED) from None
    finally:
        if (connect_ms := connecting.milliseconds()) is not None:
            step.add(connect_ms=connect_ms)


class _ConnectTimes:
    """When a request's new connection started to connect and finished, by the library's events.

    The library fires these events only for a connection without a stream. The event's ``info``
    carries the request with the bearer header, so it is never read.
    """

    _STARTED: Final = "connection.connect_tcp.started"
    _TCP_DONE: Final = "connection.connect_tcp.complete"
    _TLS_STARTED: Final = "connection.start_tls.started"
    _TLS_DONE: Final = "connection.start_tls.complete"

    def __init__(self) -> None:
        self._at: dict[str, float] = {}

    def note(self, event: str, info: Mapping[str, object]) -> Coroutine[None, None, None]:
        # The library awaits the callback and rejects anything but a coroutine.
        del info
        self._at.setdefault(event, time.perf_counter())
        return asyncio.sleep(0)

    def milliseconds(self) -> float | None:
        """The connect, or its TLS handshake, in milliseconds; none when it did not complete."""
        started = self._at.get(self._STARTED)
        if self._TLS_STARTED in self._at:
            done = self._at.get(self._TLS_DONE)
        else:
            done = self._at.get(self._TCP_DONE)
        if started is None or done is None:
            return None
        return round((done - started) * 1000, 3)


def gateway_client(
    gateway: ChatGateway, transport: httpx2.AsyncBaseTransport | None
) -> httpx2.AsyncClient:
    try:
        verify = True
        if gateway.ca_file is not None and transport is None:
            verify = ssl.create_default_context(cafile=str(gateway.ca_file))
        # The deadline is the only timeout.
        return policy_client(
            base_url=gateway.origin, transport=transport, verify=verify, timeout=None
        )
    except httpx2.InvalidURL, OSError:  # ssl.SSLError is an OSError.
        raise unavailable(GatewayDetail.CONNECTION_FAILED) from None


async def before[Result](deadline: float, step: Awaitable[Result]) -> Result:
    """Await a step of the turn; the turn's one deadline cancels it."""
    scope = asyncio.timeout_at(deadline)
    try:
        async with scope:
            return await step
    except TimeoutError:
        if not scope.expired():
            raise
        raise limit_exceeded() from None


def refuse_after(deadline: float) -> None:
    """A step the turn has not started is not started past its deadline."""
    if asyncio.get_running_loop().time() >= deadline:
        raise limit_exceeded()


def limit_exceeded() -> TurnStopped:
    return GatewayStop(TurnStopKind.FAILED, FailureCode.LIMIT_EXCEEDED)


async def _raise_unless_ok(response: httpx2.Response) -> None:
    """A 200 passes; any other status ends the turn or the list as the module docstring says."""
    status = response.status_code
    if status == HTTPStatus.OK:
        return
    if status == HTTPStatus.TOO_MANY_REQUESTS:
        wait = _wait_seconds(response.headers.get("Retry-After"))
        raise GatewayStop(TurnStopKind.REFUSED, RejectionCode.BUSY, retry_after_s=wait)
    if status == HTTPStatus.UNPROCESSABLE_CONTENT and _is_spent_budget(await _error_of(response)):
        raise GatewayStop(TurnStopKind.REFUSED, RejectionCode.BUDGET_SPENT)
    is_refusal = HTTPStatus.BAD_REQUEST <= status < HTTPStatus.INTERNAL_SERVER_ERROR
    detail = GatewayDetail.GATEWAY_REFUSED if is_refusal else GatewayDetail.GATEWAY_FAILED
    raise unavailable(detail)


def _is_spent_budget(error: JsonValue) -> bool:
    checked = checked_error_of(error)
    return checked is not None and checked.error_type == _BUDGET_EXCEEDED


async def _error_of(response: httpx2.Response) -> JsonValue:
    """The reply's ``error`` member, or none when the body is unreadable."""
    try:
        document = loaded_json(await read_body(response, MAX_EVENT_BYTES))
        return document["error"] if isinstance(document, dict) else None
    except (TurnStopped, *UNREADABLE_REPLY):
        return None


async def read_body(response: httpx2.Response, limit: int) -> bytes:
    body = bytearray()
    try:
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) > limit:
                raise malformed_reply()
    except httpx2.DecodingError:
        raise malformed_reply() from None
    return bytes(body)


def malformed_reply() -> TurnStopped:
    return GatewayStop(
        TurnStopKind.FAILED, FailureCode.PROVIDER_ERROR, detail=GatewayDetail.MALFORMED_REPLY
    )


def _wait_seconds(retry_after: str | None) -> int | None:
    """Delay-seconds only: an HTTP-date, a sign or a missing header gives none."""
    if retry_after is None or not retry_after.isascii() or not retry_after.isdigit():
        return None
    digits = retry_after.lstrip("0") or "0"
    if len(digits) > len(str(MAX_RETRY_AFTER_S)):
        return MAX_RETRY_AFTER_S
    return min(int(digits), MAX_RETRY_AFTER_S)


@contextlib.asynccontextmanager
async def request_line(timer: StepTimer) -> AsyncGenerator[StepTimer, None]:
    """One request's ``.ended`` line, written when the block ends and then any stop is raised.

    The caller builds ``timer`` with its event and logger. A stop inside the block is the line's
    outcome and reason; the host's close or a cancellation makes it ``cancelled``. The turn
    reports a stop itself, so a failed line is a warning.
    """
    stopped: TurnStopped | None = None
    async with timer as step:
        step.handled()
        try:
            yield step
        except TurnStopped as caught:
            _end_line_as(step, caught)
            stopped = caught
    if stopped is not None:
        raise stopped


def _end_line_as(step: StepTimer, stopped: TurnStopped) -> None:
    if stopped.kind is TurnStopKind.REFUSED:
        step.refuse(stopped.code.value)
    else:
        step.fail(stopped.detail or stopped.code.value)
