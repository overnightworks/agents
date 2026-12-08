"""The marked routes of a test's FastAPI app, and the tools the generator makes of them."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi import FastAPI

from agents.mcp_server.routes import RouteProfileError, route_tools
from agents.tools import ToolEffect, ToolFacts, agent_tool, not_an_agent_tool


async def nothing() -> dict[str, str]:
    return {}


@dataclass(frozen=True)
class Registration:
    method: str
    path: str
    endpoint: Callable[..., Any] = nothing
    tool: str | None = None
    excluded: str | None = None
    effect: ToolEffect = ToolEffect.READ_ONLY
    facts: ToolFacts | None = None
    description: str | None = "Does the thing."
    extra: dict[str, Any] = field(default_factory=dict[str, Any])
    document: dict[str, Any] = field(default_factory=dict[str, Any])


def application(*registrations: Registration) -> FastAPI:
    app = FastAPI()
    for registration in registrations:
        mark = (
            agent_tool(name=registration.tool, effect=registration.effect, facts=registration.facts)
            if registration.tool
            else None
        )
        exclusion = (
            not_an_agent_tool(reason=registration.excluded) if registration.excluded else None
        )
        app.add_api_route(
            registration.path,
            registration.endpoint,
            methods=[registration.method],
            openapi_extra={**(mark or {}), **(exclusion or {}), **registration.document},
            description=registration.description,
            **registration.extra,
        )
    return app


def generated(app: FastAPI, document: Any = None) -> Any:
    """The tools of ``app``; ``document`` stands in for its generated OpenAPI document."""
    return route_tools(
        app.openapi() if document is None else document,
        app,
        mark_route=lambda method, template: (method, template),
    )


def refused(app: FastAPI, document: Any = None) -> RouteProfileError:
    with pytest.raises(RouteProfileError) as raised:
        generated(app, document)
    return raised.value
