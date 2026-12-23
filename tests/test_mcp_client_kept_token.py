"""The token an agent account keeps: when it is due, who asks and what a drop means."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import pytest
from pydantic import SecretStr

from agents.mcp_client.kept_token import RENEWAL_MARGIN_SECONDS, GrantedToken, KeptToken
from agents.member import LISTEN_BOUND_SECONDS
from agents.member_outcomes import TokenStatusFailure, Unreachable, UnusableAnswer

pytestmark = pytest.mark.anyio


class HandClock:
    """A clock that moves only when a test moves it."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class ScriptedGrant:
    """A grant that answers at once with the next of ``ready``, and after them holds each request
    until the test answers it through the future ``held`` gives."""

    def __init__(self, *ready: GrantedToken) -> None:
        self.ready = list(ready)
        self.asked = 0
        self.held: asyncio.Queue[asyncio.Future[GrantedToken]] = asyncio.Queue()

    async def __call__(self) -> GrantedToken:
        self.asked += 1
        if self.ready:
            return self.ready.pop(0)
        answer = asyncio.get_running_loop().create_future()
        self.held.put_nowait(answer)
        return await answer


def a_token(value: str, lifetime_seconds: float = 300.0) -> GrantedToken:
    return GrantedToken(SecretStr(value), lifetime_seconds)


def read(kept: KeptToken) -> str:
    return kept.bearer().get_secret_value()


async def renewed_and_read(kept: KeptToken) -> str:
    await kept.renewed()
    return read(kept)


async def test_the_first_renewal_asks_once_and_the_bearer_is_empty_before_it() -> None:
    grant = ScriptedGrant(a_token("first"))
    kept = KeptToken(grant, clock=HandClock())

    before = read(kept)
    await kept.renewed()

    assert (before, read(kept), grant.asked) == ("", "first", 1)


async def test_a_token_that_is_not_due_is_not_asked_for_again() -> None:
    grant = ScriptedGrant(a_token("first"), a_token("unwanted"))
    kept = KeptToken(grant, clock=HandClock())
    await kept.renewed()

    await kept.renewed()

    assert (read(kept), grant.asked) == ("first", 1)


@pytest.mark.parametrize(
    ("short_of_due", "bearer"),
    [
        pytest.param(0.5, "first", id="a moment before the lifetime less the margin"),
        pytest.param(0.0, "second", id="at the lifetime less the margin"),
    ],
)
async def test_a_token_is_due_by_the_clock_read_before_its_grant(
    short_of_due: float, bearer: str
) -> None:
    clock = HandClock()
    grant = ScriptedGrant()
    kept = KeptToken(grant, clock=clock)
    asked_at = clock.now
    asking = asyncio.create_task(kept.renewed())
    answer = await grant.held.get()
    clock.now += 30
    answer.set_result(a_token("first", 300))
    await asking
    grant.ready.append(a_token("second"))
    clock.now = asked_at + 300 - RENEWAL_MARGIN_SECONDS - short_of_due

    await kept.renewed()

    assert read(kept) == bearer


@pytest.mark.parametrize(
    "lifetime",
    [
        pytest.param(RENEWAL_MARGIN_SECONDS, id="the margin"),
        pytest.param(RENEWAL_MARGIN_SECONDS / 2, id="less than the margin"),
    ],
)
async def test_a_token_that_lives_no_longer_than_the_margin_is_asked_for_at_every_renewal(
    lifetime: float,
) -> None:
    grant = ScriptedGrant(*(a_token(name, lifetime) for name in ("first", "second", "third")))
    kept = KeptToken(grant, clock=HandClock())

    renewals = [await renewed_and_read(kept) for _ in range(3)]

    assert renewals == ["first", "second", "third"]


async def test_callers_that_want_one_due_token_at_once_cause_one_request() -> None:
    grant = ScriptedGrant()
    kept = KeptToken(grant, clock=HandClock())
    callers = [asyncio.create_task(renewed_and_read(kept)) for _ in range(3)]

    (await grant.held.get()).set_result(a_token("shared"))

    assert await asyncio.gather(*callers) == ["shared"] * 3
    assert grant.asked == 1


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(TokenStatusFailure(401), id="a refused grant"),
        pytest.param(UnusableAnswer("invalid_answer"), id="an unusable answer"),
        pytest.param(Unreachable("no answer"), id="an unreachable realm"),
        pytest.param(TimeoutError(), id="a deadline of the grant"),
        pytest.param(ValueError("a defect"), id="a defect"),
    ],
)
async def test_what_the_grant_raises_reaches_the_asker_alone_and_stores_nothing(
    failure: Exception,
) -> None:
    grant = ScriptedGrant()
    kept = KeptToken(grant, clock=HandClock())
    asker = asyncio.create_task(kept.renewed())
    waiter = asyncio.create_task(kept.renewed())
    (await grant.held.get()).set_exception(failure)

    with pytest.raises(type(failure)) as caught:
        await asker
    of_the_waiter = await grant.held.get()
    kept_after_the_failure = read(kept)
    of_the_waiter.set_result(a_token("own"))
    await waiter

    assert caught.value is failure
    assert (kept_after_the_failure, read(kept), grant.asked) == ("", "own", 2)


async def test_a_waiter_asks_for_itself_when_the_asker_is_cancelled() -> None:
    grant = ScriptedGrant()
    kept = KeptToken(grant, clock=HandClock())
    asker = asyncio.create_task(kept.renewed())
    waiter = asyncio.create_task(kept.renewed())
    await grant.held.get()

    asker.cancel()
    (await grant.held.get()).set_result(a_token("own"))
    await waiter

    with pytest.raises(asyncio.CancelledError):
        await asker
    assert (read(kept), grant.asked) == ("own", 2)


async def leaves_by_a_cancellation(waiter: asyncio.Task[None], deadline: asyncio.Timeout) -> None:
    waiter.cancel()


async def leaves_by_its_deadline(waiter: asyncio.Task[None], deadline: asyncio.Timeout) -> None:
    deadline.reschedule(asyncio.get_running_loop().time())


@pytest.mark.parametrize(
    ("leave", "ends_as"),
    [
        pytest.param(leaves_by_a_cancellation, asyncio.CancelledError, id="a cancellation"),
        pytest.param(leaves_by_its_deadline, TimeoutError, id="its own deadline"),
    ],
)
async def test_a_waiter_that_leaves_disturbs_neither_the_asker_nor_a_later_caller(
    leave: Callable[[asyncio.Task[None], asyncio.Timeout], object],
    ends_as: type[BaseException],
) -> None:
    grant = ScriptedGrant()
    kept = KeptToken(grant, clock=HandClock())
    asker = asyncio.create_task(kept.renewed())
    answer = await grant.held.get()
    deadline = asyncio.timeout(None)

    async def wait() -> None:
        async with deadline:
            await kept.renewed()

    waiter = asyncio.create_task(wait())
    await asyncio.sleep(0)

    await leave(waiter, deadline)
    with pytest.raises(ends_as):
        await waiter
    answer.set_result(a_token("asked"))
    await asker
    after_the_asker = read(kept)
    kept.drop()
    grant.ready.append(a_token("later"))
    await kept.renewed()

    assert (after_the_asker, read(kept), grant.asked) == ("asked", "later", 2)


async def test_a_dropped_token_stays_readable_and_is_due_at_once() -> None:
    grant = ScriptedGrant(a_token("first"))
    kept = KeptToken(grant, clock=HandClock())
    await kept.renewed()

    kept.drop()
    still_read = read(kept)
    grant.ready.append(a_token("second"))
    await kept.renewed()

    assert (still_read, read(kept), grant.asked) == ("first", "second", 2)


@pytest.mark.parametrize(
    ("outcome", "bearer", "asked"),
    [
        pytest.param(a_token("in-flight"), "in-flight", 2, id="the request succeeds"),
        pytest.param(Unreachable("no answer"), "later", 3, id="the request fails"),
    ],
)
async def test_a_drop_during_a_request_means_the_token_kept_then(
    outcome: GrantedToken | Unreachable, bearer: str, asked: int
) -> None:
    grant = ScriptedGrant(a_token("first"))
    kept = KeptToken(grant, clock=HandClock())
    await kept.renewed()
    kept.drop()
    asking = asyncio.create_task(kept.renewed())
    answer = await grant.held.get()

    kept.drop()
    if isinstance(outcome, GrantedToken):
        answer.set_result(outcome)
        await asking
    else:
        answer.set_exception(outcome)
        with pytest.raises(Unreachable):
            await asking
    grant.ready.append(a_token("later"))
    await kept.renewed()

    assert (read(kept), grant.asked) == (bearer, asked)


async def test_no_representation_of_a_granted_or_a_kept_token_shows_the_value() -> None:
    token = a_token("marker-access-token")
    kept = KeptToken(ScriptedGrant(token), clock=HandClock())
    await kept.renewed()

    shown = repr(token) + str(token) + repr(kept) + str(kept)

    assert "marker-access-token" not in shown


def test_the_margin_is_longer_than_the_longest_listen() -> None:
    assert RENEWAL_MARGIN_SECONDS > LISTEN_BOUND_SECONDS
