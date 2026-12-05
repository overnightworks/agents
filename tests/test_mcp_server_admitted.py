"""The person front's ``admitted`` hook: awaited once per dispatched request, with the resolved
caller and the request's scope, after the front's own refusals and before anything is dispatched."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any

import pytest

from agents.mcp_server import Caller, McpPersonFront, PlaceStoreError, ResourceChanges
from agents.mcp_server.listen import LAPSE_POLL_SECONDS
from agents.mcp_wire import PROTOCOL_VERSION
from agents.member import STANDING_URI
from agents.tools import Principal
from agents.turn import MAX_EVENT_BYTES
from tests.support import listen_support
from tests.support.mcp_person_support import Person, reply_of
from tests.support.mcp_server_support import (
    Headers,
    MemberApp,
    drive,
    http_scope,
    listen_connection,
    open_stream,
    resolve_member,
    routing_headers,
    rpc_body,
    settled,
)
from tests.support.place_store_support import PlaceStoreFake

alice = listen_support.alice
bob = listen_support.bob
app = listen_support.app
changes = listen_support.changes
place_store = listen_support.place_store
served = listen_support.served

_AGENT_ACCOUNT_HEADER = (b"x-agent-account", b"1")
_ACKNOWLEDGED = "notifications/subscriptions/acknowledged"
_TOOL_CALL = rpc_body("tools/call", {"name": "read_note", "arguments": {}})
_LISTEN = rpc_body("subscriptions/listen", {"notifications": {"resourceSubscriptions": []}})


def resolve_caller(scope: dict[str, Any]) -> Caller:
    """The host's gate stand-in: the member travels in test headers, an agent account in one."""
    return Caller(resolve_member(scope), agent_account=_AGENT_ACCOUNT_HEADER in scope["headers"])


def scope_of(
    member: Principal,
    body: bytes,
    *extra: tuple[bytes, bytes],
    version: str | None = PROTOCOL_VERSION,
    method: str = "POST",
) -> dict[str, Any]:
    headers: Headers = [
        (b"x-iss", member.iss.encode()),
        (b"x-sub", member.sub.encode()),
        *extra,
        *routing_headers(body, version),
    ]
    return http_scope(headers, method=method)


@dataclass
class Admissions:
    """The recording hook: each caller and scope it saw, and how many handlers had run by then.

    While ``hold`` is set the hook waits for it, so a test sees the moment between the hook and
    the dispatch. ``failure`` is raised once the hook has recorded the request.
    """

    person: Person
    seen: list[tuple[Caller, dict[str, Any], int]] = field(default_factory=list)
    hold: asyncio.Event | None = None
    failure: Exception | None = None

    async def __call__(self, caller: Caller, scope: dict[str, Any]) -> None:
        await asyncio.sleep(0)
        self.seen.append((caller, scope, len(self.person.calls)))
        if self.hold is not None:
            await self.hold.wait()
        if self.failure is not None:
            raise self.failure


@pytest.fixture
def person() -> Person:
    return Person()


@pytest.fixture
def admissions(person: Person) -> Admissions:
    return Admissions(person)


@pytest.fixture
def front(
    person: Person, app: MemberApp, changes: ResourceChanges, admissions: Admissions
) -> McpPersonFront:
    return McpPersonFront(
        [person.tool("read_note")],
        resolve_person=resolve_caller,
        resources=app,
        changes=changes,
        admitted=admissions,
    )


async def request_of(front: McpPersonFront, scope: dict[str, Any], body: bytes) -> Any:
    async with front.running():
        return reply_of(await drive(front, scope, body))


@pytest.mark.parametrize("agent_account", [True, False], ids=["an agent account", "a person"])
def test_the_hook_runs_once_with_the_resolved_caller_and_the_scope_before_a_tools_handler(
    front: McpPersonFront,
    person: Person,
    admissions: Admissions,
    alice: Principal,
    agent_account: bool,
) -> None:
    extra = (_AGENT_ACCOUNT_HEADER,) if agent_account else ()
    scope = scope_of(alice, _TOOL_CALL, *extra)

    reply = served(request_of(front, scope, _TOOL_CALL))

    assert reply.status == HTTPStatus.OK
    [(caller, seen_scope, handled_before)] = admissions.seen
    assert (caller, handled_before) == (Caller(alice, agent_account=agent_account), 0)
    assert seen_scope is scope
    assert len(person.calls) == 1


def test_the_hook_runs_once_before_a_listens_acknowledgement(
    front: McpPersonFront, admissions: Admissions, alice: Principal
) -> None:
    connection = listen_connection(front, alice, [STANDING_URI])

    async def scenario() -> tuple[list[dict[str, Any]], int]:
        admissions.hold = asyncio.Event()
        async with front.running(), open_stream(connection):
            frames_while_held = connection.frames
            admitted_while_held = len(admissions.seen)
            admissions.hold.set()
            await settled()
        return frames_while_held, admitted_while_held

    frames_while_held, admitted_while_held = served(scenario())

    assert (frames_while_held, admitted_while_held) == ([], 1)
    assert len(admissions.seen) == 1
    assert [frame["method"] for frame in connection.frames][:1] == [_ACKNOWLEDGED]


@pytest.mark.parametrize(
    ("body", "extra", "options", "status"),
    [
        pytest.param(
            _TOOL_CALL, [(b"origin", b"https://evil.test")], {}, HTTPStatus.FORBIDDEN, id="origin"
        ),
        pytest.param(b"", [], {"method": "GET"}, HTTPStatus.METHOD_NOT_ALLOWED, id="a GET"),
        pytest.param(
            b" " * (MAX_EVENT_BYTES + 1),
            [],
            {},
            HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            id="a body over the bound",
        ),
        pytest.param(b"{not json", [], {}, HTTPStatus.BAD_REQUEST, id="a parse error"),
        pytest.param(_TOOL_CALL, [], {"version": None}, HTTPStatus.BAD_REQUEST, id="no revision"),
        pytest.param(
            rpc_body("initialize", {"capabilities": {}}, enveloped=False),
            [],
            {},
            HTTPStatus.BAD_REQUEST,
            id="initialize",
        ),
    ],
)
def test_a_request_the_front_refuses_never_reaches_the_hook(
    front: McpPersonFront,
    person: Person,
    admissions: Admissions,
    alice: Principal,
    body: bytes,
    extra: list[tuple[bytes, bytes]],
    options: dict[str, Any],
    status: HTTPStatus,
) -> None:
    reply = served(request_of(front, scope_of(alice, body, *extra, **options), body))

    assert reply.status == status
    assert (admissions.seen, person.calls) == ([], [])


def test_a_dead_front_answers_503_and_never_reaches_the_hook(
    front: McpPersonFront,
    place_store: PlaceStoreFake,
    admissions: Admissions,
    alice: Principal,
) -> None:
    scope = scope_of(alice, _TOOL_CALL)

    async def scenario() -> Any:
        async with front.running():
            place_store.serve_failure = RuntimeError("the lapse service stopped")
            await asyncio.sleep(2 * LAPSE_POLL_SECONDS)
            return reply_of(await drive(front, scope, _TOOL_CALL))

    reply = served(scenario())

    assert (reply.status, admissions.seen) == (HTTPStatus.SERVICE_UNAVAILABLE, [])


def refusing(_scope: dict[str, Any]) -> Caller:
    raise LookupError("the gate admitted nobody")


@pytest.mark.parametrize(
    ("resolve_person", "entered", "failure"),
    [
        pytest.param(refusing, True, LookupError, id="the resolver fails"),
        pytest.param(resolve_caller, False, RuntimeError, id="the front is outside running"),
    ],
)
def test_a_request_that_fails_loud_reaches_the_host_and_never_the_hook(
    person: Person,
    admissions: Admissions,
    alice: Principal,
    resolve_person: Callable[[dict[str, Any]], Caller],
    entered: bool,
    failure: type[Exception],
) -> None:
    front = McpPersonFront(
        [person.tool("read_note")], resolve_person=resolve_person, admitted=admissions
    )

    async def scenario() -> None:
        scope = scope_of(alice, _TOOL_CALL)
        async with front.running() if entered else nullcontext():
            with pytest.raises(failure):
                await drive(front, scope, _TOOL_CALL)

    served(scenario())

    assert (admissions.seen, person.calls) == ([], [])


@pytest.mark.parametrize("body", [_TOOL_CALL, _LISTEN], ids=["a tool call", "a listen"])
def test_a_hook_that_fails_with_the_place_store_answers_an_empty_503_and_dispatches_nothing(
    front: McpPersonFront,
    person: Person,
    place_store: PlaceStoreFake,
    admissions: Admissions,
    alice: Principal,
    body: bytes,
) -> None:
    admissions.failure = PlaceStoreError("the store is down")

    reply = served(request_of(front, scope_of(alice, body), body))

    assert (reply.status, reply.body) == (HTTPStatus.SERVICE_UNAVAILABLE, b"")
    assert (len(admissions.seen), person.calls, place_store.stream_calls) == (1, [], [])


def test_a_hook_that_fails_otherwise_reaches_the_host_and_dispatches_nothing(
    front: McpPersonFront, person: Person, admissions: Admissions, alice: Principal
) -> None:
    admissions.failure = RuntimeError("the renewal broke")

    async def scenario() -> None:
        async with front.running():
            with pytest.raises(RuntimeError, match="renewal"):
                await drive(front, scope_of(alice, _TOOL_CALL), _TOOL_CALL)

    served(scenario())

    assert person.calls == []


def test_concurrent_requests_each_give_the_hook_their_own_caller_and_scope(
    front: McpPersonFront, admissions: Admissions, alice: Principal, bob: Principal
) -> None:
    scopes = {member: scope_of(member, _TOOL_CALL) for member in (alice, bob)}

    async def scenario() -> None:
        admissions.hold = asyncio.Event()
        async with front.running(), asyncio.TaskGroup() as group:
            for member, scope in scopes.items():
                group.create_task(drive(front, scope, _TOOL_CALL))
            await settled()
            admissions.hold.set()

    served(scenario())

    assert {caller.principal: scope for caller, scope, _handled in admissions.seen} == scopes
    assert all(scope is scopes[caller.principal] for caller, scope, _handled in admissions.seen)
