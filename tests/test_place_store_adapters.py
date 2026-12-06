"""Both place-store adapters are the store of a place that keeps leases. Pyright checks this
module in strict mode: passing each adapter where ``AgentPlaceStore`` is expected fails the type
check when an adapter lacks a method of the protocol."""

from __future__ import annotations

import asyncio

from fakeredis import FakeServer

from agents.mcp_server import AgentPlaceStore, InMemoryPlaceStore
from tests.support.redis_listen_support import a_pod


def _holders_of_a_fresh_place(store: AgentPlaceStore) -> int:
    return len(asyncio.run(store.live()).holders)


def test_the_in_memory_store_keeps_the_leases_of_a_place() -> None:
    assert _holders_of_a_fresh_place(InMemoryPlaceStore()) == 0


def test_the_redis_store_keeps_the_leases_of_a_place() -> None:
    assert _holders_of_a_fresh_place(a_pod(FakeServer())) == 0
