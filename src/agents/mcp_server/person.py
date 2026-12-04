"""The person front: an app's own MCP endpoint for the agent of one signed-in person.

The host registers ``McpPersonFront`` as the exact route ``MCP_ENDPOINT_PATH``, behind the
middleware that has already admitted or refused the caller, and enters ``running()`` once in its
own lifespan. This front answers no challenge. ``resolve_person`` is the one seam to that
middleware and runs first on every request: its failure, or a result that is neither a ``Principal``
nor a ``Caller``, propagates, because a front reached without the gate's admission is a host defect.
A ``Caller`` also says whether the verified token is an agent account of the realm.

A thin ASGI shell stands before the official SDK and serves revision ``2026-07-28`` only: it
refuses every request that is not explicitly that revision, because the SDK's stateless mode
still routes an absent or older version to its legacy path. No answer the front writes, refusals
included, carries the request's bearer. Rights are the route's, so ``tools/list`` offers every
tool, or with an ``OfferedTools`` port the tools the app offers that principal now. With a
``MemberResources`` port it also serves ``resources/list`` and ``resources/read`` per verified
principal, and with ``ResourceChanges`` beside it, ``subscriptions/listen``. With ``skills`` it
declares the skills extension and serves ``skills/list``, ``skills/get`` and each skill's file on
``resources/read``, port or none.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Collection, Mapping, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import partial
from http import HTTPStatus
from typing import Annotated, Any, Final, cast, get_args, get_origin

import anyio.lowlevel
from logline import StepTimer
from mcp import MCPError
from mcp.server.context import ServerRequestContext
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import (
    INTERNAL_ERROR,
    INVALID_PARAMS,
    PARSE_ERROR,
    UNSUPPORTED_PROTOCOL_VERSION,
    CallToolRequestParams,
    CallToolResult,
    DiscoverResult,
    ErrorData,
    JSONRPCError,
    ListResourcesResult,
    ListToolsResult,
    PaginatedRequestParams,
    ReadResourceRequestParams,
    ReadResourceResult,
    RequestParams,
    ResourcesCapability,
    ServerCapabilities,
    SubscriptionsListenRequestParams,
    SubscriptionsListenResult,
    Tool,
    ToolAnnotations,
    ToolsCapability,
    UnsupportedProtocolVersionErrorData,
)
from pydantic import BaseModel, JsonValue, StrictInt, TypeAdapter, ValidationError

from agents.mcp_server.asgi import (
    DISCOVER_METHOD,
    HEADER_ENCODING,
    LISTEN_METHOD,
    LOGGER_NAME,
    WITHHELD,
    HttpAnswer,
    Message,
    Receive,
    Scope,
    Send,
    field_values,
    protocol_version,
    read_body,
    request_label,
    write,
    write_stream,
)
from agents.mcp_server.call_guard import (
    Guarded,
    declares_keeping_tool,
    guard_call,
    refuse_unguardable_tools,
)
from agents.mcp_server.listen import ResourceChanges, on_subscriptions_listen
from agents.mcp_server.resources import (
    MemberResources,
    list_answer,
    listed_resources,
    read_answer,
    unknown_resource_answer,
)
from agents.mcp_server.route_call import ARGUMENTS_REFUSED_TEXT, with_relayed_call
from agents.mcp_server.skills import (
    ServedSkills,
    SkillsGetRequestParams,
    SkillsGetResult,
    SkillsListRequestParams,
    SkillsListResult,
    serve_skills,
    skill_read,
    skills_get_answer,
    skills_list_answer,
)
from agents.mcp_wire import (
    GUARDED_META_KEY,
    JSON_MEDIA_TYPE,
    PROTOCOL_VERSION,
    TOOL_FACTS_META_KEY,
    carries_signature_of,
    read_strict_json,
)
from agents.member import (
    LISTEN_BOUND_SECONDS,
    MEMBER_TOOL_ARGUMENTS,
    CallMeta,
    member_arguments,
)
from agents.skills import SKILLS_EXTENSION, SKILLS_GET_METHOD, SKILLS_LIST_METHOD, SkillFile
from agents.tools import ToolDeclaration, ToolEffect, ToolOutcome
from agents.turn import (
    TOOL_IMAGE_MEDIA_TYPE,
    JsonObject,
    Principal,
    StrictModel,
    ToolImage,
    ToolRefusal,
    UnicodeText,
    is_within_event_bound,
    written_base64,
)


@dataclass(frozen=True)
class Caller:
    """The verified caller and whether it is an agent account of the realm. An app's gate sets
    ``agent_account`` when the verified access token's ``groups`` claim holds the realm's agent
    group; only an agent account reads the party fields of a record."""

    principal: Principal
    agent_account: bool = False


type ResolvePerson = Callable[[Scope], Principal | Caller]
type OfferedTools = Callable[[Principal], Awaitable[Collection[str]]]

_LOG: Final = logging.getLogger(LOGGER_NAME)
_HANDLER_FAILED_TEXT: Final = "the tool failed"
_RESULT_TOO_LARGE_TEXT: Final = "the tool result was too large"
_UNKNOWN_TOOL_TEXT: Final = "Unknown tool"
_NOT_OFFERED_TEXT: Final = "the tool is not offered now"
_OFFER_FAILED_TEXT: Final = "the tool offer failed"
_INVALID_ARGUMENTS_TEXT: Final = "Invalid tool arguments"
_KEY_PLACEHOLDER: Final = "[key]"
_BEARER_SCHEME: Final = "bearer"
_SERVER_NAME: Final = "overnightworks-agents"
_SERVER_VERSION: Final = "1"
_INITIALIZE: Final = "initialize"
_FINAL_FRAME_SECONDS: Final = 5
_UNSUPPORTED_VERSION_TEXT: Final = "Unsupported protocol version"
_PARSE_ERROR_TEXT: Final = "Parse error"
_ECHOABLE_REQUEST_ID: Final[TypeAdapter[int | str]] = TypeAdapter(StrictInt | UnicodeText)
_TOOL_ARGUMENTS: Final[TypeAdapter[JsonObject]] = TypeAdapter(JsonObject)


@dataclass(frozen=True)
class PersonRequest:
    """What a handler knows of its request: the person, the scope to replay the call from,
    whether the caller is an agent account of the realm and, for a tool the guard concerns, the
    ``CallMeta`` the call carried once the guard passed it. The scope carries the same meta for
    a marked route (``relayed_call``)."""

    principal: Principal
    scope: Scope
    agent_account: bool = False
    call: CallMeta | None = None


type PersonToolHandler = Callable[[PersonRequest, JsonObject], Awaitable[ToolOutcome]]


@dataclass(frozen=True)
class PersonTool:
    declaration: ToolDeclaration
    handler: PersonToolHandler


_CURRENT_REQUEST: Final[ContextVar[PersonRequest]] = ContextVar("agents_person_request")


def _listed(declaration: ToolDeclaration) -> Tool:
    """The listed tool; ``readOnlyHint`` is carried only on a read-only one, and the facts only on a
    tool that declares them, else absent."""
    read_only = declaration.effect is ToolEffect.READ_ONLY
    return Tool(
        name=declaration.name,
        description=declaration.description,
        input_schema=declaration.parameters,
        annotations=ToolAnnotations(read_only_hint=True) if read_only else None,
        _meta=None
        if declaration.facts is None
        else {TOOL_FACTS_META_KEY: declaration.facts.model_dump(mode="json")},
    )


class _UnusableOfferError(Exception):
    """The app's offer is no collection of declared tool names; the message names none."""


class _WritableOutcome(StrictModel):
    """Stricter than the SDK's result model: valid Unicode text and a real boolean."""

    content: UnicodeText
    is_error: bool
    image: ToolImage | None


def _written(outcome: ToolOutcome, *, guarded: bool = False) -> CallToolResult:
    writable = _WritableOutcome.model_validate(
        {"content": outcome.content, "is_error": outcome.is_error, "image": outcome.image}
    )
    blocks: list[JsonObject] = []
    if writable.image is None or writable.content.strip():
        blocks.append({"type": "text", "text": writable.content})
    if writable.image is not None:
        data = written_base64(writable.image.content)
        blocks.append({"type": "image", "data": data, "mimeType": TOOL_IMAGE_MEDIA_TYPE})
    result: dict[str, object] = {"content": blocks, "isError": writable.is_error}
    if guarded:
        result["_meta"] = {GUARDED_META_KEY: True}
    return CallToolResult.model_validate(result)


def _refusal(scope: Scope) -> HttpAnswer | None:
    """The head check's refusal, or ``None``: any ``Origin`` and any method but POST are refused."""
    if field_values(scope, b"origin"):
        return HttpAnswer(HTTPStatus.FORBIDDEN, None, b"")
    if scope["method"] != "POST":
        return HttpAnswer(HTTPStatus.METHOD_NOT_ALLOWED, None, b"")
    return None


def _bearers_of(scope: Scope) -> list[str]:
    """Every credential the request presents under the ``bearer`` scheme, in the gate's grammar.

    Reads only; whether the request is admitted is the gate's decision, never this front's.
    """
    credentials: list[str] = []
    for value in field_values(scope, b"authorization"):
        parts = value.decode(HEADER_ENCODING).split()
        if len(parts) == 2 and parts[0].casefold() == _BEARER_SCHEME:
            credentials.append(parts[1])
    return credentials


def _request_id(document: JsonValue) -> int | str | None:
    """The id a refusal can echo; a boolean or a non-Unicode string answers as no id at all."""
    identifier = document.get("id") if isinstance(document, dict) else None
    try:
        return _ECHOABLE_REQUEST_ID.validate_python(identifier)
    except ValidationError:
        return None


def _error_answer(request_id: int | str | None, error: ErrorData) -> HttpAnswer:
    reply = JSONRPCError(jsonrpc="2.0", id=request_id, error=error)
    return HttpAnswer(
        HTTPStatus.BAD_REQUEST, JSON_MEDIA_TYPE, reply.model_dump_json(by_alias=True).encode()
    )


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
    return _error_answer(
        _request_id(document),
        ErrorData(
            code=UNSUPPORTED_PROTOCOL_VERSION,
            message=_UNSUPPORTED_VERSION_TEXT,
            data=data.model_dump(mode="json"),
        ),
    )


def _replayed(body: bytes, receive: Receive) -> Receive:
    """The body the shell already read, once, then the live channel for anything after it."""
    pending = [{"type": "http.request", "body": body, "more_body": False}]

    async def replay() -> Message:
        return pending.pop() if pending else await receive()

    return replay


def _answer_of(sent: Sequence[Message]) -> HttpAnswer:
    [start, *bodies] = sent
    content_type = next(
        (value.decode("ascii") for name, value in start["headers"] if name == b"content-type"),
        None,
    )
    body = b"".join(message.get("body", b"") for message in bodies)
    return HttpAnswer(HTTPStatus(start["status"]), content_type, body)


class McpPersonFront:
    """An ASGI 3 app that serves MCP revision 2026-07-28 to one resolved person per request."""

    def __init__(
        self,
        tools: Sequence[PersonTool],
        *,
        resolve_person: ResolvePerson,
        resources: MemberResources | None = None,
        changes: ResourceChanges | None = None,
        offered_tools: OfferedTools | None = None,
        skills: Sequence[SkillFile] = (),
    ) -> None:
        if changes is not None and resources is None:
            raise ValueError("changes need the resources port they are read from")
        if offered_tools is not None and changes is None:
            raise ValueError("offered tools need the changes that announce them")
        announces_tools = offered_tools is not None
        self._tools = {tool.declaration.name: tool for tool in tools}
        if len(self._tools) != len(tools):
            raise ValueError("a tool name is declared more than once")
        self._tool_listings = {
            name: _listed(tool.declaration) for name, tool in self._tools.items()
        }
        self._listing = ListToolsResult(tools=list(self._tool_listings.values()))
        refuse_unguardable_tools(
            [tool.declaration for tool in tools], reads_windows=resources is not None
        )
        self._demands_agent_account = declares_keeping_tool([tool.declaration for tool in tools])
        self._offered_tools = offered_tools
        self._changes = changes
        self._resources = resources
        self._resolve_person = resolve_person
        self._server = self._sdk_server(
            resources, serve_skills(skills, self._tools), announces_tools=announces_tools
        )
        self._manager: StreamableHTTPSessionManager | None = None

    def _sdk_server(
        self,
        resources: MemberResources | None,
        served_skills: ServedSkills,
        *,
        announces_tools: bool,
    ) -> Server[Any]:
        changes = self._changes
        serves_resources = resources is not None or bool(served_skills)
        server: Server[Any] = Server(
            _SERVER_NAME,
            version=_SERVER_VERSION,
            get_tool_input_schema=self._input_schema,
            on_list_tools=_raising_error_data(self._list_tools),
            on_call_tool=_raising_error_data(self._call_tool),
            on_list_resources=(
                _raising_error_data(partial(_list_resources, resources))
                if serves_resources
                else None
            ),
            on_read_resource=(
                _raising_error_data(partial(_read_resource, served_skills, resources))
                if serves_resources
                else None
            ),
            on_subscriptions_listen=(
                None
                if changes is None or resources is None
                else _raising_error_data(partial(_listen, resources, changes, announces_tools))
            ),
        )
        if served_skills:
            _add_skills(server, served_skills)
        if changes is not None:
            server.add_request_handler(
                DISCOVER_METHOD,
                RequestParams,
                partial(
                    _discover_with_listen,
                    announces_tools=announces_tools,
                    extensions=server.extensions or None,
                ),
            )
        return server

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
            await write(send, HttpAnswer(HTTPStatus.SERVICE_UNAVAILABLE, None, b""))
            return
        answered = self._resolve_person(scope)
        if self._demands_agent_account and not isinstance(answered, Caller):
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
        bearers = _bearers_of(scope)
        current = _CURRENT_REQUEST.set(PersonRequest(caller.principal, scope, caller.agent_account))
        try:
            answer, document = await self._answer(manager, scope, receive, send, bearers)
        finally:
            _CURRENT_REQUEST.reset(current)
        if answer is None:
            return
        if any(carries_signature_of(token, answer.body) for token in bearers):
            _LOG.warning("answer.withheld", extra=request_label(document, self._tools).fields())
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
            return _error_answer(None, ErrorData(code=PARSE_ERROR, message=_PARSE_ERROR_TEXT)), None
        refused = _revision_refusal(protocol_version(scope), document)
        if refused is not None:
            return refused, document
        if request_label(document, self._tools).method == LISTEN_METHOD:
            respond = partial(manager.handle_request, scope, _replayed(body, receive))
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

        await manager.handle_request(scope, _replayed(body, receive), capture)
        return _answer_of(sent), document

    def _input_schema(self, name: str) -> Mapping[str, Any] | None:
        """The SDK's header check reads the declared schema, so it never asks the offer."""
        tool = self._tools.get(name)
        return None if tool is None else tool.declaration.parameters

    async def _list_tools(
        self, _context: ServerRequestContext[Any], _params: PaginatedRequestParams | None
    ) -> ListToolsResult | ErrorData:
        await anyio.lowlevel.checkpoint()
        if self._offered_tools is None:
            return self._listing
        offer = await _offer(self._offered_tools, self._tools, "tools/list")
        if isinstance(offer, ErrorData):
            return offer
        return ListToolsResult(
            tools=[tool for name, tool in self._tool_listings.items() if name in offer],
            ttl_ms=0,
            cache_scope="private",
        )

    async def _call_tool(
        self, _context: ServerRequestContext[Any], params: CallToolRequestParams
    ) -> CallToolResult | ErrorData:
        tool = self._tools.get(params.name)
        if tool is None:
            return ErrorData(code=INVALID_PARAMS, message=_UNKNOWN_TOOL_TEXT)
        if self._offered_tools is not None:
            offer = await _offer(self._offered_tools, self._tools, "tools/call")
            if isinstance(offer, ErrorData):
                return offer
            if params.name not in offer:
                return _written(ToolOutcome(_NOT_OFFERED_TEXT, is_error=True))
        try:
            arguments = _TOOL_ARGUMENTS.validate_python(params.arguments or {})
        except ValidationError:
            return ErrorData(code=INVALID_PARAMS, message=_INVALID_ARGUMENTS_TEXT)
        return await self._called(tool, arguments, params.meta)

    async def _called(
        self, tool: PersonTool, arguments: JsonObject, meta: Mapping[str, object] | None
    ) -> CallToolResult | ErrorData:
        """The tool's result; every failure answers one fixed text and never raises into the SDK."""
        try:
            async with StepTimer("tool_call.ended", _LOG, tool_name=tool.declaration.name) as step:
                step.handled()
                request = _CURRENT_REQUEST.get()
                model = MEMBER_TOOL_ARGUMENTS.get(tool.declaration.name)
                member = None
                if model is not None:
                    try:
                        member = member_arguments(model, arguments)
                    except ValidationError as error:
                        step.refuse(ToolRefusal.TOOL_ERROR)
                        return _written(
                            ToolOutcome(_arguments_refused_text(model, error), is_error=True)
                        )
                verdict = await guard_call(
                    tool.declaration,
                    arguments,
                    member,
                    meta,
                    principal=request.principal,
                    agent_account=request.agent_account,
                    resources=self._resources,
                )
                if not isinstance(verdict, Guarded):
                    step.refuse(ToolRefusal.TOOL_ERROR)
                    return verdict if isinstance(verdict, ErrorData) else _written(verdict)
                if verdict.call is not None:
                    scope = with_relayed_call(request.scope, verdict.call)
                    request = replace(request, scope=scope, call=verdict.call)
                outcome = await tool.handler(request, arguments)
                if not is_within_event_bound(outcome.content, outcome.image):
                    step.refuse(ToolRefusal.RESULT_TOO_LARGE)
                    outcome = ToolOutcome(_RESULT_TOO_LARGE_TEXT, is_error=True)
                elif outcome.is_error:
                    step.refuse(ToolRefusal.TOOL_ERROR)
                return _written(outcome, guarded=verdict.compared)
        except Exception:  # the timer wrote the line; only the class name is ever logged
            return _written(ToolOutcome(_HANDLER_FAILED_TEXT, is_error=True))


def _models_in(annotation: object) -> tuple[type[BaseModel], ...]:
    """The models a field's annotation holds at any depth: the ones its paths continue in."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return (annotation,)
    return tuple(model for part in get_args(annotation) for model in _models_in(part))


def _key_words(annotation: object) -> frozenset[str] | None:
    """The words of the enum a field's mapping annotation keys by, at any depth; none when the
    annotation holds no mapping."""
    origin = get_origin(annotation)
    if isinstance(origin, type) and issubclass(origin, Mapping):
        key_type = get_args(annotation)[0]
        while get_origin(key_type) is Annotated:
            key_type = get_args(key_type)[0]
        return frozenset(word.value for word in cast(type[StrEnum], key_type))
    return next(
        (words for part in get_args(annotation) if (words := _key_words(part)) is not None), None
    )


def _declared_path(model: type[BaseModel], location: tuple[int | str, ...]) -> str:
    """A failing field's path in dots. A name that is no declared field, or that follows a mapping
    field, is a caller's key and reads `[key]`, never echoed, unless it is a word of the
    mapping's enum keys: a protocol word the model needs to tell which entry failed."""
    candidates = (model,)
    key_words: frozenset[str] | None = None
    parts: list[str] = []
    for step in location:
        if isinstance(step, int):
            parts.append(str(step))
            continue
        if key_words is not None and step in key_words:
            parts.append(step)
            key_words = None
            continue
        declared = (
            None
            if key_words is not None
            else next((held for held in candidates if step in held.model_fields), None)
        )
        if declared is None:
            key_words = None
            if not parts or parts[-1] != _KEY_PLACEHOLDER:
                parts.append(_KEY_PLACEHOLDER)
            continue
        parts.append(step)
        annotation = declared.model_fields[step].annotation
        key_words = _key_words(annotation)
        candidates = _models_in(annotation)
    return ".".join(parts)


def _arguments_refused_text(model: type[BaseModel], error: ValidationError) -> str:
    """Each failing path and its error type, once and sorted, never an input value.

    pydantic reports `too_short` for a list whose every item failed, because it drops the failed
    items before it counts; a `too_short` above another failure is that artefact and is left out.
    """
    reported = [(failure["loc"], failure["type"]) for failure in error.errors()]
    locations = [loc for loc, _ in reported]
    failures = {
        f"{_declared_path(model, loc)} ({kind})"
        for loc, kind in reported
        if not (kind == "too_short" and _has_failure_below(loc, locations))
    }
    return f"{ARGUMENTS_REFUSED_TEXT}: {', '.join(sorted(failures))}"


def _has_failure_below(loc: tuple[int | str, ...], locations: list[tuple[int | str, ...]]) -> bool:
    return any(other[: len(loc)] == loc and len(other) > len(loc) for other in locations)


async def _offer(
    offered_tools: OfferedTools, declared: Collection[str], method: str
) -> frozenset[str] | ErrorData:
    """The declared tool names the app offers the request's principal now, read afresh.

    Anything but a collection of declared names answers one fixed text; only the exception's
    type is logged, since the app's message may carry what it must not echo.
    """
    try:
        names = cast("object", await offered_tools(_CURRENT_REQUEST.get().principal))
        if isinstance(names, str | bytes) or not isinstance(names, Collection):
            raise _UnusableOfferError("the offer is not a collection of names")
        offer = frozenset(cast("Collection[str]", names))
        if not offer.issubset(declared):
            raise _UnusableOfferError("the offer names an undeclared tool")
    except Exception as failure:
        _LOG.error(
            "tool_offer.failed", extra={"method": method, "error_type": type(failure).__name__}
        )
        return ErrorData(code=INTERNAL_ERROR, message=_OFFER_FAILED_TEXT)
    return offer


def _raising_error_data[Context, Params, Result](
    handler: Callable[[Context, Params], Awaitable[Result | ErrorData]],
) -> Callable[[Context, Params], Awaitable[Result]]:
    """The handler as the SDK types it: the ``ErrorData`` it answers is raised, as the SDK does."""

    async def serve(context: Context, params: Params) -> Result:
        answer = await handler(context, params)
        if isinstance(answer, ErrorData):
            raise MCPError.from_error_data(answer)
        return answer

    return serve


def _add_skills(server: Server[Any], served_skills: ServedSkills) -> None:
    """Declares the skills extension and serves its two methods."""
    server.extensions[SKILLS_EXTENSION] = {}
    server.add_request_handler(
        SKILLS_LIST_METHOD,
        SkillsListRequestParams,
        _raising_error_data(partial(_list_skills, served_skills)),
    )
    server.add_request_handler(
        SKILLS_GET_METHOD,
        SkillsGetRequestParams,
        _raising_error_data(partial(_get_skill, served_skills)),
    )


async def _list_resources(
    resources: MemberResources | None,
    _context: ServerRequestContext[Any],
    _params: PaginatedRequestParams | None,
) -> ListResourcesResult | ErrorData:
    if resources is None:
        await anyio.lowlevel.checkpoint()
        return listed_resources(())
    return await list_answer(resources, _CURRENT_REQUEST.get().principal)


async def _read_resource(
    served_skills: ServedSkills,
    resources: MemberResources | None,
    _context: ServerRequestContext[Any],
    params: ReadResourceRequestParams,
) -> ReadResourceResult | ErrorData:
    skill = skill_read(served_skills, params.uri)
    if skill is not None:
        return skill
    if resources is None:
        return unknown_resource_answer()
    request = _CURRENT_REQUEST.get()
    return await read_answer(
        resources, request.principal, params.uri, agent_account=request.agent_account
    )


async def _list_skills(
    served_skills: ServedSkills,
    _context: ServerRequestContext[Any],
    _params: SkillsListRequestParams,
) -> SkillsListResult:
    await anyio.lowlevel.checkpoint()
    return skills_list_answer(served_skills)


async def _get_skill(
    served_skills: ServedSkills,
    _context: ServerRequestContext[Any],
    params: SkillsGetRequestParams,
) -> SkillsGetResult | ErrorData:
    await anyio.lowlevel.checkpoint()
    return skills_get_answer(served_skills, params.uri)


async def _listen(
    resources: MemberResources,
    changes: ResourceChanges,
    announces_tools: bool,
    context: ServerRequestContext[Any],
    params: SubscriptionsListenRequestParams,
) -> SubscriptionsListenResult | ErrorData:
    principal = _CURRENT_REQUEST.get().principal
    return await on_subscriptions_listen(
        resources, changes, principal, context, params, announces_tools=announces_tools
    )


async def _discover_with_listen(
    _context: ServerRequestContext[Any],
    _params: RequestParams | None,
    *,
    announces_tools: bool,
    extensions: dict[str, dict[str, Any]] | None,
) -> DiscoverResult:
    """The SDK says every ``listChanged`` is true once listen is served; this front says so of the
    tool list alone, and only when it announces its offer."""
    await anyio.lowlevel.checkpoint()
    return DiscoverResult(
        supported_versions=[PROTOCOL_VERSION],
        capabilities=ServerCapabilities(
            tools=ToolsCapability(list_changed=announces_tools),
            resources=ResourcesCapability(subscribe=True, list_changed=False),
            extensions=extensions,
        ),
    )
