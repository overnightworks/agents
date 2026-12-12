"""The endpoint half of an example host of the shared suite: an app's person front behind the
scripted gate, served in Starlette's test client, whose portal runs the app's lifespan, and the
agent account the gate lets in. An example host subclasses it for its own tools and state."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Self

from anyio.from_thread import BlockingPortal
from pydantic import SecretStr

from agents.mcp_server import OfferedTools, PersonTool
from agents.mcp_server.listen import ResourceChanges
from agents.mcp_wire import AsgiApp
from agents.tools import Principal
from tests.support.mcp_server_support import HOST_MCP_URL, MemberApp, served_app, serving
from tests.support.member_session_support import SUBJECT, a_bearer_let_in
from tests.support.place_store_support import a_member
from tests.support.scripted_gate import ScriptedGate


class ExampleEndpoint:
    """What ``EndpointHost`` asks of a host: the app, its URL, the agent and its bearer, and the
    portal while serving."""

    def __init__(
        self,
        resources: MemberApp,
        *,
        tools: Sequence[PersonTool],
        agent_account: bool = True,
        changes: ResourceChanges | None = None,
        offered_tools: OfferedTools | None = None,
    ) -> None:
        self._gate = ScriptedGate(
            resources, tools=tools, changes=changes, offered_tools=offered_tools
        )
        self._app = served_app(self._gate.front, self._gate)
        self._bearer = a_bearer_let_in(self._gate, agent_account=agent_account)
        self._portal: BlockingPortal | None = None

    @contextmanager
    def serving(self) -> Iterator[Self]:
        with serving(self._app) as portal:
            self._portal = portal
            yield self

    @property
    def app(self) -> AsgiApp:
        return self._app

    @property
    def portal(self) -> BlockingPortal:
        assert self._portal is not None, "the host is serving"
        return self._portal

    @property
    def url(self) -> str:
        return HOST_MCP_URL

    @property
    def agent(self) -> Principal:
        return a_member(SUBJECT)

    def agent_bearer(self) -> SecretStr:
        return self._bearer
