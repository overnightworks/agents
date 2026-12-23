"""The reader that fetches platform's sharing list from a real loopback server."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

import pytest
import trustme
from logline.testing import LogStream

from agents.config import SharingSource
from agents.sharing import (
    SHARING_LIST_MARGIN,
    SHARING_POLL_INTERVAL,
    Admission,
    SharingListRefusal,
    is_public,
    shares_with_agents,
)
from agents.sharing_fetch import SharingReader, SharingRoundFailure
from agents.turn import Principal
from tests.support.gateway_turn_support import authority_file, server_context
from tests.support.served_answer import ServedAnswer, serving_answer
from tests.support.served_sharing_list import ISSUER, sharing_body
from tests.support.virtual_time import in_virtual_time
from tests.support.waiting import until

pytestmark = pytest.mark.integration

START = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
ADA = Principal(iss=ISSUER, sub="ada")
EVERY = SHARING_POLL_INTERVAL.total_seconds()
serving_sharing_list = partial(serving_answer, "/sharing.json")


class ReaderClock:
    """The reader's clock, which a test moves by whole seconds beside the loop's virtual time."""

    def __init__(self) -> None:
        self.now = START
        self.fails_next = False

    def __call__(self) -> datetime:
        if self.fails_next:
            self.fails_next = False
            raise RuntimeError("the clock broke")
        return self.now

    def valid_for(self, seconds: float, **changes: object) -> bytes:
        return sharing_body(valid_until=self.now + timedelta(seconds=seconds), **changes)

    async def elapse(self, seconds: int) -> None:
        for _ in range(seconds):
            await asyncio.sleep(1)
            self.now += timedelta(seconds=1)


@contextlib.asynccontextmanager
async def reading(
    served: ServedAnswer,
    clock: ReaderClock,
    every: timedelta | None = None,
    ca_file: Path | None = None,
) -> AsyncIterator[SharingReader]:
    source = SharingSource(url=served.url, ca_file=ca_file)
    reader = (
        SharingReader(source, issuer=ISSUER, clock=clock)
        if every is None
        else SharingReader(source, issuer=ISSUER, every=every, clock=clock)
    )
    async with reader.running():
        yield reader


def admission(reader: SharingReader, clock: ReaderClock) -> Admission:
    return shares_with_agents(reader.current(), [ADA], clock.now, unidentified=0)


def refusals(log_lines: LogStream) -> list[tuple[object, ...]]:
    return [(line["reason"], line["level"]) for line in log_lines.events("sharing_list.refused")]


@pytest.mark.parametrize(
    ("served_as", "elapsed", "expected", "refused", "received"),
    [
        pytest.param(
            lambda clock: (clock.valid_for(30), 200),
            0,
            Admission.ADMITTED,
            [],
            1,
            id="a fresh list admits the person who said yes",
        ),
        pytest.param(
            lambda clock: (clock.valid_for(10), 200),
            15,
            Admission.NO_LIST,
            [("expired", "warning")],
            1,
            id="the same list after its valid_until is no list",
        ),
        pytest.param(
            lambda clock: (clock.valid_for(30, version=2), 200),
            6,
            Admission.NO_LIST,
            [("unknown_version", "error")],
            0,
            id="a list of version 2 is no list",
        ),
        pytest.param(
            lambda clock: (b"", 503),
            6,
            Admission.NO_LIST,
            [("status", "warning")],
            0,
            id="no list yet, as platform answers before its first read",
        ),
        pytest.param(
            lambda clock: (b"", 404),
            6,
            Admission.NO_LIST,
            [("status", "warning")],
            0,
            id="a missing list",
        ),
    ],
)
def test_sharing_reader_against_served_list(
    served_as: Callable[[ReaderClock], tuple[bytes, int]],
    elapsed: int,
    expected: Admission,
    refused: list[tuple[object, ...]],
    received: int,
    log_lines: LogStream,
) -> None:
    """CALLING-70, CALLING-71 and CALLING-90: what the reader answers from what is served."""

    async def scenario() -> tuple[Admission, bool | None, bool]:
        clock = ReaderClock()
        body, status = served_as(clock)
        async with serving_sharing_list(body, status) as served:
            async with reading(served, clock) as reader:
                await clock.elapse(elapsed)
                held = reader.current()
                public = None if held is None else is_public(held, [ADA], clock.now)
                return admission(reader, clock), public, reader.awaits_first_list

    answered, public, awaits_first_list = in_virtual_time(scenario())

    assert (answered, public) == (expected, True if expected is Admission.ADMITTED else None)
    assert refusals(log_lines) == refused
    assert len(log_lines.events("sharing_list.received")) == received
    assert awaits_first_list is (received == 0)


@dataclass(frozen=True)
class Scene:
    served: ServedAnswer
    other: ServedAnswer
    clock: ReaderClock


def _redirect(scene: Scene) -> None:
    scene.served.status = 302
    scene.served.location = scene.other.url


def _hold_the_answer(scene: Scene) -> None:
    scene.served.release = asyncio.Event()


def _serve(body: Callable[[ReaderClock], bytes]) -> Callable[[Scene], None]:
    def serve(scene: Scene) -> None:
        scene.served.body = body(scene.clock)

    return serve


def _answer_with(status: int) -> Callable[[Scene], None]:
    def answer(scene: Scene) -> None:
        scene.served.status = status

    return answer


@pytest.mark.parametrize(
    ("break_it", "reason", "level", "field"),
    [
        pytest.param(_answer_with(503), "status", "warning", ("status", 503), id="a 503"),
        pytest.param(_answer_with(404), "status", "warning", ("status", 404), id="a 404"),
        pytest.param(_redirect, "status", "warning", ("status", 302), id="a redirect to a list"),
        pytest.param(
            lambda scene: scene.served.stop(), "unreachable", "warning", None, id="a stopped server"
        ),
        pytest.param(_hold_the_answer, "timeout", "warning", None, id="an answer held too long"),
        pytest.param(_serve(lambda clock: b"not json"), "malformed", "error", None, id="not JSON"),
        pytest.param(
            _serve(lambda clock: clock.valid_for(30, version=2)),
            "unknown_version",
            "error",
            None,
            id="version 2",
        ),
        pytest.param(
            _serve(lambda clock: clock.valid_for(600)),
            "beyond_margin",
            "error",
            None,
            id="a list valid far beyond the margin",
        ),
        pytest.param(
            _serve(lambda clock: clock.valid_for(-1)),
            "expired",
            "warning",
            None,
            id="a list already past its valid_until",
        ),
        pytest.param(
            _serve(lambda clock: clock.valid_for(30, issuer="https://elsewhere.test")),
            "other_issuer",
            "error",
            None,
            id="the list of another issuer",
        ),
    ],
)
def test_a_failed_round_keeps_the_last_good_list_until_it_expires_calling_71(
    break_it: Callable[[Scene], None],
    reason: str,
    level: str,
    field: tuple[str, object] | None,
    log_lines: LogStream,
) -> None:
    """CALLING-71, CALLING-90 and LINE-43: a failed round keeps the list and writes one refused
    line."""

    async def scenario() -> tuple[object, object, object, bool, ServedAnswer]:
        clock = ReaderClock()
        async with (
            serving_sharing_list(clock.valid_for(50)) as served,
            serving_sharing_list(clock.valid_for(50, agents=[])) as other,
        ):
            async with reading(served, clock) as reader:
                held = reader.current()
                break_it(Scene(served, other, clock))
                await clock.elapse(12)
                kept = reader.current()
                await clock.elapse(40)
                return held, kept, reader.current(), reader.awaits_first_list, other

    held, kept, after_expiry, awaits_first_list, other = in_virtual_time(scenario())

    assert held is not None
    assert kept is held
    assert after_expiry is None
    assert awaits_first_list is False
    assert other.requests == 0
    (refused,) = log_lines.events("sharing_list.refused")
    assert (refused["reason"], refused["level"]) == (reason, level)
    assert refused.get("status") == (field[1] if field else None)
    assert ("error_type" in refused) == (reason == "unreachable")
    assert len(log_lines.events("sharing_list.received")) == 1


@pytest.mark.parametrize(
    ("margin_past_fetch", "taken"),
    [
        pytest.param(SHARING_LIST_MARGIN, True, id="exactly the margin"),
        pytest.param(
            SHARING_LIST_MARGIN + timedelta(microseconds=1), False, id="a microsecond more"
        ),
    ],
)
def test_a_list_valid_exactly_the_margin_past_its_fetch_is_taken_and_one_microsecond_more_refused(
    margin_past_fetch: timedelta, taken: bool, log_lines: LogStream
) -> None:
    async def scenario() -> bool:
        clock = ReaderClock()
        body = sharing_body(valid_until=clock.now + margin_past_fetch)
        async with serving_sharing_list(body) as served:
            async with reading(served, clock) as reader:
                return reader.current() is not None

    assert in_virtual_time(scenario()) is taken
    assert refusals(log_lines) == ([] if taken else [("beyond_margin", "error")])


def test_a_newly_served_list_replaces_the_held_one_within_every(log_lines: LogStream) -> None:
    """CALLING-70: a person who said yes and then no is no longer known yes at the next read."""

    async def scenario() -> tuple[Admission, Admission]:
        clock = ReaderClock()
        async with serving_sharing_list(clock.valid_for(30)) as served:
            async with reading(served, clock) as reader:
                before = admission(reader, clock)
                served.body = clock.valid_for(30, agents=[])
                await until(lambda: admission(reader, clock) is not before, seconds=EVERY + 1)
                return before, admission(reader, clock)

    assert in_virtual_time(scenario()) == (Admission.ADMITTED, Admission.NOT_KNOWN_YES)


def test_a_good_list_replaces_the_held_one_even_when_it_ends_sooner() -> None:
    async def scenario() -> tuple[datetime, datetime]:
        clock = ReaderClock()
        async with serving_sharing_list(clock.valid_for(50)) as served:
            async with reading(served, clock) as reader:
                first = reader.current()
                served.body = clock.valid_for(20)
                await clock.elapse(6)
                later = reader.current()
                assert first is not None
                assert later is not None
                return first.valid_until, later.valid_until

    first, later = in_virtual_time(scenario())

    assert later == first - timedelta(seconds=30)


def test_a_failed_first_round_starts_the_block_with_no_list_and_a_later_round_takes_it() -> None:
    async def scenario() -> tuple[tuple[bool, bool], tuple[bool, bool]]:
        clock = ReaderClock()
        async with serving_sharing_list(b"", 503) as served:
            async with reading(served, clock) as reader:
                at_the_start = (reader.current() is None, reader.awaits_first_list)
                served.status = 200
                served.body = clock.valid_for(30)
                await until(lambda: reader.current() is not None, seconds=EVERY + 1)
                return at_the_start, (reader.current() is not None, reader.awaits_first_list)

    assert in_virtual_time(scenario()) == ((True, True), (True, False))


def test_an_https_list_is_trusted_through_the_configured_ca_file_alone(tmp_path: Path) -> None:
    served_authority, other_authority = trustme.CA(), trustme.CA()
    served_file = authority_file(served_authority, tmp_path, "served")
    other_file = authority_file(other_authority, tmp_path, "other")

    async def current_through(ca_file: Path) -> bool:
        clock = ReaderClock()
        context = server_context(served_authority)
        async with serving_sharing_list(clock.valid_for(30), tls=context) as served:
            async with reading(served, clock, ca_file=ca_file) as reader:
                return reader.current() is not None

    assert in_virtual_time(current_through(served_file)) is True
    assert in_virtual_time(current_through(other_file)) is False


def test_a_reader_that_never_ran_answers_no_list() -> None:
    reader = SharingReader(SharingSource(url="http://people-sharing/sharing.json"), issuer=ISSUER)

    assert reader.current() is None
    assert reader.awaits_first_list is True
    assert reader.dead is False


@pytest.mark.parametrize(
    "every",
    [
        pytest.param(
            SHARING_POLL_INTERVAL + timedelta(seconds=1), id="above the format's interval"
        ),
        pytest.param(timedelta(0), id="zero"),
        pytest.param(timedelta(seconds=-1), id="negative"),
    ],
)
def test_an_interval_above_the_formats_or_not_above_zero_is_refused(every: timedelta) -> None:
    with pytest.raises(ValueError, match="every"):
        SharingReader(
            SharingSource(url="http://people-sharing/sharing.json"), issuer=ISSUER, every=every
        )


@pytest.mark.parametrize(
    ("every", "bound"),
    [
        pytest.param(timedelta(seconds=2), 2, id="a shorter interval keeps its own rhythm"),
        pytest.param(None, 5, id="the default interval holds the format's 5 seconds"),
    ],
)
def test_each_round_starts_no_later_than_every_after_the_previous_one_started(
    every: timedelta | None, bound: int
) -> None:
    """CALLING-70: the reader fetches at least every 5 seconds."""

    async def scenario() -> list[float]:
        clock = ReaderClock()
        async with serving_sharing_list(clock.valid_for(30)) as served:
            async with reading(served, clock, every=every):
                await clock.elapse(20)
            return served.arrivals

    arrivals = in_virtual_time(scenario())

    gaps = [later - earlier for earlier, later in zip(arrivals, arrivals[1:], strict=False)]
    assert (len(gaps) >= 20 // bound - 1, max(gaps) <= bound) == (True, True)


def test_a_round_cut_at_every_does_not_delay_the_next_one() -> None:
    async def scenario() -> list[float]:
        clock = ReaderClock()
        async with serving_sharing_list(clock.valid_for(30)) as served:
            served.release = asyncio.Event()
            async with reading(served, clock, every=timedelta(seconds=3)):
                await clock.elapse(10)
            return served.arrivals

    arrivals = in_virtual_time(scenario())

    gaps = [later - earlier for earlier, later in zip(arrivals, arrivals[1:], strict=False)]
    assert (len(arrivals) > 1, max(gaps) <= 3) == (True, True)


def test_the_same_failure_twice_writes_one_line_and_a_recovery_one_received(
    log_lines: LogStream,
) -> None:
    """LINE-44: a good round that follows a failure writes one received line."""

    async def scenario() -> None:
        clock = ReaderClock()
        async with serving_sharing_list(clock.valid_for(50)) as served:
            async with reading(served, clock):
                served.status = 503
                await clock.elapse(16)
                served.status = 404
                await clock.elapse(11)
                served.status = 200
                await clock.elapse(6)

    in_virtual_time(scenario())

    assert refusals(log_lines) == [("status", "warning")]
    assert [line["level"] for line in log_lines.events("sharing_list.received")] == ["info"] * 2


def test_another_reason_than_the_previous_rounds_writes_its_own_line(log_lines: LogStream) -> None:
    async def scenario() -> None:
        clock = ReaderClock()
        async with serving_sharing_list(b"not json") as served:
            async with reading(served, clock):
                served.body = clock.valid_for(30, version=2)
                await clock.elapse(6)

    in_virtual_time(scenario())

    assert refusals(log_lines) == [("malformed", "error"), ("unknown_version", "error")]


def test_every_refusal_of_the_parse_is_a_failure_of_a_round() -> None:
    assert {each.value for each in SharingListRefusal} <= {
        each.value for each in SharingRoundFailure
    }


def test_an_unexpected_exception_of_a_later_round_ends_the_service_and_the_list_ages_out(
    log_lines: LogStream,
) -> None:
    """LINE-45: the polling ends with one error line, and the list ages out by its expiry."""

    async def scenario() -> tuple[bool, bool, bool, bool, int]:
        clock = ReaderClock()
        async with serving_sharing_list(clock.valid_for(50)) as served:
            async with reading(served, clock) as reader:
                clock.fails_next = True
                await clock.elapse(6)
                dead = reader.dead
                requests = served.requests
                await clock.elapse(10)
                still_answering = reader.current() is not None
                no_more_rounds = served.requests == requests
                await clock.elapse(40)
                return dead, still_answering, no_more_rounds, reader.current() is None, requests

    dead, still_answering, no_more_rounds, aged_out, _ = in_virtual_time(scenario())

    assert (dead, still_answering, no_more_rounds, aged_out) == (True, True, True, True)
    (stopped,) = log_lines.events("sharing_reader.stopped")
    assert (stopped["level"], stopped["error_type"]) == ("error", "RuntimeError")
    assert "the clock broke" in stopped["exception"]


def test_an_unexpected_exception_of_the_first_round_reaches_the_host() -> None:
    async def scenario() -> None:
        clock = ReaderClock()
        clock.fails_next = True
        async with serving_sharing_list(b"") as served:
            async with reading(served, clock):
                pytest.fail("the block must not run")

    first_round = scenario()
    with pytest.raises(RuntimeError, match="the clock broke"):
        in_virtual_time(first_round)


def test_leaving_the_block_sends_no_further_request() -> None:
    async def scenario() -> tuple[int, int]:
        clock = ReaderClock()
        async with serving_sharing_list(clock.valid_for(30)) as served:
            async with reading(served, clock):
                await clock.elapse(6)
            at_the_exit = served.requests
            await clock.elapse(20)
            return at_the_exit, served.requests

    at_the_exit, later = in_virtual_time(scenario())

    assert (at_the_exit > 1, later) == (True, at_the_exit)


def test_leaving_the_block_cancels_the_round_in_flight() -> None:
    async def scenario() -> float:
        loop = asyncio.get_running_loop()
        clock = ReaderClock()
        async with serving_sharing_list(clock.valid_for(30)) as served:
            async with reading(served, clock):
                served.release = asyncio.Event()
                await clock.elapse(6)
                before_the_exit = loop.time()
            return loop.time() - before_the_exit

    assert in_virtual_time(scenario()) == 0


def test_a_second_concurrent_running_is_refused_and_a_later_one_runs() -> None:
    async def scenario() -> bool:
        clock = ReaderClock()
        async with serving_sharing_list(clock.valid_for(30)) as served:
            async with reading(served, clock) as reader:
                second_running = reader.running()
                body_ran = False
                with pytest.raises(RuntimeError, match="already running"):
                    async with second_running:
                        body_ran = True
                assert not body_ran
            async with reader.running():
                return reader.current() is not None

    assert in_virtual_time(scenario()) is True


def test_no_line_carries_a_sub_the_issuer_or_the_body(log_lines: LogStream) -> None:
    async def scenario() -> None:
        clock = ReaderClock()
        async with serving_sharing_list(clock.valid_for(50, agents=["sub-of-ada"])) as served:
            async with reading(served, clock):
                for broken in (
                    clock.valid_for(30, agents=["sub-of-bob"], issuer="https://elsewhere.test"),
                    clock.valid_for(30, agents=["sub-of-eve"], version=2),
                ):
                    served.body = broken
                    await clock.elapse(6)

    in_virtual_time(scenario())

    assert {"sharing_list.refused", "sharing_list.received"} <= {
        line["event"] for line in log_lines.all()
    }
    for secret in ("sub-of-ada", "sub-of-bob", "sub-of-eve", ISSUER, "elsewhere.test"):
        log_lines.assert_no_secret(secret)
