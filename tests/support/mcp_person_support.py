"""The host side of the person-front suites: a resolver, recording tools and a one-shot POST."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any

import pytest
from mcp import MCPError
from mcp_types import CallToolResult

from agents.mcp_client.results import call_meta_in_request
from agents.mcp_server import PersonRequest, PersonTool
from agents.mcp_server.person import McpPersonFront
from agents.mcp_wire import PROTOCOL_VERSION
from agents.tools import Principal, ToolDeclaration, ToolEffect, ToolFacts, ToolOutcome
from agents.turn import JsonObject, StrictModel
from tests.support.mcp_server_support import (
    Headers,
    declaration,
    drive,
    http_scope,
    routing_headers,
    sdk_client,
)
from tests.support.tool_facts import STRING_ARGUMENT


@dataclass(frozen=True)
class Reply:
    status: int
    headers: Headers
    body: bytes

    def header(self, name: str) -> list[str]:
        return [v.decode() for k, v in self.headers if k == name.encode()]

    def json(self) -> Any:
        return json.loads(self.body)


def reply_of(sent: list[dict[str, Any]]) -> Reply:
    [start] = [m for m in sent if m["type"] == "http.response.start"]
    return Reply(start["status"], start["headers"], b"".join(m.get("body", b"") for m in sent))


async def drive_scope(front: McpPersonFront, scope: dict[str, Any], body: bytes) -> Reply:
    async with front.running():
        return reply_of(await drive(front, scope, body))


def declared_with(name: str, effect: ToolEffect, facts: ToolFacts | None) -> ToolDeclaration:
    """The test declaration of ``name``, with the arguments its facts name added to its schema."""
    plain = declaration(name, effect)
    if facts is None:
        return plain
    parameters = {
        **plain.parameters,
        "properties": {
            **plain.parameters["properties"],
            **{argument: STRING_ARGUMENT for argument in facts.argument_names()},
        },
    }
    return plain.model_copy(update={"parameters": parameters, "facts": facts})


@dataclass
class Person:
    """The host side: a resolver that reads the caller off a header, and recording tools."""

    resolved: list[dict[str, Any]] = field(default_factory=list)
    calls: list[tuple[str, PersonRequest, JsonObject]] = field(default_factory=list)
    outcome: ToolOutcome = ToolOutcome("done", is_error=False)
    failure: Exception | None = None

    def resolve(self, scope: dict[str, Any]) -> Principal:
        self.resolved.append(scope)
        headers = dict(scope["headers"])
        if b"x-refused" in headers:
            raise LookupError("the gate admitted nobody")
        return Principal(iss="https://issuer.test", sub=headers.get(b"x-person", b"alice").decode())

    def tool(
        self,
        name: str,
        effect: ToolEffect = ToolEffect.READ_ONLY,
        facts: ToolFacts | None = None,
        record: type[StrictModel] | None = None,
    ) -> PersonTool:
        async def handler(request: PersonRequest, arguments: JsonObject) -> ToolOutcome:
            await asyncio.sleep(0)
            self.calls.append((name, request, arguments))
            if self.failure is not None:
                raise self.failure
            return self.outcome

        return PersonTool(declared_with(name, effect, facts), handler, record)


@pytest.fixture
def person() -> Person:
    return Person()


@pytest.fixture
def person_front(person: Person) -> McpPersonFront:
    tools = [person.tool("read_note"), person.tool("edit_note", ToolEffect.SIDE_EFFECTING)]
    return McpPersonFront(tools, resolve_person=person.resolve)


def headers_of(
    body: bytes, *extra: tuple[bytes, bytes], version: str | None = PROTOCOL_VERSION
) -> Headers:
    return [(b"host", b"notes.internal"), *extra, *routing_headers(body, version)]


def post(front: McpPersonFront, body: bytes, *extra: tuple[bytes, bytes], **options: Any) -> Reply:
    version = options.pop("version", PROTOCOL_VERSION)
    scope = http_scope(headers_of(body, *extra, version=version), **options)
    return asyncio.run(drive_scope(front, scope, body))


def _request_meta(call_meta: dict[str, Any] | None) -> dict[str, Any] | None:
    return None if call_meta is None else call_meta_in_request(call_meta)


async def call_tool(
    front: McpPersonFront,
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    call_meta: dict[str, Any] | None = None,
) -> CallToolResult:
    """The SDK client's call; ``call_meta`` travels as the call's meta, as a runner sends it."""
    async with sdk_client(front) as client:
        return await client.call_tool(name, arguments or {}, meta=_request_meta(call_meta))


async def call_tool_error(
    front: McpPersonFront,
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    call_meta: dict[str, Any] | None = None,
) -> MCPError:
    """The JSON-RPC error the front answers the call with."""
    meta = _request_meta(call_meta)
    async with sdk_client(front) as client:
        with pytest.raises(MCPError) as answered:
            await client.call_tool(name, arguments or {}, meta=meta)
    return answered.value


async def call_read_note(front: McpPersonFront) -> CallToolResult:
    return await call_tool(front, "read_note")
