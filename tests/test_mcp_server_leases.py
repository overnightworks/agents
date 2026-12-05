"""``MemberLeases``: what a host calls to keep, read and list a member's lease, and the lapse
service it runs in its lifespan."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping

import pytest

from agents.mcp_server import MemberLeases
from agents.mcp_server.place_store import (
    LeaseRenewal,
    LeaseRoster,
    LeaseStanding,
    PlaceStoreError,
)
from agents.member import LEASE_SECONDS, MemberFacts
from agents.turn import Principal
from tests.support.log_lines import LogLines, log_lines
from tests.support.mcp_server_support import a_member, a_member_facts, settled
from tests.support.place_store_support import PlaceStoreFake
from tests.support.virtual_time import in_virtual_time

_PAST_THE_LEASE = LEASE_SECONDS + 2
_PAST_THE_RETRY = 10

log_lines = log_lines


class LapseLog:
    """The lapses a host's ``lease_ended`` received, and what it raises when told to."""

    def __init__(self) -> None:
        self.received: list[tuple[Principal, str]] = []
        self.raises: Exception | None = None

    async def __call__(self, principal: Principal, generation: str) -> None:
        self.received.append((principal, generation))
        if self.raises is not None:
            raise self.raises


async def lapse_after(record: PlaceStoreFake, seconds: float) -> None:
    """Lets ``seconds`` pass and the store hand over what lapsed, as a host's scheduler does."""
    await asyncio.sleep(seconds)
    record.lapse_due()
    await settled()


@pytest.fixture
def alice() -> Principal:
    return a_member("alice")


@pytest.fixture
def record() -> PlaceStoreFake:
    return PlaceStoreFake()


@pytest.fixture
def lapses() -> LapseLog:
    return LapseLog()


@pytest.fixture
def leases(record: PlaceStoreFake, lapses: LapseLog) -> MemberLeases:
    return MemberLeases(record, lease_ended=lapses)


def test_renew_state_and_live_answer_what_the_store_holds(
    leases: MemberLeases, alice: Principal
) -> None:
    async def scenario() -> tuple[LeaseRenewal, LeaseRenewal, LeaseStanding, LeaseRoster]:
        first = await leases.renew(alice, a_member_facts())
        second = await leases.renew(alice, a_member_facts())
        return first, second, await leases.state(alice), await leases.live()

    first, second, standing, roster = in_virtual_time(scenario())

    assert (first.started, second.started) == (True, False)
    assert second.generation == first.generation
    assert standing == LeaseStanding(holds=True, generation=first.generation)
    assert roster == LeaseRoster(holders=frozenset({alice}), settled=True)


def test_facts_answer_what_the_latest_renewal_kept_and_leave_out_a_principal_never_renewed(
    leases: MemberLeases, alice: Principal
) -> None:
    bob = a_member("bob")
    renamed = a_member_facts(name="Alicia")

    async def scenario() -> Mapping[Principal, MemberFacts]:
        await leases.renew(alice, a_member_facts())
        await leases.renew(alice, renamed)
        return await leases.facts([alice, bob])

    assert in_virtual_time(scenario()) == {alice: renamed}


def test_a_lapsed_lease_keeps_no_facts(leases: MemberLeases, alice: Principal) -> None:
    async def scenario() -> Mapping[Principal, MemberFacts]:
        await leases.renew(alice, a_member_facts())
        await asyncio.sleep(_PAST_THE_LEASE)
        return await leases.facts([alice])

    assert in_virtual_time(scenario()) == {}


@pytest.mark.parametrize(
    "read",
    [
        pytest.param(
            lambda leases, principal: leases.renew(principal, a_member_facts()), id="renew"
        ),
        pytest.param(lambda leases, principal: leases.facts([principal]), id="facts"),
        pytest.param(lambda leases, principal: leases.state(principal), id="state"),
        pytest.param(lambda leases, _principal: leases.live(), id="live"),
    ],
)
def test_a_failing_store_raises_place_store_error_from_each_call(
    leases: MemberLeases,
    record: PlaceStoreFake,
    alice: Principal,
    log_lines: LogLines,
    read: Callable[[MemberLeases, Principal], Awaitable[object]],
) -> None:
    record.lease_failure = PlaceStoreError("the store did not answer")
    lease_call = read(leases, alice)

    with pytest.raises(PlaceStoreError):
        in_virtual_time(lease_call)

    assert log_lines.of("member_lease.opened") == []


def test_a_lapse_reaches_lease_ended_with_the_principal_and_the_generation_it_lapsed_with(
    leases: MemberLeases, record: PlaceStoreFake, lapses: LapseLog, alice: Principal
) -> None:
    async def scenario() -> str:
        async with leases.running():
            renewal = await leases.renew(alice, a_member_facts())
            await lapse_after(record, _PAST_THE_LEASE)
            return renewal.generation

    generation = in_virtual_time(scenario())

    assert lapses.received == [(alice, generation)]


def test_a_lease_ended_that_raises_reaches_the_store_and_is_not_swallowed(
    leases: MemberLeases, record: PlaceStoreFake, lapses: LapseLog, alice: Principal
) -> None:
    lapses.raises = RuntimeError("the host failed")

    async def scenario() -> None:
        async with leases.running():
            await leases.renew(alice, a_member_facts())
            await lapse_after(record, _PAST_THE_LEASE)
            await lapse_after(record, _PAST_THE_RETRY)

    in_virtual_time(scenario())

    assert len(lapses.received) > 1
    assert record.serve_call_count == 1


def test_an_unexpected_end_of_the_lapse_service_turns_the_leases_dead(
    leases: MemberLeases, record: PlaceStoreFake
) -> None:
    record.serve_failures = [RuntimeError("the secret detail")]

    async def scenario() -> tuple[bool, bool]:
        async with leases.running():
            await asyncio.sleep(_PAST_THE_LEASE)
            ended = leases.dead
        return ended, leases.dead

    assert in_virtual_time(scenario()) == (True, True)


def test_a_serving_lapse_service_leaves_the_leases_alive_through_the_blocks_exit(
    leases: MemberLeases,
) -> None:
    async def scenario() -> tuple[bool, bool]:
        async with leases.running():
            await asyncio.sleep(_PAST_THE_LEASE)
            serving = leases.dead
        return serving, leases.dead

    assert in_virtual_time(scenario()) == (False, False)


def test_an_unexpected_end_of_the_lapse_service_writes_one_error_line_and_is_not_restarted(
    leases: MemberLeases, record: PlaceStoreFake, log_lines: LogLines
) -> None:
    record.serve_failures = [RuntimeError("the secret detail")]

    async def scenario() -> None:
        async with leases.running():
            await asyncio.sleep(_PAST_THE_LEASE)

    in_virtual_time(scenario())

    stopped = log_lines.one("lease_lapse_service.stopped")
    assert (stopped["level"], stopped["error_type"]) == ("error", "RuntimeError")
    assert "RuntimeError" in stopped["exception"]
    assert record.serve_call_count == 1


def test_only_a_renewal_that_started_a_lease_writes_an_opened_line_with_the_sub(
    leases: MemberLeases, alice: Principal, log_lines: LogLines
) -> None:
    async def scenario() -> LeaseRenewal:
        first = await leases.renew(alice, a_member_facts())
        await leases.renew(alice, a_member_facts())
        return first

    first = in_virtual_time(scenario())

    assert log_lines.one("member_lease.opened")["sub"] == alice.sub
    assert first.generation not in log_lines.everything()


def test_a_lapse_writes_a_lapsed_line_with_the_sub_and_never_the_generation(
    leases: MemberLeases, record: PlaceStoreFake, alice: Principal, log_lines: LogLines
) -> None:
    async def scenario() -> str:
        async with leases.running():
            renewal = await leases.renew(alice, a_member_facts())
            await lapse_after(record, _PAST_THE_LEASE)
            return renewal.generation

    generation = in_virtual_time(scenario())

    assert log_lines.one("member_lease.lapsed")["sub"] == alice.sub
    assert generation not in log_lines.everything()


def test_leaving_running_cancels_the_lapse_service_and_waits_for_it(
    leases: MemberLeases, record: PlaceStoreFake
) -> None:
    async def scenario() -> tuple[bool, bool, int]:
        async with leases.running():
            await asyncio.sleep(0)
            inside = record.serving
        return inside, record.serving, len(asyncio.all_tasks()) - 1

    assert in_virtual_time(scenario()) == (True, False, 0)
