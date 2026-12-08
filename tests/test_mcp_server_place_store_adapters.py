"""A type contract, with no test: both place-store adapters are the store of a place that keeps
leases. Pyright checks this module in strict mode, so an adapter that lacks a method of
``AgentPlaceStore`` fails the type check; ``tests/test_mcp_server_memory_place_store.py`` proves
the in-memory adapter's behaviour."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fakeredis import FakeServer

from agents.mcp_server import AgentPlaceStore
from agents.mcp_server.memory_place_store import InMemoryPlaceStore
from tests.support.redis_listen_support import a_pod

pytestmark = pytest.mark.integration

ADAPTERS: dict[str, Callable[[], AgentPlaceStore]] = {
    "in-memory": InMemoryPlaceStore,
    "redis": lambda: a_pod(FakeServer()),
}
