"""A runner's session against an app's member endpoint: one SDK session over the shared HTTP policy.

The session writes no log line, decides nothing and holds no deployment fact: the URL, the bearer
and the transport come from the host, and it reports an argument it leaves out through the host's
callback. Every call that fails raises a ``CallFailure`` of ``agents.member_outcomes``, which also
says what else leaves a session.

The HTTP policy is ``agents.http_client``'s. The client keeps no cookie, so an app's member half
must not rely on the sticky cookie of a router in front of several pods: each request may reach
another pod. The trace headers of the caller's trace travel with every request.

A call with ``meta=`` is a relayed call and answers as ``agents.mcp_client.results.Relayed``
says; one without answers as it always did and hands the app's handler no call.

``stream_seconds`` is the read time of one HTTP answer: it bounds idle time, not a whole call, so
a caller that wants a total bound wraps the call. ``listen`` is the exception, whose
``stream_seconds`` is a total deadline that cuts a stream even while it wakes. ``stream_timeout``
makes that deadline: it takes the seconds and returns an async context manager with ``expired()``,
so a host's fake clock can own it in tests; the socket's read time stays a real-time backstop
against a silent peer, whatever the host's clock says.

No bearer is in any representation, message or log line of the client. The HTTP library's own
trace of response headers shows what an app echoes, and an app that echoes the bearer into a 200
body that is no JSON-RPC finds it in the SDK's ``mcp.client.streamable_http`` ERROR record, which
quotes a short body whole and cuts a long one in the middle, and in the answer's exception chain,
in the suppressed ``__context__`` and not in the default traceback. On a 3xx the SDK writes one
ERROR line, ``Unexpected content type: ``, with no information of the app; the client leaves it,
since silencing it would change a host's logger levels, which a library never touches.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Coroutine
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from typing import Final, Literal, Protocol, overload, override

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.client.subscriptions import (
    ResourceUpdated,
    Subscription,
    SubscriptionLost,
    ToolsListChanged,
)
from mcp.client.subscriptions import listen as subscribe
from mcp.shared.exceptions import MCPError
from mcp_types import (
    INVALID_PARAMS,
    CallToolResult,
    InputRequiredResult,
    ReadResourceResult,
    Request,
    RequestParams,
    TextResourceContents,
)
from pydantic import SecretStr, ValidationError

from agents.http_client import policy_client
from agents.mcp_client.arguments import (
    ACCEPT_OPTIONAL,
    DECISION_OPTIONAL,
    SPEAK_OPTIONAL,
    TURN_STATE_OPTIONAL,
    declares,
    split_undeclared,
)
from agents.mcp_client.exchange import CALL_ANSWER, BearerAuth, CallAnswer
from agents.mcp_client.fold import (
    CALL_ERRORS,
    InvalidToolResult,
    failure_of,
    raise_folded,
    task_is_being_cancelled,
)
from agents.mcp_client.member_session import (
    AppDiscovery,
    MemberSession,
    MemberWake,
    ResourceWake,
    ToolsWake,
)
from agents.mcp_client.results import (
    Relayed,
    accept_refusal_of,
    answer_to,
    call_meta_in_request,
    continue_speaking_answer_of,
    declaration_of,
    decline_refusal_of,
    naming_hold,
    outcome_of,
    record_of,
    refusal_in,
    speak_answer_of,
    text_of,
)
from agents.member import (
    ACCEPT_INVITATION_TOOL,
    CONTINUE_SPEAKING_TOOL,
    DECLINE_INVITATION_TOOL,
    LISTEN_BOUND_SECONDS,
    SET_TURN_STATE_TOOL,
    SPEAK_TOOL,
    STANDING_URI,
    STOP_SPEAKING_TOOL,
    AcceptInvitationArguments,
    AcceptInvitationRefusal,
    CallMeta,
    ContinueSpeakingRefusal,
    DeclineInvitationArguments,
    DeclineInvitationRefusal,
    MemberResourceRecord,
    MemberStanding,
    PlaceRef,
    PlaceView,
    PlaceWindow,
    RelayedCallRefusal,
    SetTurnStateArguments,
    SetTurnStateRefusal,
    SetTurnStateRefused,
    SpeakAnswer,
    SpeakRefusal,
    StopSpeakingRefusal,
    StopSpeakingRefused,
    place_view_uri,
    place_window_uri,
)
from agents.member_outcomes import (
    INVALID_ANSWER_CODE,
    LISTEN_NOT_HONORED_CODE,
    UNSUPPORTED_VERSION_CODE,
    ArgumentLeftOut,
    CallFailure,
    Delivery,
    Unreachable,
    UnrecognisedRefusal,
    UnusableAnswer,
)
from agents.member_speaking import require_the_hold_the_sentence_answers
from agents.skills import (
    SKILLS_EXTENSION,
    SKILLS_GET_METHOD,
    SKILLS_LIST_METHOD,
    Skill,
    SkillAnswer,
    SkillListing,
    SkillsGetParams,
    SkillsListParams,
    read_skill,
)
from agents.tools import JsonObject, ToolDeclaration, ToolOutcome

CONNECT_SECONDS: Final = 30.0
READ_SECONDS: Final = 2 * LISTEN_BOUND_SECONDS
"""Twice the bound an app puts on a stream: the runner cuts a stream that outlasts it."""


class _UnknownResource(Exception):
    """The app shows this member no such resource."""


class _ListParams(RequestParams, SkillsListParams):
    """The params record with the ``_meta`` member the SDK stamps on every request."""


class _GetParams(RequestParams, SkillsGetParams):
    """The params record with the ``_meta`` member the SDK stamps on every request."""


class _SkillsListRequest(Request[_ListParams, Literal["skills/list"]]):
    method: Literal["skills/list"] = SKILLS_LIST_METHOD
    params: _ListParams


class _SkillsGetRequest(Request[_GetParams, Literal["skills/get"]]):
    method: Literal["skills/get"] = SKILLS_GET_METHOD
    params: _GetParams


class _ValidatingSession(ClientSession):
    """Names the SDK's validation failure, which it raises as a bare ``RuntimeError``."""

    @override
    async def validate_tool_result(self, name: str, result: CallToolResult) -> None:
        try:
            await super().validate_tool_result(name, result)
        except RuntimeError:
            raise InvalidToolResult from None


class StreamDeadline(AbstractAsyncContextManager[object], Protocol):
    """What bounds a stream: a scope that cancels its body when the time is up.

    ``asyncio.timeout`` returns one; a host's fake clock returns its own.
    """

    def expired(self) -> bool: ...


type StreamTimeout = Callable[[float], StreamDeadline]


@dataclass
class _McpMemberSession:
    session: ClientSession
    auth: BearerAuth = field(repr=False)
    url: str
    stream_seconds: float
    stream_timeout: StreamTimeout
    on_argument_left_out: Callable[[ArgumentLeftOut], None] | None
    _honoured: bool = False
    """Whether the open stream was acknowledged with the tools notice honoured."""
    _list_counter: int = 0
    """Moves at each acknowledgement, each tools notice and each stream end; a listing that started
    before it moved is not kept."""
    _notices: int = 0
    _kept: tuple[ToolDeclaration, ...] | None = None
    _declared_arguments: dict[str, JsonObject] | None = None
    """The input schema of each tool of the app's latest list; a list moves it with the tools
    notice."""
    _left_out: set[ArgumentLeftOut] = field(default_factory=set[ArgumentLeftOut])
    """The left-out arguments already reported in this session."""

    @asynccontextmanager
    async def listen(self) -> AsyncGenerator[AsyncIterator[MemberWake]]:
        self.auth.last_answer = None
        deadline = self.stream_timeout(self.stream_seconds)
        raised_in_body: Exception | None = None
        try:
            async with deadline, AsyncExitStack() as opened:
                with self.auth.pinned_bearer():
                    subscription = await opened.enter_async_context(
                        subscribe(
                            self.session,
                            resource_subscriptions=[STANDING_URI],
                            tools_list_changed=True,
                        )
                    )
                if STANDING_URI not in (subscription.honored.resource_subscriptions or ()):
                    raise UnusableAnswer(LISTEN_NOT_HONORED_CODE)
                self._move_list_counter(honoured=bool(subscription.honored.tools_list_changed))
                try:
                    yield _wakes_of(subscription, self.auth, self._tools_notice)
                except Exception as error:
                    raised_in_body = error
                    raise
        except CallFailure:
            raise
        except CALL_ERRORS as error:
            if error is raised_in_body:
                raise
            if isinstance(error, TimeoutError) and deadline.expired():
                raise Unreachable("the stream outlasted its deadline") from None
            raise failure_of(error, self.auth.last_answer) from None
        finally:
            self._move_list_counter(honoured=False)

    def _move_list_counter(self, *, honoured: bool) -> None:
        self._honoured = honoured
        self._list_counter += 1
        self._kept = None
        self._declared_arguments = None

    def _tools_notice(self) -> None:
        self._notices += 1
        self._move_list_counter(honoured=self._honoured)

    def kept_tools(self) -> tuple[ToolDeclaration, ...] | None:
        return self._kept

    def tools_notices(self) -> int:
        return self._notices

    async def read_standing(self) -> MemberStanding:
        return record_of(MemberStanding, await self._asked(self._read(STANDING_URI)))

    async def read_place(self, place: PlaceRef) -> PlaceWindow | None:
        return await self._read_record(PlaceWindow, place_window_uri(place))

    async def read_view(self, place: PlaceRef) -> PlaceView | None:
        return await self._read_record(PlaceView, place_view_uri(place))

    async def read_discovery(self) -> AppDiscovery:
        discovered = await self.session.discover()
        extensions = discovered.capabilities.extensions or {}
        return AppDiscovery(discovered.instructions, SKILLS_EXTENSION in extensions)

    async def _read_record[Record: MemberResourceRecord](
        self, record: type[Record], uri: str
    ) -> Record | None:
        """The record at the resource, or ``None`` when the app shows this member no such one."""
        read = self._read(uri, unknown_is_absent=True)
        try:
            return record_of(record, await self._asked(read))
        except _UnknownResource:
            return None

    async def declared_tools(self) -> tuple[ToolDeclaration, ...]:
        started = self._list_counter
        listing = await self._asked(self.session.list_tools())
        try:
            declared = tuple(declaration_of(tool) for tool in listing.tools)
        except ValidationError:
            raise UnusableAnswer(INVALID_ANSWER_CODE) from None
        if len({tool.name for tool in declared}) != len(declared):
            raise UnusableAnswer(INVALID_ANSWER_CODE)
        if self._list_counter == started:
            self._declared_arguments = {tool.name: tool.parameters for tool in declared}
            if self._honoured:
                self._kept = declared
        return declared

    @overload
    async def invoke(
        self, name: str, arguments: JsonObject, *, meta: None = ...
    ) -> ToolOutcome: ...

    @overload
    async def invoke(
        self, name: str, arguments: JsonObject, *, meta: CallMeta
    ) -> Relayed[ToolOutcome] | RelayedCallRefusal: ...

    async def invoke(
        self, name: str, arguments: JsonObject, *, meta: CallMeta | None = None
    ) -> ToolOutcome | Relayed[ToolOutcome] | RelayedCallRefusal:
        result = await self._called(name, arguments, meta=meta)
        return answer_to(result, outcome_of, relayed=meta is not None)

    async def accept(
        self, arguments: AcceptInvitationArguments
    ) -> AcceptInvitationRefusal | UnrecognisedRefusal | None:
        result = await self._called_declared(
            ACCEPT_INVITATION_TOOL,
            arguments.model_dump(mode="json"),
            optional=ACCEPT_OPTIONAL,
            lists=True,
        )
        return accept_refusal_of(text_of(result)) if result.is_error else None

    async def decline(
        self, arguments: DeclineInvitationArguments
    ) -> Delivery | DeclineInvitationRefusal | UnrecognisedRefusal:
        if DECLINE_INVITATION_TOOL not in await self._declared_parameters():
            return Delivery.NOT_SERVED
        result = await self._called(DECLINE_INVITATION_TOOL, arguments.model_dump(mode="json"))
        if result.is_error:
            return decline_refusal_of(text_of(result))
        return Delivery.SENT

    @overload
    async def speak(
        self,
        place: PlaceRef,
        sentence: str,
        style: str | None = ...,
        interrupted: str | None = ...,
        *,
        keeps_queue: bool = ...,
        told_changes: int | None = ...,
        meta: None = ...,
    ) -> SpeakAnswer | SpeakRefusal: ...

    @overload
    async def speak(
        self,
        place: PlaceRef,
        sentence: str,
        style: str | None = ...,
        interrupted: str | None = ...,
        *,
        keeps_queue: bool = ...,
        told_changes: int | None = ...,
        meta: CallMeta,
    ) -> Relayed[SpeakAnswer | SpeakRefusal] | RelayedCallRefusal: ...

    async def speak(
        self,
        place: PlaceRef,
        sentence: str,
        style: str | None = None,
        interrupted: str | None = None,
        *,
        keeps_queue: bool = False,
        told_changes: int | None = None,
        meta: CallMeta | None = None,
    ) -> SpeakAnswer | SpeakRefusal | Relayed[SpeakAnswer | SpeakRefusal] | RelayedCallRefusal:
        require_the_hold_the_sentence_answers(
            interrupted=interrupted, keeps_queue=keeps_queue, told_changes=told_changes
        )
        # The arguments are the wire shape of ``SpeakArguments``, built unvalidated: a refusal of a
        # sentence is the app's, and a validation error would carry the sentence.
        arguments: JsonObject = {"place": place.model_dump(mode="json"), "text": sentence}
        if style is not None:
            arguments["style"] = style
        if interrupted is not None:
            arguments["interrupted"] = interrupted
        if keeps_queue:
            arguments["keeps_queue"] = True
        if told_changes is not None:
            arguments["told_changes"] = told_changes
        result = await self._called_declared(
            SPEAK_TOOL, arguments, optional=SPEAK_OPTIONAL, lists=keeps_queue, meta=meta
        )
        return answer_to(result, speak_answer_of, relayed=meta is not None)

    @overload
    async def continue_speaking(
        self,
        place: PlaceRef,
        interrupted: str,
        *,
        finish: bool = ...,
        told_changes: int | None = ...,
        meta: None = ...,
    ) -> ContinueSpeakingRefusal | Literal[Delivery.NOT_SERVED] | None: ...

    @overload
    async def continue_speaking(
        self,
        place: PlaceRef,
        interrupted: str,
        *,
        finish: bool = ...,
        told_changes: int | None = ...,
        meta: CallMeta,
    ) -> (
        Relayed[ContinueSpeakingRefusal | None] | RelayedCallRefusal | Literal[Delivery.NOT_SERVED]
    ): ...

    async def continue_speaking(
        self,
        place: PlaceRef,
        interrupted: str,
        *,
        finish: bool = False,
        told_changes: int | None = None,
        meta: CallMeta | None = None,
    ) -> (
        ContinueSpeakingRefusal
        | Literal[Delivery.NOT_SERVED]
        | None
        | Relayed[ContinueSpeakingRefusal | None]
        | RelayedCallRefusal
    ):
        if finish and not declares(
            (await self._declared_parameters()).get(CONTINUE_SPEAKING_TOOL), "finish"
        ):
            return Delivery.NOT_SERVED
        result = await self._called_declared(
            CONTINUE_SPEAKING_TOOL,
            naming_hold(place, interrupted, finish=finish, told_changes=told_changes),
            optional=DECISION_OPTIONAL,
            meta=meta,
        )
        return answer_to(result, continue_speaking_answer_of, relayed=meta is not None)

    async def stop_speaking(
        self, place: PlaceRef, interrupted: str, *, told_changes: int | None = None
    ) -> StopSpeakingRefusal | None:
        result = await self._called_declared(
            STOP_SPEAKING_TOOL,
            naming_hold(place, interrupted, told_changes=told_changes),
            optional=DECISION_OPTIONAL,
        )
        return refusal_in(StopSpeakingRefused, result).refused if result.is_error else None

    async def set_turn_state(self, statement: SetTurnStateArguments) -> SetTurnStateRefusal | None:
        result = await self._called_declared(
            SET_TURN_STATE_TOOL, statement.model_dump(mode="json"), optional=TURN_STATE_OPTIONAL
        )
        return refusal_in(SetTurnStateRefused, result).refused if result.is_error else None

    async def list_skills(self, cursor: str | None = None, *, listed: int = 0) -> SkillListing:
        return await self._asked(self._skills_page(cursor, listed))

    async def _skills_page(self, cursor: str | None, listed: int) -> SkillListing:
        try:
            return await self.session.send_request(
                _SkillsListRequest(params=_ListParams(cursor=cursor)), SkillListing
            )
        except ValidationError as error:
            raise UnusableAnswer(INVALID_ANSWER_CODE, entry=_listed_index(error, listed)) from None

    async def get_skill(self, uri: str) -> Skill:
        entry = (
            await self._asked(
                self.session.send_request(
                    _SkillsGetRequest(params=_GetParams(uri=uri)), SkillAnswer
                )
            )
        ).skill
        if entry.uri != uri:
            raise UnusableAnswer(INVALID_ANSWER_CODE)
        result = await self._asked(self._read(entry.uri))
        content = "".join(
            block.text for block in result.contents if isinstance(block, TextResourceContents)
        )
        return read_skill(self.url, entry, content.encode())

    async def _called(
        self, name: str, arguments: JsonObject, *, meta: CallMeta | None = None
    ) -> CallToolResult:
        result = await self._asked(
            self.session.call_tool(
                name,
                arguments,
                meta=None if meta is None else call_meta_in_request(meta.model_dump(mode="json")),
                allow_input_required=True,
            )
        )
        if not isinstance(result, CallToolResult):
            raise UnusableAnswer(INVALID_ANSWER_CODE)
        return result

    async def _declared_parameters(self) -> dict[str, JsonObject]:
        """The parameters each tool declares: the latest list, or one asked for when none stands."""
        if self._declared_arguments is not None:
            return self._declared_arguments
        return {tool.name: tool.parameters for tool in await self.declared_tools()}

    async def _called_declared(
        self,
        name: str,
        arguments: JsonObject,
        *,
        optional: frozenset[str],
        lists: bool = False,
        meta: CallMeta | None = None,
    ) -> CallToolResult:
        """``_called`` without the ``optional`` arguments its tool's declared schema does not name.

        The schema is the app's latest list as ``declared_tools`` read it. A call that carries an
        optional argument and has none yet asks for the list only when it ``lists``, and then
        reads the parameters ``_declared_parameters`` decides; a turn's own statements do not,
        since the turn lists beside them. An argument left out is reported once per session.
        """
        if optional.isdisjoint(arguments):
            return await self._called(name, arguments, meta=meta)
        declared = await self._declared_parameters() if lists else self._declared_arguments
        schema = (declared or {}).get(name)
        if schema is None:
            return await self._called(name, arguments, meta=meta)
        sent, left_out = split_undeclared(arguments, schema, optional)
        for argument in left_out:
            self._report_left_out(ArgumentLeftOut(name, argument))
        return await self._called(name, sent, meta=meta)

    def _report_left_out(self, left_out: ArgumentLeftOut) -> None:
        if left_out not in self._left_out:
            self._left_out.add(left_out)
            if self.on_argument_left_out is not None:
                self.on_argument_left_out(left_out)

    async def _read(self, uri: str, *, unknown_is_absent: bool = False) -> ReadResourceResult:
        """The resource; an app that shows this member no such one answers an invalid-params
        error."""
        try:
            result = await self.session.read_resource(uri, allow_input_required=True)
        except MCPError as error:
            if unknown_is_absent and error.code == INVALID_PARAMS:
                raise _UnknownResource from None
            raise
        if isinstance(result, InputRequiredResult):
            raise UnusableAnswer(INVALID_ANSWER_CODE)
        return result

    async def _asked[Answer](self, request: Coroutine[object, object, Answer]) -> Answer:
        """The call's answer; a failure is told by the call's own last HTTP answer, never by one to
        a call beside it. A bearer that is no header value fails the call before its request."""
        try:
            with self.auth.pinned_bearer():
                return await self._answered(request)
        finally:
            request.close()

    async def _answered[Answer](self, request: Coroutine[object, object, Answer]) -> Answer:
        stranding = asyncio.timeout(None)
        call = CallAnswer(stranding)
        reset = CALL_ANSWER.set(call)
        try:
            async with stranding:
                return await request
        except CALL_ERRORS as error:
            raise failure_of(error, call.answer) from None
        finally:
            CALL_ANSWER.reset(reset)


def _listed_index(error: ValidationError, listed: int) -> int | None:
    """The index, among all entries listed so far and on this page, of the first entry the error
    names."""
    for detail in error.errors():
        location = detail["loc"]
        if len(location) > 1 and location[0] == "skills" and isinstance(location[1], int):
            return listed + location[1]
    return None


@asynccontextmanager
async def open_member_session(
    url: str,
    bearer: Callable[[], SecretStr],
    *,
    on_argument_left_out: Callable[[ArgumentLeftOut], None] | None = None,
    transport: httpx2.AsyncBaseTransport | None = None,
    stream_seconds: float = READ_SECONDS,
    stream_timeout: StreamTimeout = asyncio.timeout,
) -> AsyncGenerator[MemberSession]:
    """A session at the app's revision; its calls raise the failures ``MemberSession`` names.

    ``bearer`` is read once for each call, so a renewed token reaches the next call; a token that is
    no header value fails the call before its request is sent. ``on_argument_left_out`` is told once
    per session of each optional argument the app's tool does not declare. A bare ``ClientSession``
    discovers the revision: the SDK's own client would fall back to ``initialize`` on any error, so
    a 401 on the probe would enter a path this runner does not have. Several leaves, failures or
    defects, leave as one ``ExceptionGroup``. A session whose task was being cancelled while it
    discovered the revision or when the body left, and that closes with late answers alone, raises
    the cancellation: the SDK's task groups lower the task's cancellation count and turn it into
    those answers. A ``transport`` passed in brings its own pool: its keepalive expiry is the
    caller's to set below the server's idle timeout (``http_client.KEEPALIVE_EXPIRY_SECONDS``).
    ``stream_timeout`` makes the deadline of ``listen``, ``stream_seconds`` long, so a host's clock
    can own it; the socket's read time stays a real-time backstop against a peer that goes silent.
    """
    auth = BearerAuth(bearer)
    timeout = httpx2.Timeout(CONNECT_SECONDS, read=stream_seconds)
    raised_in_body: Exception | None = None
    cancelled_in_body = False
    session_error: Exception | None = None
    try:
        async with (
            policy_client(timeout=timeout, transport=transport, auth=auth) as client,
            streamable_http_client(url, http_client=client) as (read_stream, write_stream),
            _ValidatingSession(read_stream, write_stream) as session,
        ):
            try:
                await _discover(session, auth)
            except asyncio.CancelledError:
                cancelled_in_body = task_is_being_cancelled()
                raise
            try:
                yield _McpMemberSession(
                    session, auth, url, stream_seconds, stream_timeout, on_argument_left_out
                )
            except Exception as error:
                raised_in_body = error
                raise
            except asyncio.CancelledError:
                cancelled_in_body = task_is_being_cancelled()
                raise
    except Exception as error:
        session_error = error
    finally:
        if session_error is not None:
            raise_folded(session_error, raised_in_body, auth, cancelled_in_body=cancelled_in_body)


async def _wakes_of(
    subscription: Subscription, auth: BearerAuth, on_tools_notice: Callable[[], None]
) -> AsyncIterator[MemberWake]:
    """The subscription's wakes; a tools notice is counted before its wake is yielded."""
    try:
        async for event in subscription:
            if isinstance(event, ToolsListChanged):
                on_tools_notice()
                yield ToolsWake()
            elif isinstance(event, ResourceUpdated):
                yield ResourceWake(event.uri)
    except SubscriptionLost as lost:
        raise failure_of(lost, auth.last_answer) from None


async def _discover(session: ClientSession, auth: BearerAuth) -> None:
    auth.last_answer = None
    try:
        await session.discover()
    except RuntimeError:
        raise UnusableAnswer(UNSUPPORTED_VERSION_CODE) from None
    except CALL_ERRORS as error:
        raise failure_of(error, auth.last_answer) from None
