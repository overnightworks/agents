"""Both place-store adapters are the store of a place that keeps leases. Pyright checks this
module in strict mode: passing each adapter where ``AgentPlaceStore`` is expected fails the type
check when an adapter lacks a method of the protocol."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import pytest
from fakeredis import FakeServer

from agents.mcp_server import AgentPlaceStore, InMemoryPlaceStore
from tests.support.redis_listen_support import a_pod

pytestmark = pytest.mark.integration


_STORES: dict[str, Callable[[], AgentPlaceStore]] = {
    "in-memory": InMemoryPlaceStore,
    "redis": lambda: a_pod(FakeServer()),
}


@pytest.mark.parametrize("build_store", _STORES.values(), ids=_STORES)
def test_an_adapter_lists_no_holders_for_a_fresh_place(
    build_store: Callable[[], AgentPlaceStore],
) -> None:
    assert len(asyncio.run(build_store().live()).holders) == 0
