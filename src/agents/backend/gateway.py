"""The gateway as a backend: one streamed completion per round of a turn, or one picture.

A turn runs under one deadline.

The app's key never leaves the gateway path: it is read per turn, sent as the bearer and written
to no exception or log record. The path is this module, ``gateway_transport``, ``gateway_round``,
``gateway_request`` and ``tool_result``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator, Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from types import TracebackType
from typing import Final, final

import httpx2
from logline import StepTimer

from agents.agent_file import TurnRequest
from agents.backend import (
    HeldAgentBackend,
    TurnEvent,
    TurnPerson,
    TurnStopKind,
    TurnStopped,
)
from agents.backend.gateway_request import (
    bounded,
    opening_messages,
    picture_body,
    request_body,
    round_messages,
)
from agents.backend.gateway_round import JudgedRound, streamed_round
from agents.backend.gateway_transport import (
    UNREADABLE_REPLY,
    GatewayDetail,
    GatewayStop,
    before,
    gateway_client,
    limit_exceeded,
    malformed_reply,
    opened,
    read_body,
    read_key,
    refuse_after,
    request_line,
)
from agents.backend.model_prices import ModelPricesError, model_prices_in
from agents.backend.tool_result import RequestedCall, ServedCall, serve
from agents.config import AgentConfig
from agents.tools import (
    HandTool,
    ToolDeclaration,
)
from agents.turn import (
    MAX_EVENT_BYTES,
    MAX_RUN_FILES_BYTES,
    ModelPrices,
    RejectionCode,
    RoundCall,
    RoundUsage,
    RunFile,
    ToolRound,
    TurnUsage,
    base64_length,
    loaded_json,
    person_fingerprint,
)
from agents.turn_events import (
    AssistantTextEvent,
    FinalEvent,
    ToolCallEvent,
    ToolResultEvent,
)

__all__ = ["GatewayBackend", "GatewayDetail"]

_LOGGER: Final = logging.getLogger(__name__)
_COMPLETIONS_PATH: Final = "/v1/chat/completions"
_PICTURES_PATH: Final = "/v1/images/generations"
_MODEL_INFO_PATH: Final = "/v1/model/info"
_PICTURE_REQUEST_EVENT: Final = "picture_request.ended"
_MODEL_PRICES_REQUEST_EVENT: Final = "model_prices_request.ended"
_MODEL_PRICES_SECONDS: Final = 30
_MAX_MODEL_INFO_BYTES: Final = 4 * 1024 * 1024
_PICTURE_FILE_NAME: Final = "picture"
_MAX_PICTURE_BODY_BYTES: Final = base64_length(MAX_RUN_FILES_BYTES) + MAX_EVENT_BYTES
_NOT_RUN_CONTENT: Final = "not run: one call per reply"


@final
class GatewayBackend(HeldAgentBackend):
    """Runs a text turn with the app's ``HandTool``s, or a picture agent's turn, on the gateway.

    A tool name given twice raises ``ValueError`` at construction; a selected tool with no handler,
    or whose request declaration differs from its ``HandTool``'s, raises it at ``run``, before any
    request. ``now`` dates each round's start: it returns an aware time, by default the system's
    UTC time.

    The backend owns one pooled ``httpx2`` client, built on its first request and reused across
    rounds, pictures and turns, so a later request skips the TCP and TLS handshake; the client's
    policy is ``agents.http_client``'s. A pooled connection the gateway closed while idle is
    dropped before reuse and a fresh one serves the turn; the client adds no retry, so a close
    that lands between that check and the write fails the turn as
    ``provider_unavailable: connection_failed``. The host closes the backend it composed:
    ``async with GatewayBackend(...)`` or ``await backend.aclose()``; a ``run`` or a round after
    that raises ``RuntimeError``. The pooled client belongs to the event loop of its first
    request, so a host drives one backend from one loop.

    Admission runs in order before any request: a ``person.role`` outside ``request.roles`` is
    ``refused: forbidden``; ``person.groups()`` runs once, and a refusal it raises reaches the app
    unchanged; an ``api_group`` the person lacks is ``refused: not_enabled``. A picture request
    decides through the same rule. The key is read per turn after admission, so ``admission``
    itself opens no connection, reads no key file and writes no log line.

    The key is one printable ASCII line of at most 1024 bytes, opaque whatever its prefix; any
    other content is ``failed: provider_unavailable``. No log record holds it. However the turn
    stops, the key and the reply's text are in none of the frames the gateway path leaves in the
    ``TurnStopped``'s traceback: a stop the gateway path raises leaves ``run`` as a fresh exception
    raised from a frame holding neither, with no underlying error in its ``__context__`` or
    ``__cause__``; a stop the host raises, from a handler or the groups lookup, stays the same
    exception, with the gateway path's frames (which hold the model's arguments too) cut.

    ``request.max_duration_seconds`` is one deadline around the whole turn, every round and
    handler included; past it the turn ``failed: limit_exceeded`` and a running handler is
    cancelled. A stream that stalls ends at the deadline, and an app that pulls the next event
    after it gets ``failed: limit_exceeded`` with no further read.

    The tool loop runs in the client, over streamed rounds read whole; ``tool_result`` and
    ``gateway_round`` own what a round and a call may do. For each call, in order, the turn yields
    ``ToolCallEvent``, awaits ``handler(principal, arguments)`` and yields ``ToolResultEvent``;
    a call, or the next request, that the deadline has already passed is not started. Task
    cancellation reaches the caller unchanged and no later round runs; a call that started may
    have written, and a cancelled ``asyncio.to_thread`` write may still finish, so nothing implies
    it was undone. A blocking tool stays the app's: its handler uses ``asyncio.to_thread``.
    A round whose served calls would take the turn past ``max_tool_calls`` ends
    ``failed: limit_exceeded`` before any handler of it runs.

    With ``one_call_per_reply`` on, a reply that carries several calls keeps all of them in its
    message and serves only the first. Each other call gets the error result
    ``not run: one call per reply`` in the model's messages only, after the served call's result
    and in reply order; the host sees no event for it and it does not count against
    ``max_tool_calls``. The backend alone holds the rule: the body never asks the provider for it.

    A tool answer can end the turn after its round, so the backend sends no further model request
    yet keeps the turn answered, with the usage of the requests it made. The turn ends so exactly
    when every call of the round ran, no answer of the round is an error and the round's last
    answer has ``ToolOutcome.ends_turn`` true; an earlier answer's flag ends nothing, and the
    ``loads`` of an answer that ends the turn take no effect. The turn then ends with one
    ``FinalEvent`` straight after the round's last ``ToolResultEvent``: ``text`` and ``files``
    empty, ``rounds`` one ``RoundUsage`` per request made and ``usage`` their sum. The round's
    text came as ``AssistantTextEvent`` pieces before its calls and belongs to the round.

    A picture request (``picture_size``) runs after the same admission and under the same
    deadline, as one ``POST /v1/images/generations`` with a text turn's headers, client and request
    bound. The reply holds exactly one ``data`` entry with ``b64_json`` of at most
    ``MAX_RUN_FILES_BYTES`` once decoded; a non-null ``url`` is refused and never fetched. The
    turn ends with ``FinalEvent(text="", files=(RunFile(name="picture", ...),))`` and no
    ``AssistantTextEvent``. No media type travels, so the app sniffs the bytes. A reply failing
    these rules is ``failed: provider_error``; 429, another status, a connection or read failure
    and the deadline end as for a text turn, with the line ``picture_request.ended``. A vendor's
    moderation refusal is a 400 and so reads as ``provider_unavailable``. Closing the stream
    cancels the HTTP call, and the vendor may still bill it. Which sizes exist is the gateway's:
    the client checks the size's shape only.

    An agent's model is the file's, or ``agent.request(messages, model=name)``; the gateway may
    later withdraw a stored name, and that turn ends ``failed: provider_unavailable`` with no
    fallback to the file's model.
    """

    def __init__(
        self,
        config: AgentConfig,
        *,
        tools: Iterable[HandTool] = (),
        transport: httpx2.AsyncBaseTransport | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._config = config
        self._now = _utc_now if now is None else now
        self._transport = transport
        self._pooled: httpx2.AsyncClient | None = None
        self._closed = False
        self._tools: dict[str, HandTool] = {}
        for tool in tools:
            if tool.declaration.name in self._tools:
                raise ValueError(f"tool {tool.declaration.name!r} is given twice")
            self._tools[tool.declaration.name] = tool

    async def __aenter__(self) -> GatewayBackend:
        return self

    async def __aexit__(
        self,
        error_type: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the pooled connections; a ``run`` or a round after this raises ``RuntimeError``.

        The pooled client is bound to the event loop of its first request: drive one backend
        from one loop.
        """
        self._closed = True
        if self._pooled is not None:
            pooled, self._pooled = self._pooled, None
            await pooled.aclose()

    async def run(
        self, request: TurnRequest, person: TurnPerson
    ) -> AsyncGenerator[TurnEvent, None]:
        """The turn's events; a stop leaves this frame holding neither the key nor a reply.

        A stop the gateway path raised is replaced by a plain one, with nothing of the frames or
        errors it passed through; a stop the host raised is the same exception, its traceback
        cut of the gateway path's frames, which hold the key, the reply and the call arguments.
        """
        self._refuse_when_closed()
        try:
            async with contextlib.aclosing(self._turn(request, person)) as events:
                async for event in events:
                    try:
                        yield event
                    finally:
                        # The next pull or the host's close can stop the turn; this frame then
                        # holds no text piece.
                        del event
        except GatewayStop as stopped:
            closed = _plain(stopped)
        except TurnStopped as stopped:
            raise stopped.with_traceback(_beyond_the_gateway_path(stopped.__traceback__))
        else:
            return
        raise closed

    async def model_prices(self, model: str) -> ModelPrices:
        """The window and the prices per token of ``model``: one ``GET`` of the model list.

        No query, no person and no budget, under a deadline of 30 seconds, and it writes one
        ``model_prices_request.ended`` line as a request of a turn does.

        An answer with no one price record for it raises ``ModelPricesError``, any other failure
        ``TurnStopped``, as for a turn; after ``aclose`` it raises ``RuntimeError``.
        """
        self._refuse_when_closed()
        try:
            return await self._read_prices(model)
        except GatewayStop as stopped:
            closed: Exception = _plain(stopped)
        except ModelPricesError as error:
            closed = error.with_traceback(None)
        raise closed

    async def _read_prices(self, model: str) -> ModelPrices:
        deadline = asyncio.get_running_loop().time() + _MODEL_PRICES_SECONDS
        key = read_key(self._config.gateway.key_file)
        async with request_line(StepTimer(_MODEL_PRICES_REQUEST_EVENT, _LOGGER)) as step:
            answer = await before(deadline, self._priced(model, key, step))
        if isinstance(answer, ModelPricesError):
            raise answer
        return answer

    async def _priced(
        self, model: str, key: str, step: StepTimer
    ) -> ModelPrices | ModelPricesError:
        async with opened(self._pooled_client(), _MODEL_INFO_PATH, key, step) as response:
            body = await read_body(response, _MAX_MODEL_INFO_BYTES)
        try:
            return model_prices_in(loaded_json(body), model)
        except ModelPricesError as error:
            return error
        except UNREADABLE_REPLY:
            raise malformed_reply() from None

    async def _turn(
        self, request: TurnRequest, person: TurnPerson
    ) -> AsyncGenerator[TurnEvent, None]:
        request = TurnRequest.model_validate(request)
        tools = self._declared_tools(request)
        if person.role not in request.roles:
            raise GatewayStop(TurnStopKind.REFUSED, RejectionCode.FORBIDDEN)
        deadline = asyncio.get_running_loop().time() + request.max_duration_seconds
        if request.picture_size is not None:
            yield await self._picture(request, request.picture_size, person, deadline)
            return
        progress = _Progress(
            request.max_tool_calls or 0,
            call_ids={call.call_id for each in request.turn.rounds for call in each.calls},
        )
        key = await before(deadline, self._authorise(person))
        offered, loadable = frozenset(tools), request.deferred_tools
        messages = opening_messages(request)
        user = person_fingerprint(person.principal)
        rounds: list[RoundUsage] = []
        while True:
            refuse_after(deadline)
            body = bounded(request_body(request, messages, user), limit_exceeded)
            open_request = partial(self._post, _COMPLETIONS_PATH, body, key)
            started_at = self._now()
            streamed = streamed_round(
                open_request, offered, progress.call_ids, deadline, request.one_call_per_reply
            )
            async with contextlib.aclosing(streamed) as parts:
                while isinstance(part := await anext(parts), str):
                    yield AssistantTextEvent(text=part)
                reply = part
            rounds.append(RoundUsage(started_at=started_at, usage=reply.usage))
            if not reply.calls:
                yield FinalEvent(
                    text=reply.text,
                    usage=_summed(rounds),
                    rounds=tuple(rounds),
                )
                return
            progress.admit(reply.calls, reply.served)
            served: list[ServedCall] = []
            for call in reply.served:
                yield ToolCallEvent(tool_use_id=call.id, name=call.name, input=call.arguments)
                refuse_after(deadline)
                handler = self._tools[call.name].handler
                answered = await before(deadline, serve(handler, person, call, loadable))
                served.append(answered)
                yield answered.result
            if _ends_the_turn(reply, served):
                yield FinalEvent(text="", usage=_summed(rounds), rounds=tuple(rounds))
                return
            results = [answered.result for answered in served]
            messages += round_messages(_tool_round(reply, results))

    def _declared_tools(self, request: TurnRequest) -> dict[str, ToolDeclaration]:
        tools = {declaration.name: declaration for declaration in request.tools}
        for name, declaration in tools.items():
            if name not in self._tools:
                raise ValueError(f"tool {name!r} has no handler")
            if self._tools[name].declaration != declaration:
                raise ValueError(f"tool {name!r} is declared differently than its handler")
        return tools

    async def admission(self, person: TurnPerson) -> RejectionCode | None:
        """``None`` when a turn of ``person`` passes the group check, else ``NOT_ENABLED``.

        It awaits ``person.groups()`` once and an error that raises passes through unchanged.
        """
        if self._config.api_group in await person.groups():
            return None
        return RejectionCode.NOT_ENABLED

    async def _authorise(self, person: TurnPerson) -> str:
        refusal = await self.admission(person)
        if refusal is not None:
            raise GatewayStop(TurnStopKind.REFUSED, refusal)
        return read_key(self._config.gateway.key_file)

    async def _picture(
        self, request: TurnRequest, size: str, person: TurnPerson, deadline: float
    ) -> FinalEvent:
        key = await before(deadline, self._authorise(person))
        refuse_after(deadline)
        body = bounded(
            picture_body(request, size, person_fingerprint(person.principal)), limit_exceeded
        )
        async with request_line(StepTimer(_PICTURE_REQUEST_EVENT, _LOGGER)) as step:
            file = await before(deadline, self._generated(body, key, step))
        return FinalEvent(text="", files=(file,))

    async def _generated(self, body: str, key: str, step: StepTimer) -> RunFile:
        async with self._post(_PICTURES_PATH, body, key, step) as response:
            return await _picture_of(response)

    def _post(
        self, path: str, body: str, key: str, step: StepTimer
    ) -> contextlib.AbstractAsyncContextManager[httpx2.Response]:
        return opened(self._pooled_client(), path, key, step, content=body)

    def _refuse_when_closed(self) -> None:
        if self._closed:
            raise RuntimeError("the gateway backend is closed")

    def _pooled_client(self) -> httpx2.AsyncClient:
        self._refuse_when_closed()
        if self._pooled is None:
            self._pooled = gateway_client(self._config.gateway, self._transport)
        return self._pooled


@dataclass
class _Progress:
    """What a turn has done so far, for the bounds on it."""

    max_tool_calls: int
    calls: int = 0
    call_ids: set[str] = field(default_factory=set[str])

    def admit(self, calls: tuple[RequestedCall, ...], served: tuple[RequestedCall, ...]) -> None:
        if self.calls + len(served) > self.max_tool_calls:
            raise limit_exceeded()
        self.calls += len(served)
        self.call_ids |= {call.id for call in calls}


def _not_run(call: RequestedCall) -> ToolResultEvent:
    return ToolResultEvent(tool_use_id=call.id, content=_NOT_RUN_CONTENT, is_error=True)


def _ends_the_turn(reply: JudgedRound, served: list[ServedCall]) -> bool:
    """Whether the round is the turn's last: every call ran, no answer is an error and the last
    answer asks for the end. An earlier answer's ask ends nothing."""
    return (
        len(served) == len(reply.calls)
        and not any(answered.result.is_error for answered in served)
        and served[-1].ends_turn
    )


def _tool_round(reply: JudgedRound, results: list[ToolResultEvent]) -> ToolRound:
    """The round whole: each call with the answer the model is shown, the not run ones included."""
    answers = [*results, *(_not_run(call) for call in reply.calls[len(reply.served) :])]
    return ToolRound(
        text=reply.text or None,
        calls=tuple(
            RoundCall(
                call_id=call.id,
                tool=call.name,
                arguments=call.arguments_text,
                result=answer.content,
                is_error=answer.is_error,
                image=answer.image,
                loads=answer.loads,
            )
            for call, answer in zip(reply.calls, answers, strict=True)
        ),
    )


def _summed(rounds: list[RoundUsage]) -> TurnUsage | None:
    """The turn's usage: its rounds' summed, or ``None`` when any round has none."""
    total: TurnUsage | None = None
    for each in rounds:
        if each.usage is None:
            return None
        total = each.usage if total is None else total + each.usage
    return total


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _plain(stopped: TurnStopped) -> TurnStopped:
    return TurnStopped(
        stopped.kind,
        stopped.code,
        retry_after_s=stopped.retry_after_s,
        detail=stopped.detail,
    )


def _beyond_the_gateway_path(trace: TracebackType | None) -> TracebackType | None:
    """The traceback without the gateway path's frames: they hold the key, the reply and the calls.

    The path is this module, ``gateway_transport``, ``gateway_round``, ``gateway_request`` and
    ``tool_result``, whose ``serve`` frame holds the call's arguments.
    """
    path = (
        globals(),
        before.__globals__,
        streamed_round.__globals__,
        bounded.__globals__,
        serve.__globals__,
    )
    kept: TracebackType | None = None
    outside: list[TracebackType] = []
    while trace is not None:
        if all(trace.tb_frame.f_globals is not owned for owned in path):
            outside.append(trace)
        trace = trace.tb_next
    for entry in reversed(outside):
        kept = TracebackType(kept, entry.tb_frame, entry.tb_lasti, entry.tb_lineno)
    return kept


async def _picture_of(response: httpx2.Response) -> RunFile:
    """Exactly one entry: a canonical, non-empty ``b64_json`` picture within its bound; no URL."""
    body = await read_body(response, _MAX_PICTURE_BODY_BYTES)
    try:
        document = loaded_json(body)
        entries = document["data"] if isinstance(document, dict) else None
        if not isinstance(entries, list) or len(entries) != 1:
            raise malformed_reply()
        entry = entries[0]
        if not isinstance(entry, dict) or entry.get("url") is not None:
            raise malformed_reply()
        file = RunFile.model_validate(
            {"name": _PICTURE_FILE_NAME, "content": entry["b64_json"]}, strict=True
        )
    except UNREADABLE_REPLY:
        raise malformed_reply() from None
    if not file.content or len(file.content) > MAX_RUN_FILES_BYTES:
        raise malformed_reply()
    return file
