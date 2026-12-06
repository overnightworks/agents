"""``InMemoryPlaceStore`` as the port promises it: what a subscription is told and when, and what
the listen record answers. The front's reaction to a subscription is in
``test_mcp_server_place_wake``.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta

import pytest

from agents.mcp_server.memory_place_store import InMemoryPlaceStore
from agents.mcp_server.place_store import (
    LeaseRenewal,
    LeaseRoster,
    LeaseStanding,
    ListeningTurn,
    PlaceSignal,
    PlaceStoreError,
    ResourceChange,
    ToolsChange,
)
from agents.member import LEASE_SECONDS, STANDING_URI
from tests.support.mcp_server_support import a_member, a_member_facts, settled
from tests.support.place_store_support import lapsing, serving_lapses
from tests.support.virtual_time import in_virtual_time

_READY_WITHIN = timedelta(seconds=10)
_ALICE = a_member("alice")
_BOB = a_member("bob")
_HOLDS = timedelta(seconds=30)
_EVERY = timedelta(seconds=1)
_ANOTHER_POD = "another-pod"


@dataclass
class Following:
    """What one subscription was called with, in order, and the failures it was told of."""

    store: InMemoryPlaceStore
    calls: list[PlaceSignal | ListeningTurn | str] = field(default_factory=list)
    failures: list[Exception] = field(default_factory=list)
    raise_in_resync: Exception | None = None
    raise_on_signal: Exception | None = None

    def on_resync(self) -> None:
        self.calls.append("resync")
        if self.raise_in_resync is not None:
            raise self.raise_in_resync

    def on_signal(self, signal: PlaceSignal | ListeningTurn) -> None:
        self.calls.append(signal)
        if self.raise_on_signal is not None:
            raise self.raise_on_signal

    @asynccontextmanager
    async def open(self, ready_within: timedelta = _READY_WITHIN) -> AsyncIterator[None]:
        async with self.store.following(
            on_resync=self.on_resync,
            on_signal=self.on_signal,
            on_failed=self.failures.append,
            ready_within=ready_within,
        ):
            yield


def test_entering_returns_once_the_subscription_is_confirmed_and_on_resync_has_returned() -> None:
    following = Following(InMemoryPlaceStore())

    async def scenario() -> list[PlaceSignal | ListeningTurn | str]:
        async with following.open():
            return list(following.calls)

    assert in_virtual_time(scenario()) == ["resync"]


def test_entering_raises_place_store_error_once_ready_within_passes_without_a_confirmation() -> (
    None
):
    following = Following(InMemoryPlaceStore(confirms_subscription=False))

    async def scenario() -> float:
        started = asyncio.get_running_loop().time()
        entering = following.open(timedelta(seconds=10))
        with pytest.raises(PlaceStoreError):
            async with entering:
                pytest.fail("entered without a confirmation")
        return asyncio.get_running_loop().time() - started

    assert in_virtual_time(scenario()) == pytest.approx(10)
    assert following.calls == []


def test_a_signal_published_while_the_subscription_is_unconfirmed_is_never_handled() -> None:
    store = InMemoryPlaceStore(confirms_subscription=False)
    following = Following(store)

    async def scenario() -> None:
        publishing = asyncio.create_task(store.publish(ToolsChange(_ALICE, _ANOTHER_POD)))
        entering = following.open()
        with pytest.raises(PlaceStoreError):
            async with entering:
                pytest.fail("entered without a confirmation")
        await publishing

    in_virtual_time(scenario())

    assert following.calls == []


@pytest.mark.parametrize("ready_within", [timedelta(0), timedelta(seconds=-1)])
def test_entering_with_a_ready_within_that_is_not_positive_raises_value_error(
    ready_within: timedelta,
) -> None:
    following = Following(InMemoryPlaceStore())

    async def scenario() -> None:
        async with following.open(ready_within):
            pytest.fail("entered with no time to confirm")

    entering = scenario()
    with pytest.raises(ValueError, match="ready_within"):
        in_virtual_time(entering)


def test_every_reconfirmation_calls_on_resync_again() -> None:
    store = InMemoryPlaceStore()
    following = Following(store)

    async def scenario() -> None:
        async with following.open():
            store.resubscribe()
            await settled()

    in_virtual_time(scenario())

    assert following.calls == ["resync", "resync"]


def test_a_signal_reaches_every_subscription_the_publisher_s_included_in_publishing_order() -> None:
    store = InMemoryPlaceStore()
    here, there = Following(store), Following(store)
    changes = [ResourceChange(_ALICE, STANDING_URI, _ANOTHER_POD), ToolsChange(_BOB, _ANOTHER_POD)]

    async def scenario() -> None:
        async with here.open(), there.open():
            for change in changes:
                await store.publish(change)
            await settled()

    in_virtual_time(scenario())

    assert (here.calls, there.calls) == (["resync", *changes], ["resync", *changes])


def test_the_turns_of_the_listen_record_reach_the_subscriptions_in_the_order_they_turned() -> None:
    store = InMemoryPlaceStore()
    following = Following(store)

    async def scenario() -> None:
        async with following.open():
            await store.acknowledged("first", _ALICE, [STANDING_URI], _HOLDS)
            await store.acknowledged("second", _ALICE, [STANDING_URI], _HOLDS)
            async with lapsing(store, every=_EVERY):
                await asyncio.sleep(_HOLDS.total_seconds() + _EVERY.total_seconds())
            await settled()

    in_virtual_time(scenario())

    assert following.calls == [
        "resync",
        ListeningTurn(_ALICE, STANDING_URI, listens=True),
        ListeningTurn(_ALICE, STANDING_URI, listens=False),
    ]


def test_a_handler_that_raises_after_the_entry_is_called_on_failed_once_and_handles_no_more() -> (
    None
):
    store = InMemoryPlaceStore()
    following = Following(store)
    refusal = RuntimeError("the host's handler failed")
    following.raise_on_signal = refusal
    first = ToolsChange(_ALICE, _ANOTHER_POD)

    async def scenario() -> None:
        async with following.open():
            await store.publish(first)
            await store.publish(ToolsChange(_BOB, _ANOTHER_POD))
            await settled()
            following.calls.append("still entered")

    in_virtual_time(scenario())

    assert following.failures == [refusal]
    assert following.calls == ["resync", first, "still entered"]


def test_a_handler_that_raises_before_the_entry_returns_is_raised_out_of_the_entry() -> None:
    following = Following(InMemoryPlaceStore())
    following.raise_in_resync = RuntimeError("the host's resync failed")

    async def scenario() -> None:
        async with following.open():
            pytest.fail("entered although the first resync raised")

    entering = scenario()
    with pytest.raises(RuntimeError, match="the host's resync failed"):
        in_virtual_time(entering)

    assert following.failures == []


def test_a_timeout_error_from_a_handler_before_the_entry_is_raised_as_it_is() -> None:
    following = Following(InMemoryPlaceStore())
    following.raise_in_resync = TimeoutError("the host's resync timed out")

    async def scenario() -> None:
        async with following.open():
            pytest.fail("entered although the first resync raised")

    entering = scenario()
    with pytest.raises(TimeoutError, match="the host's resync timed out") as raised:
        in_virtual_time(entering)

    assert not isinstance(raised.value, PlaceStoreError)


def test_a_subscription_that_fails_after_the_entry_calls_on_failed_once_with_the_failure() -> None:
    store = InMemoryPlaceStore()
    following = Following(store)
    refusal = PlaceStoreError("the subscription was refused")

    async def scenario() -> None:
        async with following.open():
            store.fail_subscriptions(refusal)
            await settled()

    in_virtual_time(scenario())

    assert following.failures == [refusal]


def test_a_signal_is_handled_only_once_the_signals_are_released() -> None:
    store = InMemoryPlaceStore()
    following = Following(store)
    change = ToolsChange(_ALICE, _ANOTHER_POD)

    async def scenario() -> list[int]:
        async with following.open():
            store.hold_signals()
            await store.publish(change)
            await settled()
            held = len(following.calls)
            store.release_signals()
            await settled()
            return [held, len(following.calls)]

    assert in_virtual_time(scenario()) == [1, 2]


def test_a_stream_is_listened_to_until_it_ends_and_its_allowance_runs_out() -> None:
    store = InMemoryPlaceStore()

    async def scenario() -> list[object]:
        yes = await store.acknowledged("stream", _ALICE, [STANDING_URI], _HOLDS)
        replay = await store.acknowledged("stream", _ALICE, [STANDING_URI], _HOLDS)
        answers: list[object] = [yes, replay, await store.listens_to(_ALICE, STANDING_URI)]
        answers.append(await store.listeners(STANDING_URI))
        await store.ended("stream", timedelta(seconds=5))
        await store.ended("stream", _HOLDS)
        async with lapsing(store, every=_EVERY) as turns:
            await asyncio.sleep(5 + _EVERY.total_seconds())
        answers += [turns, await store.listens_to(_ALICE, STANDING_URI)]
        return answers

    assert in_virtual_time(scenario()) == [
        frozenset({STANDING_URI}),
        frozenset(),
        True,
        frozenset({_ALICE}),
        [ListeningTurn(_ALICE, STANDING_URI, listens=False)],
        False,
    ]


@dataclass
class SteppedClock:
    """A clock a test moves by hand."""

    now: float = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> SteppedClock:
    return SteppedClock()


@pytest.fixture
def leased(clock: SteppedClock) -> InMemoryPlaceStore:
    return InMemoryPlaceStore(clock=clock)


@pytest.mark.parametrize(
    ("passed", "started"),
    [
        pytest.param(LEASE_SECONDS - 1, False, id="a renewal within the span keeps the generation"),
        pytest.param(LEASE_SECONDS, True, id="a renewal after the span starts a new generation"),
    ],
)
def test_a_renewal_keeps_or_starts_a_generation_by_the_span_since_the_last_one(
    leased: InMemoryPlaceStore, clock: SteppedClock, passed: float, started: bool
) -> None:
    async def scenario() -> tuple[LeaseRenewal, LeaseRenewal]:
        first = await leased.renew(_ALICE, a_member_facts())
        clock.now += passed
        return first, await leased.renew(_ALICE, a_member_facts())

    first, second = in_virtual_time(scenario())

    assert second.started is started
    assert (second.generation == first.generation) is not started


def test_without_a_clock_the_running_loops_time_decides_when_a_lease_lapses() -> None:
    async def scenario() -> tuple[LeaseStanding, LeaseStanding]:
        store = InMemoryPlaceStore()
        await store.renew(_ALICE, a_member_facts())
        running = await store.state(_ALICE)
        await asyncio.sleep(LEASE_SECONDS)
        return running, await store.state(_ALICE)

    running, lapsed = in_virtual_time(scenario())

    assert running.holds
    assert lapsed == LeaseStanding(holds=False, generation=None)


def test_the_facts_of_the_latest_renewal_are_read_and_an_empty_batch_or_a_stranger_has_none(
    leased: InMemoryPlaceStore,
) -> None:
    renamed = a_member_facts(name="Alicia")

    async def scenario() -> tuple[object, object]:
        await leased.renew(_ALICE, a_member_facts())
        await leased.renew(_ALICE, renamed)
        return await leased.facts([_ALICE, _BOB]), await leased.facts([])

    facts, empty = in_virtual_time(scenario())

    assert facts == {_ALICE: renamed}
    assert empty == {}


async def _lapse(store: InMemoryPlaceStore, clock: SteppedClock, renewal: LeaseRenewal) -> None:
    clock.now += LEASE_SECONDS


async def _end(store: InMemoryPlaceStore, clock: SteppedClock, renewal: LeaseRenewal) -> None:
    await store.end_lease(_ALICE, renewal.generation)


async def _lose(store: InMemoryPlaceStore, clock: SteppedClock, renewal: LeaseRenewal) -> None:
    store.lose_leases()


@pytest.mark.parametrize(
    "leave",
    [
        pytest.param(_lapse, id="its lease lapsed"),
        pytest.param(_end, id="its lease was ended"),
        pytest.param(_lose, id="the store lost its data"),
    ],
)
def test_a_principal_whose_lease_is_gone_has_no_facts(
    leased: InMemoryPlaceStore,
    clock: SteppedClock,
    leave: Callable[[InMemoryPlaceStore, SteppedClock, LeaseRenewal], Awaitable[None]],
) -> None:
    async def scenario() -> object:
        renewal = await leased.renew(_ALICE, a_member_facts())
        await leave(leased, clock, renewal)
        return await leased.facts([_ALICE])

    assert in_virtual_time(scenario()) == {}


def test_an_unsettled_roster_settles_once_a_lease_span_has_passed(
    leased: InMemoryPlaceStore, clock: SteppedClock
) -> None:
    async def scenario() -> tuple[LeaseRoster, LeaseRoster]:
        await leased.renew(_ALICE, a_member_facts())
        leased.unsettle_roster()
        unsettled = await leased.live()
        clock.now += LEASE_SECONDS - 1
        await leased.renew(_ALICE, a_member_facts())
        clock.now += 1
        return unsettled, await leased.live()

    unsettled, settled_again = in_virtual_time(scenario())

    assert unsettled == LeaseRoster(holders=frozenset({_ALICE}), settled=False)
    assert settled_again == LeaseRoster(holders=frozenset({_ALICE}), settled=True)


def test_lost_leases_read_as_the_protocol_says_for_lost_data_and_lapse_to_no_one(
    leased: InMemoryPlaceStore, clock: SteppedClock
) -> None:
    async def scenario() -> tuple[LeaseStanding, LeaseRoster, LeaseStanding, list[object]]:
        async with serving_lapses(leased) as handled:
            await leased.renew(_ALICE, a_member_facts())
            leased.lose_leases()
            clock.now += LEASE_SECONDS - 1
            leased.lapse_due()
            await settled()
            lost = await leased.state(_ALICE)
            roster = await leased.live()
            clock.now += 1
            return lost, roster, await leased.state(_ALICE), list(handled)

    lost, roster, after, handled = in_virtual_time(scenario())

    assert lost == LeaseStanding(holds=True, generation=None)
    assert roster == LeaseRoster(holders=frozenset(), settled=False)
    assert after == LeaseStanding(holds=False, generation=None)
    assert handled == []


def test_ending_a_lease_by_its_live_generation_ends_it_now_and_hands_the_lapse_over_once(
    leased: InMemoryPlaceStore,
) -> None:
    async def scenario() -> tuple[LeaseRenewal, bool, LeaseStanding, bool, list[object]]:
        async with serving_lapses(leased) as handled:
            renewal = await leased.renew(_ALICE, a_member_facts())
            ended = await leased.end_lease(_ALICE, renewal.generation)
            await settled()
            again = await leased.end_lease(_ALICE, renewal.generation)
            await settled()
            return renewal, ended, await leased.state(_ALICE), again, list(handled)

    renewal, ended, standing, again, handled = in_virtual_time(scenario())

    assert (ended, again) == (True, False)
    assert standing == LeaseStanding(holds=False, generation=None)
    assert handled == [(_ALICE, renewal.generation)]


def test_ending_a_lease_by_a_stale_generation_changes_nothing_and_answers_false(
    leased: InMemoryPlaceStore,
) -> None:
    async def scenario() -> tuple[bool, LeaseStanding, object, list[object]]:
        async with serving_lapses(leased) as handled:
            await leased.renew(_ALICE, a_member_facts())
            ended = await leased.end_lease(_ALICE, "another generation")
            await settled()
            return ended, await leased.state(_ALICE), await leased.facts([_ALICE]), list(handled)

    ended, standing, facts, handled = in_virtual_time(scenario())

    assert ended is False
    assert standing.holds
    assert facts == {_ALICE: a_member_facts()}
    assert handled == []


def test_a_lapse_is_handed_over_when_the_control_runs_and_not_before(
    leased: InMemoryPlaceStore, clock: SteppedClock
) -> None:
    async def scenario() -> tuple[LeaseRenewal, list[object], list[object]]:
        async with serving_lapses(leased) as handled:
            renewal = await leased.renew(_ALICE, a_member_facts())
            clock.now += LEASE_SECONDS
            await settled()
            before = list(handled)
            leased.lapse_due()
            await settled()
            return renewal, before, list(handled)

    renewal, before, after = in_virtual_time(scenario())

    assert before == []
    assert after == [(_ALICE, renewal.generation)]


def test_a_renewal_after_a_lapse_hands_the_lapsed_generation_over(
    leased: InMemoryPlaceStore, clock: SteppedClock
) -> None:
    async def scenario() -> tuple[LeaseRenewal, LeaseRenewal, list[object]]:
        async with serving_lapses(leased) as handled:
            await settled()
            first = await leased.renew(_ALICE, a_member_facts())
            clock.now += LEASE_SECONDS
            second = await leased.renew(_ALICE, a_member_facts())
            await settled()
            return first, second, list(handled)

    first, second, handled = in_virtual_time(scenario())

    assert second.started
    assert handled == [(_ALICE, first.generation)]


def test_a_lapse_goes_to_exactly_one_of_the_callers_serving_the_instance(
    leased: InMemoryPlaceStore, clock: SteppedClock
) -> None:
    async def scenario() -> tuple[LeaseRenewal, list[object], list[object]]:
        async with serving_lapses(leased) as one, serving_lapses(leased) as another:
            renewal = await leased.renew(_ALICE, a_member_facts())
            clock.now += LEASE_SECONDS
            leased.lapse_due()
            await settled()
            return renewal, list(one), list(another)

    renewal, one, another = in_virtual_time(scenario())

    assert sorted([one, another]) == [[], [(_ALICE, renewal.generation)]]


def test_a_handler_that_raises_gets_the_lapse_again_once_the_retry_is_due(
    leased: InMemoryPlaceStore, clock: SteppedClock
) -> None:
    async def scenario() -> tuple[LeaseRenewal, float | None, list[object], float | None]:
        async with serving_lapses(leased, refusals=1) as handled:
            renewal = await leased.renew(_ALICE, a_member_facts())
            clock.now += LEASE_SECONDS
            leased.lapse_due()
            await settled()
            retry = leased.next_lapse_at()
            leased.lapse_due()
            await settled()
            assert len(handled) == 1
            assert retry is not None
            clock.now = retry
            leased.lapse_due()
            await settled()
            return renewal, retry, list(handled), leased.next_lapse_at()

    renewal, retry, handled, next_due = in_virtual_time(scenario())

    assert retry is not None
    assert handled == [(_ALICE, renewal.generation)] * 2
    assert next_due is None


def test_next_lapse_at_is_the_earliest_due_time_of_a_lease_even_once_it_is_past_and_none_without(
    leased: InMemoryPlaceStore, clock: SteppedClock
) -> None:
    async def scenario() -> tuple[float | None, float | None, float | None]:
        nothing = leased.next_lapse_at()
        await leased.renew(_ALICE, a_member_facts())
        clock.now += 10
        await leased.renew(_BOB, a_member_facts())
        earliest = leased.next_lapse_at()
        clock.now += LEASE_SECONDS
        return nothing, earliest, leased.next_lapse_at()

    nothing, earliest, passed = in_virtual_time(scenario())

    assert nothing is None
    assert earliest == LEASE_SECONDS
    assert passed == LEASE_SECONDS
