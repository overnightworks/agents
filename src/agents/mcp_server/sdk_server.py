"""The SDK's low-level server of the person front and the adapters of its handlers.

Each handler adapter reads the request it answers from ``person_request``; an ``ErrorData`` a
handler answers is raised, as the SDK types it.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any, Final

import anyio.lowlevel
from mcp import MCPError
from mcp.server.context import ServerRequestContext
from mcp.server.lowlevel import Server
from mcp_types import (
    DiscoverResult,
    ErrorData,
    ListResourcesResult,
    PaginatedRequestParams,
    ReadResourceRequestParams,
    ReadResourceResult,
    RequestParams,
    ResourcesCapability,
    ServerCapabilities,
    SubscriptionsListenRequestParams,
    SubscriptionsListenResult,
    ToolsCapability,
)

from agents.mcp_server.asgi import DISCOVER_METHOD
from agents.mcp_server.listen import ResourceChanges, on_subscriptions_listen
from agents.mcp_server.person_request import current_caller
from agents.mcp_server.resources import (
    MemberResources,
    list_answer,
    listed_resources,
    read_answer,
    unknown_resource_answer,
)
from agents.mcp_server.skills import (
    ServedSkills,
    SkillsGetRequestParams,
    SkillsGetResult,
    SkillsListRequestParams,
    SkillsListResult,
    skill_read,
    skills_get_answer,
    skills_list_answer,
)
from agents.mcp_server.tool_calls import ServedTools
from agents.mcp_wire import PROTOCOL_VERSION
from agents.skills import SKILLS_EXTENSION, SKILLS_GET_METHOD, SKILLS_LIST_METHOD

_SERVER_NAME: Final = "overnightworks-agents"
_SERVER_VERSION: Final = "1"


def sdk_server(
    tools: ServedTools,
    resources: MemberResources | None,
    served_skills: ServedSkills,
    changes: ResourceChanges | None,
    *,
    announces_tools: bool,
) -> Server[Any]:
    serves_resources = resources is not None or bool(served_skills)
    server: Server[Any] = Server(
        _SERVER_NAME,
        version=_SERVER_VERSION,
        get_tool_input_schema=tools.input_schema,
        on_list_tools=_raising_error_data(tools.list_tools),
        on_call_tool=_raising_error_data(tools.call_tool),
        on_list_resources=(
            _raising_error_data(partial(_list_resources, resources)) if serves_resources else None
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
    return await list_answer(resources, current_caller())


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
    return await read_answer(resources, current_caller(), params.uri)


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
    return await on_subscriptions_listen(
        resources, changes, current_caller(), context, params, announces_tools=announces_tools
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
