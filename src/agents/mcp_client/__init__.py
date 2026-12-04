"""What a runner sends an app's MCP endpoint; it needs the ``mcp-client`` extra.

No base module of ``agents`` imports this package, nor does ``agents.mcp_server``, so the base
keeps its two dependencies, pydantic and ruamel.yaml.
"""

from agents.mcp_client.member_session import AppDiscovery, MemberSession
from agents.mcp_client.results import Relayed
from agents.mcp_client.session import (
    CONNECT_SECONDS,
    READ_SECONDS,
    open_member_session,
)
from agents.mcp_client.wakes import MemberWake, ResourceWake, ToolsWake

__all__ = [
    "CONNECT_SECONDS",
    "READ_SECONDS",
    "AppDiscovery",
    "MemberSession",
    "MemberWake",
    "Relayed",
    "ResourceWake",
    "ToolsWake",
    "open_member_session",
]
