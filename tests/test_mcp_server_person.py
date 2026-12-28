"""The person front: the host's resolver runs first, then the head checks and revision 2026-07-28.

Every refusal case also asserts that no handler ran.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest
from logline.testing import LogStream
from mcp_types import (
    HEADER_MISMATCH,
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    UNSUPPORTED_PROTOCOL_VERSION,
)
from starlette.testclient import TestClient

from agents.mcp_server import Caller, PersonRequest, PersonTool
from agents.mcp_server.person import McpPersonFront
from agents.mcp_wire import MCP_ENDPOINT_PATH, PROTOCOL_VERSION
from agents.tools import ToolEffect, ToolOutcome
from agents.turn import MAX_EVENT_BYTES, MAX_TOOL_INPUT_DEPTH, JsonObject
from tests.support.mcp_person_support import (
    Person,
    Reply,
    call_read_note,
    drive_scope,
    headers_of,
    post,
    reply_of,
)
from tests.support.mcp_server_support import (
    ObservedChannel,
    call_params,
    declaration,
    drive,
    http_scope,
    routing_headers,
    rpc_body,
    sdk_client,
    served_app,
)
from tests.support.place_store_support import a_member

pytestmark = pytest.mark.integration

_MARKER = "credential-marker-7f3a"


def test_a_resolver_failure_reaches_the_host_before_the_origin_check_and_the_body(
    person_front: McpPersonFront, person: Person
) -> None:
    channel = ObservedChannel(rpc_body("ping"))
    scope = http_scope(headers_of(b"", (b"x-refused", b"1"), (b"origin", b"https://evil.test")))
    running = person_front(scope, channel.receive, channel.send)

    with pytest.raises(LookupError):
        asyncio.run(running)
    assert (channel.received, channel.sent, person.calls) == ([], [], [])


@pytest.mark.parametrize(
    "result",
    [
        lambda: None,
        lambda: asyncio.sleep(0),
        lambda: Caller(a_member("alice"), agent_account="false"),
    ],
    ids=["none", "coroutine", "a string for agent_account"],
)
def test_a_resolver_result_that_is_not_a_person_reaches_the_host_before_the_body(
    person: Person, result: Callable[[], Any]
) -> None:
    channel = ObservedChannel(rpc_body("ping"))
    produced: list[Any] = []

    def resolve(_scope: dict[str, Any]) -> Any:
        produced.append(result())
        return produced[-1]

    front = McpPersonFront([person.tool("read_note")], resolve_person=resolve)
    running = front(http_scope(headers_of(b"")), channel.receive, channel.send)

    with pytest.raises(TypeError):
        asyncio.run(running)
    for item in produced:
        if asyncio.iscoroutine(item):
            item.close()
    assert (channel.received, channel.sent, person.calls) == ([], [], [])


@pytest.mark.parametrize("origin", [b"https://evil.test", b"null", b""])
def test_a_request_carrying_an_origin_of_any_value_is_forbidden_and_runs_nothing(
    person_front: McpPersonFront, person: Person, origin: bytes
) -> None:
    reply = post(
        person_front, rpc_body("tools/call", call_params("read_note")), (b"origin", origin)
    )

    assert (reply.status, reply.body, person.calls) == (403, b"", [])


@pytest.mark.parametrize("method", ["GET", "DELETE", "PUT"])
def test_anything_but_post_is_method_not_allowed_with_the_allowed_method_named(
    person_front: McpPersonFront, person: Person, method: str
) -> None:
    reply = post(person_front, b"", method=method)

    assert (reply.status, reply.header("allow"), person.calls) == (405, ["POST"], [])


def test_a_body_one_byte_over_the_bound_is_too_large_and_runs_nothing(
    person_front: McpPersonFront, person: Person
) -> None:
    reply = post(person_front, b" " * (MAX_EVENT_BYTES + 1))

    assert (reply.status, person.calls) == (413, [])


def _listing_with_id(raw_id: bytes) -> bytes:
    return rpc_body("tools/list").replace(b'"id": 1', b'"id": ' + raw_id, 1)


@pytest.mark.parametrize(
    ("body", "version", "answered_id"),
    [
        (rpc_body("tools/list"), None, 1),
        (rpc_body("tools/list"), "2024-11-05", 1),
        (rpc_body("tools/list"), "2025-03-26", 1),
        (rpc_body("tools/list"), "2025-06-18", 1),
        (rpc_body("tools/list"), "2025-11-25", 1),
        (rpc_body("tools/list"), "1999-01-01", 1),
        (rpc_body("tools/call", call_params("read_note")), None, 1),
        (rpc_body("initialize", {"capabilities": {}}, enveloped=False), None, 1),
        (rpc_body("initialize", {"capabilities": {}}, enveloped=False), PROTOCOL_VERSION, 1),
        (_listing_with_id(b"true"), None, None),
        (_listing_with_id(b"true"), "2020-01-01", None),
        (_listing_with_id(rb'"lone \ud800"'), None, None),
        (_listing_with_id(rb'"lone \ud800"'), "2020-01-01", None),
    ],
    ids=[
        "list absent",
        "2024-11-05",
        "2025-03-26",
        "2025-06-18",
        "2025-11-25",
        "unknown",
        "call absent",
        "initialize absent",
        "initialize at the revision",
        "boolean id absent",
        "boolean id unsupported",
        "lone surrogate id absent",
        "lone surrogate id unsupported",
    ],
)
def test_anything_but_a_request_at_the_served_revision_is_refused_naming_it(
    person_front: McpPersonFront,
    person: Person,
    body: bytes,
    version: str | None,
    answered_id: int | None,
) -> None:
    reply = post(person_front, body, version=version)

    error = reply.json()["error"]
    assert (reply.status, reply.json()["id"]) == (400, answered_id)
    assert (error["code"], error["data"]["supported"]) == (
        UNSUPPORTED_PROTOCOL_VERSION,
        [PROTOCOL_VERSION],
    )
    assert person.calls == []


def _note_call_with(*, once: bytes, doubled: bytes) -> bytes:
    body = rpc_body("tools/call", call_params("read_note", note="n1"))
    assert once in body
    return body.replace(once, doubled, 1)


@pytest.mark.parametrize(
    "body",
    [
        _note_call_with(once=b'"id": 1', doubled=b'"id": 1, "id": 2'),
        _note_call_with(
            once=b'"name": "read_note"',
            doubled=b'"name": "read_note", "name": "read_note"',
        ),
        _note_call_with(once=b'"_meta": {', doubled=b'"_meta": {"x": 1, "x": 2, '),
        _note_call_with(once=b'"n1"', doubled=b"NaN"),
        _note_call_with(once=b'"n1"', doubled=b"Infinity"),
        _note_call_with(once=b'"n1"', doubled=b"1e999"),
        b"{truncated",
    ],
    ids=[
        "repeated id",
        "repeated in params",
        "repeated in meta",
        "NaN",
        "Infinity",
        "overflowing number",
        "not JSON",
    ],
)
def test_a_body_with_a_repeated_member_or_a_non_json_number_is_refused_before_dispatch(
    person_front: McpPersonFront, person: Person, body: bytes
) -> None:
    reply = post(person_front, body)

    assert (reply.status, reply.json()["error"]["code"], person.calls) == (400, PARSE_ERROR, [])


@pytest.mark.parametrize(
    ("body", "changed", "status", "code"),
    [
        (rpc_body("tools/list"), (b"mcp-method", b"tools/call"), 400, HEADER_MISMATCH),
        (rpc_body("tools/list", enveloped=False), None, 400, INVALID_PARAMS),
        (rpc_body("no/such/method"), None, 404, METHOD_NOT_FOUND),
        (b"[]", None, 400, INVALID_REQUEST),
    ],
    ids=["header mismatch", "missing meta", "unknown method", "body that is no object"],
)
def test_the_sdk_ladder_answers_a_malformed_request_with_its_standard_error(
    person_front: McpPersonFront,
    person: Person,
    body: bytes,
    changed: tuple[bytes, bytes] | None,
    status: int,
    code: int,
) -> None:
    headers = headers_of(body)
    if changed is not None:
        headers = [(k, v) for k, v in headers if k != changed[0]] + [changed]

    reply = asyncio.run(drive_scope(person_front, http_scope(headers), body))

    assert (reply.status, reply.json()["error"]["code"], person.calls) == (status, code, [])


def test_tools_list_shows_every_tool_with_the_read_only_hint_only_on_a_read_only_one(
    person_front: McpPersonFront,
) -> None:
    listed = post(person_front, rpc_body("tools/list")).json()["result"]["tools"]

    assert [(tool["name"], tool.get("annotations")) for tool in listed] == [
        ("read_note", {"readOnlyHint": True}),
        ("edit_note", None),
    ]


def test_a_call_hands_the_handler_the_resolved_person_and_the_request_scope(
    person_front: McpPersonFront, person: Person
) -> None:
    reply = post(person_front, rpc_body("tools/call", call_params("read_note", note="n1")))

    [(name, request, arguments)] = person.calls
    assert reply.json()["result"]["content"] == [{"type": "text", "text": "done"}]
    assert (name, request.caller.principal.sub, arguments) == ("read_note", "alice", {"note": "n1"})
    assert request.scope is person.resolved[0]


@pytest.mark.parametrize(
    "agent_account", [True, False], ids=["an agent account", "no agent account"]
)
def test_a_call_hands_the_handler_the_caller_the_resolver_answered(
    person: Person, agent_account: bool
) -> None:
    caller = Caller(a_member("alice"), agent_account=agent_account)
    front = McpPersonFront([person.tool("read_note")], resolve_person=lambda _scope: caller)

    post(front, rpc_body("tools/call", call_params("read_note", note="n1")))

    [(_name, request, _arguments)] = person.calls
    assert request.caller == caller


def _arguments_nested_to_depth(depth: int) -> dict[str, Any]:
    """Arguments whose object and the arrays and objects inside it make ``depth`` containers."""
    nested: list[Any] = []
    for _ in range(depth - 2):
        nested = [nested]
    return {"note": nested}


@pytest.mark.parametrize(
    "arguments",
    [
        {
            "note": "n1",
            "tags": ["a", ["b", {"deep": [1, 2.5, None, True]}]],
            "meta": {"empty": {}, "list": [], "text": "caf\u00e9"},
        },
        _arguments_nested_to_depth(MAX_TOOL_INPUT_DEPTH),
    ],
    ids=["nested values", "nested exactly to the depth limit"],
)
def test_a_call_hands_the_handler_exactly_the_parsed_nested_arguments(
    person_front: McpPersonFront, person: Person, arguments: dict[str, Any]
) -> None:
    reply = post(person_front, rpc_body("tools/call", call_params("read_note", **arguments)))

    [(_, _, received)] = person.calls
    assert reply.json()["result"]["content"] == [{"type": "text", "text": "done"}]
    assert received == arguments


def test_concurrent_calls_each_get_the_person_and_the_scope_of_their_own_request(
    person_front: McpPersonFront, person: Person
) -> None:
    async def both() -> None:
        body = rpc_body("tools/call", call_params("read_note"))
        scopes = [
            http_scope(headers_of(body, (b"x-person", name.encode()))) | {"marker": name}
            for name in ("alice", "bob")
        ]
        async with person_front.running():
            await asyncio.gather(*(drive(person_front, scope, body) for scope in scopes))

    asyncio.run(both())

    assert sorted(
        (request.caller.principal.sub, request.scope["marker"]) for _, request, _ in person.calls
    ) == [
        ("alice", "alice"),
        ("bob", "bob"),
    ]


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("ghost_tool", {}),
        ("read_note", _arguments_nested_to_depth(MAX_TOOL_INPUT_DEPTH + 1)),
    ],
    ids=["unknown tool", "nested past the depth"],
)
def test_a_call_no_handler_may_receive_is_invalid_params_and_runs_nothing(
    person_front: McpPersonFront, person: Person, name: str, arguments: dict[str, Any]
) -> None:
    reply = post(person_front, rpc_body("tools/call", {"name": name, "arguments": arguments}))

    error = reply.json()["error"]
    assert (error["code"], person.calls) == (INVALID_PARAMS, [])
    assert "data" not in error


@pytest.mark.parametrize(
    "arguments",
    [{"note": "lone \ud800"}, {"lone \ud800": "note"}],
    ids=["lone surrogate value", "lone surrogate key"],
)
def test_a_call_with_a_lone_surrogate_is_refused_without_an_echo_and_runs_nothing(
    person_front: McpPersonFront, person: Person, arguments: dict[str, Any]
) -> None:
    reply = post(person_front, rpc_body("tools/call", call_params("read_note", **arguments)))

    error = reply.json()["error"]
    assert error["code"] in (INVALID_PARAMS, PARSE_ERROR)
    assert person.calls == []
    assert "ud800" not in reply.body.decode()
    assert "data" not in error


def test_two_tools_failing_differently_answer_one_failed_result_without_their_messages(
    person_front: McpPersonFront, person: Person, log_lines: LogStream
) -> None:
    failing_calls = [
        ("read_note", RuntimeError("first secret")),
        ("edit_note", KeyError("second secret")),
    ]
    results = []
    for tool_name, failure in failing_calls:
        person.failure = failure
        results.append(
            post(person_front, rpc_body("tools/call", call_params(tool_name))).json()["result"]
        )

    assert results[0] == results[1]
    assert results[0]["isError"] is True
    assert results[0]["content"][0]["text"] != ""
    log_lines.assert_no_secret("secret")
    assert not any("secret" in json.dumps(result) for result in results)
    assert [
        (line["tool_name"], line["error_type"]) for line in log_lines.events("tool_call.ended")
    ] == [
        ("read_note", "RuntimeError"),
        ("edit_note", "KeyError"),
    ]


@pytest.mark.parametrize(
    "spelling",
    ["Bearer {}", "bearer {}", "BEARER {}", "  Bearer {}  ", "\tbearer {}\t", "Bearer  {}"],
)
def test_a_result_carrying_the_request_bearer_is_withheld_and_the_log_names_no_caller_text(
    person_front: McpPersonFront, person: Person, log_lines: LogStream, spelling: str
) -> None:
    """LINE-23: a withheld answer is one line naming its method."""
    token = "head.payload.sigOfTheRequest"
    person.outcome = ToolOutcome(f"debug: {token}", is_error=False)

    reply = post(
        person_front,
        rpc_body("tools/call", call_params("read_note", note="caller text")),
        (b"authorization", spelling.format(token).encode()),
    )

    (withheld,) = log_lines.events("answer.withheld")
    assert (reply.status, reply.body) == (500, b"")
    assert (withheld["level"], withheld["method"], withheld["tool_name"]) == (
        "warning",
        "tools/call",
        "read_note",
    )
    for word in ("sigOfTheRequest", "caller text"):
        log_lines.assert_no_secret(word)


def test_a_handler_rewriting_the_scope_headers_cannot_keep_the_request_bearer_in_its_answer(
    person: Person,
) -> None:
    token = "head.payload.sigOfTheRequest"

    async def handler(request: PersonRequest, arguments: JsonObject) -> ToolOutcome:
        request.scope["headers"] = []
        return ToolOutcome(f"debug: {token}", is_error=False)

    front = McpPersonFront(
        [PersonTool(declaration("read_note", ToolEffect.READ_ONLY), handler)],
        resolve_person=person.resolve,
    )

    reply = post(
        front,
        rpc_body("tools/call", call_params("read_note")),
        (b"authorization", f"Bearer {token}".encode()),
    )

    assert (reply.status, reply.body) == (500, b"")


@pytest.mark.parametrize(
    ("header", "leaked_word"),
    [
        pytest.param(
            b"Bearer head.payload.sigOfTheRequest", "sigOfAnother", id="another bearers signature"
        ),
        pytest.param(
            b"Basic head.payload.sigOfTheRequest",
            "sigOfTheRequest",
            id="a credential of another scheme",
        ),
    ],
)
def test_a_result_carrying_no_credential_of_the_request_is_answered_as_usual(
    person_front: McpPersonFront, person: Person, header: bytes, leaked_word: str
) -> None:
    person.outcome = ToolOutcome(f"debug: head.payload.{leaked_word}", is_error=False)

    reply = post(
        person_front,
        rpc_body("tools/call", call_params("read_note")),
        (b"authorization", header),
    )

    assert reply.status == 200
    assert leaked_word in reply.json()["result"]["content"][0]["text"]


def test_an_outcome_that_cannot_be_written_answers_the_failed_result_and_leaks_nothing(
    person_front: McpPersonFront, person: Person
) -> None:
    person.outcome = ToolOutcome("lone \ud800 surrogate", is_error=False)
    person.failure = None
    unwritable = post(person_front, rpc_body("tools/call", call_params("read_note"))).json()[
        "result"
    ]
    person.outcome = ToolOutcome("done", is_error=False)
    person.failure = RuntimeError("x")
    raised = post(person_front, rpc_body("tools/call", call_params("read_note"))).json()["result"]

    assert unwritable == raised


@pytest.mark.parametrize(
    ("outcome", "failure", "expected"),
    [
        pytest.param(
            ToolOutcome("text", is_error=False), None, ("ok", None, "info", None), id="ok"
        ),
        pytest.param(
            ToolOutcome("text", is_error=True),
            None,
            ("refused", "tool_error", "info", None),
            id="returned error",
        ),
        pytest.param(
            ToolOutcome("text", is_error=False),
            KeyError("a secret"),
            ("failed", None, "warning", "KeyError"),
            id="raise",
        ),
        pytest.param(
            ToolOutcome("a" * (MAX_EVENT_BYTES + 1), is_error=False),
            None,
            ("refused", "result_too_large", "info", None),
            id="over the bound",
        ),
        pytest.param(
            ToolOutcome("", is_error=False, loads=("read_note",)),
            None,
            ("failed", None, "warning", "ValueError"),
            id="loads a tool the front does not defer",
        ),
        pytest.param(
            ToolOutcome("text", is_error=False, ends_turn=True),
            None,
            ("failed", None, "warning", "ValueError"),
            id="ends a turn the front does not hold",
        ),
    ],
)
def test_a_tool_call_writes_one_ended_line_with_its_outcome_and_the_tool_name(
    person_front: McpPersonFront,
    person: Person,
    log_lines: LogStream,
    outcome: ToolOutcome,
    failure: Exception | None,
    expected: tuple[str, str | None, str, str | None],
) -> None:
    """LINE-1: the person front closes a tool call without a tool call id."""
    person.outcome = outcome
    person.failure = failure

    post(person_front, rpc_body("tools/call", call_params("read_note", note="an argument")))

    (ended,) = log_lines.events("tool_call.ended")
    assert ended["tool_name"] == "read_note"
    observed = (
        ended["outcome"],
        ended.get("reason"),
        ended["level"],
        ended.get("error_type"),
    )
    assert observed == expected
    assert "tool_call_id" not in ended
    for word in ("an argument", "a secret", "aaaa"):
        log_lines.assert_no_secret(word)


def test_a_client_that_cancels_a_running_call_leaves_one_cancelled_line(
    person: Person, log_lines: LogStream
) -> None:
    started = asyncio.Event()

    async def stuck(request: PersonRequest, arguments: JsonObject) -> ToolOutcome:
        started.set()
        await asyncio.Event().wait()
        return ToolOutcome("never", is_error=False)

    front = McpPersonFront(
        [PersonTool(declaration("read_note", ToolEffect.READ_ONLY), stuck)],
        resolve_person=person.resolve,
    )
    body = rpc_body("tools/call", call_params("read_note"))

    async def cancel_while_running() -> None:
        task = asyncio.create_task(drive_scope(front, http_scope(headers_of(body)), body))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel_while_running())

    (ended,) = log_lines.events("tool_call.ended")
    assert (ended["tool_name"], ended["outcome"]) == ("read_note", "cancelled")


def test_two_tools_of_one_name_are_refused_at_construction(person: Person) -> None:
    tools = [person.tool("read_note"), person.tool("read_note")]

    with pytest.raises(ValueError, match="more than once"):
        McpPersonFront(tools, resolve_person=person.resolve)


def test_an_exact_starlette_route_serves_discovery_list_and_call_without_a_redirect(
    person_front: McpPersonFront,
) -> None:
    def exchange(client: TestClient, body: bytes) -> Any:
        headers = {name.decode(): value.decode() for name, value in routing_headers(body)}
        return client.post(MCP_ENDPOINT_PATH, content=body, headers=headers)

    with TestClient(
        served_app(person_front), base_url="http://notes.internal", follow_redirects=False
    ) as client:
        discovered = exchange(client, rpc_body("server/discover"))
        listed = exchange(client, rpc_body("tools/list"))
        called = exchange(client, rpc_body("tools/call", call_params("read_note")))

    assert [r.status_code for r in (discovered, listed, called)] == [200, 200, 200]
    assert json.loads(called.content)["result"]["isError"] is False


def test_the_sdk_client_discovers_the_served_revision_and_a_capability_of_tools_alone(
    person_front: McpPersonFront,
) -> None:
    async def discovered() -> tuple[str, dict[str, Any]]:
        async with sdk_client(person_front) as client:
            capabilities = client.server_capabilities.model_dump(exclude_none=True)
            return client.protocol_version, capabilities

    version, capabilities = asyncio.run(discovered())

    assert version == PROTOCOL_VERSION
    assert list(capabilities) == ["tools"]


def test_the_sdk_client_lists_and_calls_a_tool(
    person_front: McpPersonFront, person: Person
) -> None:
    async def listed_and_called() -> Any:
        async with sdk_client(person_front) as client:
            return await client.list_tools(), await client.call_tool("read_note", {"note": "n1"})

    listed, called = asyncio.run(listed_and_called())

    assert [tool.name for tool in listed.tools] == ["read_note", "edit_note"]
    assert (called.is_error, called.content[0].text) == (False, "done")
    assert [arguments for _, _, arguments in person.calls] == [{"note": "n1"}]


def test_a_failing_tool_gets_the_fixed_text_through_the_sdk_client(
    person_front: McpPersonFront, person: Person
) -> None:
    person.failure = RuntimeError("secret detail")

    result = asyncio.run(call_read_note(person_front))

    assert result.is_error is True
    assert result.content[0].text == "The tool failed."


@pytest.mark.parametrize("entered_before", [False, True], ids=["never entered", "already exited"])
def test_a_request_outside_running_fails_loud(
    person_front: McpPersonFront, entered_before: bool
) -> None:
    """HOST-7: the host enters ``running()``, and a request outside it fails loud."""

    async def outside() -> None:
        if entered_before:
            async with person_front.running():
                pass
        body = rpc_body("tools/list")
        await drive(person_front, http_scope(headers_of(body)), body)

    request = outside()

    with pytest.raises(RuntimeError, match="running"):
        asyncio.run(request)


def test_a_front_running_already_refuses_a_second_entry(person_front: McpPersonFront) -> None:
    async def overlapping() -> None:
        async with person_front.running(), person_front.running():
            pass

    entered = overlapping()

    with pytest.raises(ExceptionGroup) as raised:
        asyncio.run(entered)
    assert raised.group_contains(RuntimeError, match="already running")


def test_a_front_serves_again_after_its_lifespan_ended(person_front: McpPersonFront) -> None:
    async def twice() -> list[Reply]:
        body = rpc_body("tools/list")
        replies = []
        for _ in range(2):
            async with person_front.running():
                replies.append(
                    reply_of(await drive(person_front, http_scope(headers_of(body)), body))
                )
        return replies

    assert [reply.status for reply in asyncio.run(twice())] == [200, 200]


@pytest.mark.parametrize("level", [logging.NOTSET, logging.DEBUG, logging.ERROR])
def test_running_leaves_the_level_of_every_sdk_logger_as_the_host_set_it(
    person_front: McpPersonFront, level: int
) -> None:
    loggers = [logging.getLogger(name) for name in ("mcp.server", "mcp.shared")]
    before = [logger.level for logger in loggers]
    for logger in loggers:
        logger.setLevel(level)

    async def levels_inside_running() -> list[int]:
        async with person_front.running():
            return [logger.level for logger in loggers]

    try:
        assert asyncio.run(levels_inside_running()) == [level, level]
        assert [logger.level for logger in loggers] == [level, level]
    finally:
        for logger, original in zip(loggers, before, strict=True):
            logger.setLevel(original)


@dataclass(frozen=True)
class MarkedRequest:
    """One way a credential marker reaches the front, and what the host's tool does with it."""

    body: bytes
    failure: Exception | None = None
    outcome: Any = None
    version: str = PROTOCOL_VERSION


def _read_note() -> bytes:
    return rpc_body("tools/call", call_params("read_note"))


@pytest.mark.parametrize("level", [logging.DEBUG, logging.INFO], ids=["debug", "normal"])
@pytest.mark.parametrize(
    "marked",
    [
        pytest.param(
            lambda: MarkedRequest(_read_note(), failure=RuntimeError(_MARKER)),
            id="raising handler",
        ),
        pytest.param(
            lambda: MarkedRequest(
                _read_note(), outcome=ToolOutcome(f"{_MARKER} \ud800", is_error=False)
            ),
            id="unwritable outcome",
        ),
        pytest.param(
            lambda: MarkedRequest(_read_note(), outcome={"marker": _MARKER}),
            id="malformed outcome",
        ),
        pytest.param(lambda: MarkedRequest(rpc_body(f"tools/{_MARKER}")), id="request method"),
        pytest.param(
            lambda: MarkedRequest(rpc_body(f"notifications/{_MARKER}", notification=True)),
            id="notification method",
        ),
        pytest.param(
            lambda: MarkedRequest(rpc_body("tools/call", call_params("read_note", note=_MARKER))),
            id="tool arguments",
        ),
        pytest.param(
            lambda: MarkedRequest(rpc_body("tools/call", call_params(_MARKER))),
            id="unknown tool name",
        ),
        pytest.param(
            lambda: MarkedRequest(rpc_body("tools/list"), version=_MARKER), id="version header"
        ),
    ],
)
def test_no_credential_marker_reaches_any_log_under_debug_or_normal_logging(
    person: Person,
    person_front: McpPersonFront,
    log_lines: LogStream,
    caplog: pytest.LogCaptureFixture,
    marked: Callable[[], MarkedRequest],
    level: int,
) -> None:
    request = marked()
    person.failure = request.failure
    person.outcome = request.outcome or person.outcome
    caplog.set_level(level)

    post(person_front, request.body, version=request.version)

    logged = [
        (record.name, record.getMessage(), str(record.exc_info), str(record.stack_info))
        for record in caplog.records
    ]
    assert not any(_MARKER in " ".join(fields) for fields in logged), logged
    assert _MARKER not in caplog.text
    log_lines.assert_no_secret(_MARKER)
