"""The person front: an app's own MCP endpoint for the agent of one signed-in person.

The host registers ``McpPersonFront`` as the exact route ``MCP_ENDPOINT_PATH``, behind the
middleware that has already admitted or refused the caller, and enters ``running()`` once in its
own lifespan. This front answers no challenge. ``resolve_person`` is the one seam to that
middleware and runs first on every request: its failure, or a result that is neither a ``Principal``
nor a ``Caller``, propagates, because a front reached without the gate's admission is a host defect.
A ``Caller`` also says whether the verified token is an agent account of the realm.
The one async step is the host's optional ``admitted`` hook, awaited with the ``Caller`` and the
scope once the request passed the front's own refusals and before anything is dispatched; a
``PlaceStoreError`` from it answers an empty 503.

A thin ASGI shell stands before the official SDK and serves revision ``2026-07-28`` only: it
refuses every request that is not explicitly that revision, because the SDK's stateless mode
still routes an absent or older version to its legacy path. No answer the front writes, refusals
included, carries the request's bearer. Rights are the route's, so ``tools/list`` offers every
tool, or with an ``OfferedTools`` port the tools the app offers that caller now. With a
``MemberResources`` port it also serves ``resources/list`` and ``resources/read`` per verified
caller, and with ``ResourceChanges`` beside it, ``subscriptions/listen``. With ``skills`` it
declares the skills extension and serves ``skills/list``, ``skills/get`` and each skill's file on
``resources/read``, port or none.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from functools import partial
from http import HTTPStatus
from typing import Final

import anyio.lowlevel
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import (
    PARSE_ERROR,
    UNSUPPORTED_PROTOCOL_VERSION,
    ErrorData,
    UnsupportedProtocolVersionErrorData,
)
from pydantic import JsonValue

from agents.mcp_server.asgi import (
    LISTEN_METHOD,
    UNAVAILABLE,
    WITHHELD,
    HttpAnswer,
    answer_of,
    bearers_of,
    error_answer,
    field_values,
    protocol_version,
    read_body,
    replayed,
    request_id,
    request_label,
    write,
    write_stream,
)
from agents.mcp_server.listen import ResourceChanges
from agents.mcp_server.logger_name import LOGGER_NAME
from agents.mcp_server.person_request import (
    AdmittedCall,
    Caller,
    OfferedTools,
    PersonRequest,
    PersonTool,
    ResolvePerson,
    answering,
    current_caller,
)
from agents.mcp_server.place_store import PlaceStoreError
from agents.mcp_server.resources import MemberResources
from agents.mcp_server.sdk_server import sdk_server
from agents.mcp_server.skills import serve_skills
from agents.mcp_server.tool_calls import ServedTools
from agents.mcp_wire import (
    PROTOCOL_VERSION,
    Message,
    Receive,
    Scope,
    Send,
    carries_signature_of,
    read_strict_json,
)
from agents.member import LISTEN_BOUND_SECONDS
from agents.skills import SkillFile
from agents.turn import Principal

_LOG: Final = logging.getLogger(LOGGER_NAME)
_INITIALIZE: Final = "initialize"
_FINAL_FRAME_SECONDS: Final = 5
_UNSUPPORTED_VERSION_TEXT: Final = "Unsupported protocol version"
_PARSE_ERROR_TEXT: Final = "Parse error"


def _refusal(scope: Scope) -> HttpAnswer | None:
    """The head check's refusal, or ``None``: any ``Origin`` and any method but POST are refused."""
    if field_values(scope, b"origin"):
        return HttpAnswer(HTTPStatus.FORBIDDEN, None, b"")
    if scope["method"] != "POST":
        return HttpAnswer(HTTPStatus.METHOD_NOT_ALLOWED, None, b"")
    return None


def _revision_refusal(requested: str | None, document: JsonValue) -> HttpAnswer | None:
    """The refusal of a request outside the served revision, or ``None``.

    ``initialize`` belongs to the handshake a modern server never holds, so it is refused even
    at the served version.
    """
    method = document.get("method") if isinstance(document, dict) else None
    if requested == PROTOCOL_VERSION and method != _INITIALIZE:
        return None
    data = UnsupportedProtocolVersionErrorData(
        supported=[PROTOCOL_VERSION], requested=requested or ""
    )
    return error_answer(
        request_id(document),
        ErrorData(
            code=UNSUPPORTED_PROTOCOL_VERSION,
            message=_UNSUPPORTED_VERSION_TEXT,
            data=data.model_dump(mode="json"),
        ),
    )


class McpPersonFront:
    """An ASGI 3 app that serves MCP revision 2026-07-28 to one resolved person per request.

    It serves nothing older: there is no ``initialize`` handshake and no legacy path.
    ``server/discover``, ``tools/list`` and ``tools/call`` are POST only and answered in
    ``application/json``. The host registers the front as the exact route ``MCP_ENDPOINT_PATH``
    (``agents.mcp_wire``), never as a ``Mount``, which redirects ``/mcp`` to ``/mcp/``, and enters
    ``running()`` once in its own lifespan. The front runs on ``asyncio``: the allowance timer of a
    listen uses the running loop, which ``anyio`` alone does not offer.

    ``resolve_person`` is the front's one seam to the host's authentication, so the client imports
    no authentication library, and runs first on every request, before the body is read. A bare
    ``Principal`` is a caller that is no agent account. A result that is neither a ``Principal``
    nor a ``Caller``, or a ``Caller`` whose ``agent_account`` is no bool, raises ``TypeError``.

    ``admitted`` is the async step the synchronous resolver cannot take, such as an app renewing
    the member's lease. The front awaits it once for each request it dispatches, after its own
    refusals (see ``agents.mcp_server.asgi``) and before anything is dispatched, so it runs for a
    tool call, a listing, a read and the opening of a listen, and for a request the SDK then
    refuses. It never runs while the front is dead, when ``resolve_person`` fails or outside
    ``running()``. A ``PlaceStoreError`` from it answers an empty 503 and dispatches nothing, a
    listen included; any other exception propagates to the host, as a resolver failure does, and
    the front writes no line for either.

    Skills, resources and subscriptions are the ``skills``, ``resources`` and ``changes``
    arguments; ``agents.mcp_server.skills`` describes what a front with skills serves.
    ``resources`` is one ``MemberResources`` port and ``changes`` one ``ResourceChanges``, which
    needs ``resources``; ``offered_tools`` needs ``changes``; construction raises ``ValueError``
    otherwise. ``server/discover`` advertises ``resources`` with the port, ``resources.subscribe``
    true with ``changes`` and ``tools.listChanged`` true only with ``offered_tools``;
    ``resources.listChanged`` is always false, and no front honors ``promptsListChanged`` or
    ``resourcesListChanged``.

    ``offered_tools`` names the declared tools a caller may use now. The front reads it once per
    ``tools/list`` and once per ``tools/call`` of a declared tool, never caches it and passes it no
    request argument, so it is cheap. ``tools/list`` answers the offered tools in declaration order
    with ``ttlMs: 0`` and ``cacheScope: "private"``. A call to a declared tool outside the offer
    runs nothing and answers a failed result with the one text ``the tool is not offered now``; a
    name never declared stays ``-32602``. A port that raises, names an undeclared tool or answers
    no collection of names (a bare text is none) answers ``-32603`` with one fixed text and logs
    only the exception's type. Repeated ``tools_changed`` calls before a notice is handed to a
    stream arrive once, and a change after that handoff may send one more notice. The offer is not
    a right: the marks and the host's gate stay the boundary.
    """

    def __init__(
        self,
        tools: Sequence[PersonTool],
        *,
        resolve_person: ResolvePerson,
        resources: MemberResources | None = None,
        changes: ResourceChanges | None = None,
        offered_tools: OfferedTools | None = None,
        skills: Sequence[SkillFile] = (),
        admitted: AdmittedCall | None = None,
    ) -> None:
        if changes is not None and resources is None:
            raise ValueError("changes need the resources port they are read from")
        if offered_tools is not None and changes is None:
            raise ValueError("offered tools need the changes that announce them")
        self._served = ServedTools(tools, offered_tools=offered_tools, resources=resources)
        self._changes = changes
        self._resolve_person = resolve_person
        self._admitted = admitted
        self._server = sdk_server(
            self._served,
            resources,
            serve_skills(skills, self._served.by_name),
            changes,
            announces_tools=offered_tools is not None,
        )
        self._manager: StreamableHTTPSessionManager | None = None

    @asynccontextmanager
    async def running(self) -> AsyncGenerator[None, None]:
        """The SDK's manager for the host's lifespan; a request outside it fails loud.

        With ``ResourceChanges`` it yields at the first confirmed subscription of the place store
        and raises ``PlaceStoreError`` if that fails first. A subscription that fails later, or
        a lapse service that ends unexpectedly, leaves it entered: the front logs the cause, ends
        its open listens and answers every request with 503 until the pod restarts.
        """
        if self._manager is not None:
            raise RuntimeError("the person front is already running")
        manager = StreamableHTTPSessionManager(
            self._server,
            json_response=True,
            stateless=True,
            security_settings=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )
        async with AsyncExitStack() as stack:
            if self._changes is not None:
                await stack.enter_async_context(self._changes.following())
            await stack.enter_async_context(manager.run())
            self._manager = manager
            try:
                yield
            finally:
                self._manager = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self._changes is not None and self._changes.dead:
            await write(send, UNAVAILABLE)
            return
        answered = self._resolve_person(scope)
        if self._served.demands_agent_account and not isinstance(answered, Caller):
            raise TypeError(
                "a front with a keeping tool needs a Caller that says its agent account"
            )
        caller = answered if isinstance(answered, Caller) else Caller(answered)
        # A host without a type checker can return anything from its callback.
        if not isinstance(caller.principal, Principal):  # pyright: ignore[reportUnnecessaryIsInstance]
            raise TypeError(
                f"resolve_person returned {type(caller.principal).__name__}, not a Principal"
            )
        if not isinstance(caller.agent_account, bool):  # pyright: ignore[reportUnnecessaryIsInstance]
            raise TypeError(
                f"resolve_person returned agent_account {caller.agent_account!r}, not a bool"
            )
        manager = self._manager
        if manager is None:
            raise RuntimeError("the person front is not running: enter running() in the lifespan")
        bearers = bearers_of(scope)
        with answering(PersonRequest(caller, scope)):
            answer, document = await self._answer(manager, scope, receive, send, bearers)
        if answer is None:
            return
        if any(carries_signature_of(token, answer.body) for token in bearers):
            _LOG.warning(
                "answer.withheld", extra=request_label(document, self._served.by_name).fields()
            )
            answer = WITHHELD
        await write(send, answer)

    async def _answer(
        self,
        manager: StreamableHTTPSessionManager,
        scope: Scope,
        receive: Receive,
        send: Send,
        bearers: Sequence[str],
    ) -> tuple[HttpAnswer | None, JsonValue]:
        """The answer, ``None`` once a stream wrote its own, and the request document it answers.

        The document is ``None`` when none was read.
        """
        refusal = _refusal(scope)
        if refusal is not None:
            return refusal, None
        body = await read_body(receive)
        if body is None:
            return HttpAnswer(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, None, b""), None
        try:
            document = read_strict_json(body)
        except ValueError:
            return error_answer(None, ErrorData(code=PARSE_ERROR, message=_PARSE_ERROR_TEXT)), None
        refused = _revision_refusal(protocol_version(scope), document)
        if refused is not None:
            return refused, document
        if self._admitted is not None:
            try:
                await self._admitted(current_caller(), scope)
            except PlaceStoreError:
                return UNAVAILABLE, document
        if request_label(document, self._served.by_name).method == LISTEN_METHOD:
            respond = partial(manager.handle_request, scope, replayed(body, receive))
            cut = await write_stream(
                respond, send, bearers, seconds=LISTEN_BOUND_SECONDS + _FINAL_FRAME_SECONDS
            )
            if cut:
                _LOG.warning("listen_stream.cut")
            return None, document
        sent: list[Message] = []

        async def capture(message: Message) -> None:
            sent.append(message)
            await anyio.lowlevel.checkpoint()

        await manager.handle_request(scope, replayed(body, receive), capture)
        return answer_of(sent), document
