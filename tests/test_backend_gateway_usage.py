"""What a turn's rounds ask for and what its final event reports: the prefix and the usage."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from agents.backend import TurnStopKind
from agents.backend.fake_gateway import Reply, completion, tool_call, tool_round
from agents.turn import FailureCode, RoundUsage
from agents.turn_events import AssistantTextEvent, FinalEvent, ToolCallEvent, ToolResultEvent
from tests.support import gateway_turn_support
from tests.support.gateway_turn_support import a_clock, ending, without_rounds
from tests.support.provider_stream import a_chunk, a_turn_usage, an_event_stream

pytestmark = pytest.mark.integration

shop = gateway_turn_support.shop
START = datetime(2026, 11, 22, 9, 0, tzinfo=UTC)
STEP = timedelta(seconds=7)


def usage_sent(prompt_tokens: int, completion_tokens: int, **details: int) -> dict:
    """The usage object a gateway sends for a round; the keywords are its prompt token details."""
    usage: dict = {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens}
    if details:
        usage["prompt_tokens_details"] = details
    return usage


def run(shop, *replies: Reply, max_tool_calls: int = 5, now=None, clock_of=None):
    """A turn of an agent with the tools ``lookup`` and ``note`` against the scripted gateway.

    The backend's clock starts at ``START`` and moves ``STEP`` a round unless ``now`` or
    ``clock_of``, which makes a clock of the gateway, is given.
    """
    shop.add_tool("lookup")
    shop.add_tool("note")
    clock = a_clock(START, step=STEP) if now is None else now
    return shop.run(*replies, max_tool_calls=max_tool_calls, now=clock, clock_of=clock_of)


def test_the_final_event_carries_the_usage_the_gateway_sent(shop):
    sent = usage_sent(120, 9, cached_tokens=80, cache_write_tokens=25)

    events, stopped, _ = run(shop, completion("The answer.", usage=sent))

    assert stopped is None
    assert without_rounds(events) == [
        AssistantTextEvent(text="The answer."),
        FinalEvent(
            text="The answer.",
            usage=a_turn_usage(120, 9, cached_input_tokens=80, cache_write_tokens=25),
        ),
    ]


@pytest.mark.parametrize(
    "usage",
    [
        None,
        "many",
        {"prompt_tokens": 120},
        {"prompt_tokens": -1, "completion_tokens": 9},
        {"prompt_tokens": 1.5, "completion_tokens": 9},
        {"prompt_tokens": True, "completion_tokens": 9},
    ],
    ids=["none-sent", "not-an-object", "missing-count", "negative", "fractional", "boolean"],
)
def test_a_turn_whose_round_has_no_readable_usage_ends_with_no_usage_and_the_same_text(shop, usage):
    events, stopped, _ = run(shop, completion("The answer.", usage=usage))

    assert stopped is None
    assert without_rounds(events) == [
        AssistantTextEvent(text="The answer."),
        FinalEvent(text="The answer."),
    ]


def an_answer_closed_by(last_chunk: dict) -> Reply:
    """The text round ``ab``, its finish chunk, then ``last_chunk``, as the gateway streams them."""
    chunks = (a_chunk("ab"), a_chunk(finish_reason="stop"), last_chunk)
    return Reply(headers={"content-type": "text/event-stream"}, body=an_event_stream(*chunks))


def test_a_usage_chunk_without_choices_gives_the_turn_its_usage(shop):
    events, stopped, _ = run(shop, an_answer_closed_by({"usage": usage_sent(120, 9)}))

    assert stopped is None
    assert without_rounds(events)[-1] == FinalEvent(
        text="ab",
        usage=a_turn_usage(120, 9),
    )


def raw_members(body: bytes) -> dict[str, str]:
    """Each top-level member of a JSON object, as the exact text the body wrote for it."""
    text, decoder = body.decode(), json.JSONDecoder()
    members: dict[str, str] = {}
    at = text.index("{") + 1
    while True:
        at += len(text[at:]) - len(text[at:].lstrip(" ,\n"))
        if text[at] == "}":
            return members
        key, at = decoder.raw_decode(text, at)
        at = text.index(":", at) + 1
        at += len(text[at:]) - len(text[at:].lstrip(" "))
        _, end = decoder.raw_decode(text, at)
        members[key] = text[at:end]
        at = end


def test_a_second_rounds_body_begins_with_the_first_rounds_model_tools_and_messages(shop):
    schema = {
        "type": "object",
        "required": ["topic"],
        "properties": {"topic": {"type": "string", "description": "What to look up."}},
    }
    shop.add_tool("lookup", parameters=schema)
    _, stopped, gateway = shop.run(
        tool_round(tool_call("c1", "lookup", {"topic": "x"})), completion("Done.")
    )

    first, second = (raw_members(request.content) for request in gateway.requests)
    assert stopped is None
    assert second["model"] == first["model"]
    assert second["tools"] == first["tools"]
    assert first["tools"].index('"required"') < first["tools"].index('"properties"')
    assert second["messages"].startswith(first["messages"].removesuffix("]"))
    assert len(json.loads(second["messages"])) > len(json.loads(first["messages"]))
    assert all("cache_control" not in request.content.decode() for request in gateway.requests)


def test_the_final_events_usage_sums_the_usage_of_every_round(shop):
    first_round = usage_sent(100, 5, cached_tokens=0, cache_write_tokens=90)
    last_round = usage_sent(130, 8, cached_tokens=90)

    events, stopped, _ = run(
        shop,
        tool_round(tool_call("c1", "lookup", {}), usage=first_round),
        completion("Done.", usage=last_round),
    )

    assert stopped is None
    assert events[-1].usage == a_turn_usage(
        230, 13, cached_input_tokens=90, cache_write_tokens=90, requests=2
    )


@pytest.mark.parametrize(
    ("tool_rounds", "requests"),
    [(0, 1), (2, 3)],
    ids=["no-tool-round", "two-tool-rounds"],
)
def test_the_final_events_usage_counts_one_request_per_round(shop, tool_rounds, requests):
    rounds = [
        tool_round(tool_call(f"c{number}", "lookup", {}), usage=usage_sent(100, 5))
        for number in range(tool_rounds)
    ]

    events, stopped, _ = run(shop, *rounds, completion("Done.", usage=usage_sent(100, 5)))

    assert stopped is None
    assert events[-1].usage == a_turn_usage(100 * requests, 5 * requests, requests=requests)


@pytest.mark.parametrize(
    ("first", "last"),
    [
        (None, usage_sent(130, 8)),
        (usage_sent(100, 5), None),
        (usage_sent(100, 5), {"prompt_tokens": -1}),
    ],
    ids=["first-round-has-none", "last-round-has-none", "last-round-unreadable"],
)
def test_a_turn_with_a_round_that_has_no_usage_ends_with_no_usage(shop, first, last):
    events, stopped, _ = run(
        shop,
        tool_round(tool_call("c1", "lookup", {}), usage=first),
        completion("Done.", usage=last),
    )

    assert stopped is None
    assert without_rounds(events)[-1] == FinalEvent(text="Done.")


def test_a_turn_that_stops_after_a_paid_round_yields_what_it_yields_without_usage(shop):
    events, stopped, _ = run(
        shop,
        tool_round(tool_call("c1", "lookup", {}), usage=usage_sent(100, 5)),
        tool_round(tool_call("c2", "lookup", {}), usage=usage_sent(130, 8)),
        max_tool_calls=1,
    )

    assert ending(stopped) == (TurnStopKind.FAILED, FailureCode.LIMIT_EXCEEDED)
    assert [type(event) for event in events] == [ToolCallEvent, ToolResultEvent]


def test_each_round_is_reported_with_the_start_its_request_was_opened_at_and_its_own_usage(shop):
    first_round = usage_sent(100, 5, cached_tokens=0, cache_write_tokens=100)
    last_round = usage_sent(10, 8, cached_tokens=0, cache_write_tokens=10)
    last_round["prompt_tokens_details"]["cache_creation_token_details"] = {
        "ephemeral_5m_input_tokens": 0,
        "ephemeral_1h_input_tokens": 10,
    }

    events, stopped, _ = run(
        shop,
        tool_round(tool_call("c1", "lookup", {}), usage=first_round),
        completion("Done.", usage=last_round),
    )

    final = events[-1]
    assert stopped is None
    assert final.rounds == (
        RoundUsage(
            started_at=START,
            usage=a_turn_usage(100, 5, cache_write_tokens=100),
        ),
        RoundUsage(
            started_at=START + STEP,
            usage=a_turn_usage(10, 8, cache_write_tokens=10, cache_write_1h_tokens=10),
        ),
    )
    assert final.usage == a_turn_usage(
        110, 13, cache_write_tokens=110, cache_write_1h_tokens=10, requests=2
    )
    assert final.rounds[-1].usage.input_tokens == 10


def test_each_round_starts_before_its_request_is_sent(shop):
    def hours_by_requests_sent(gateway):
        return lambda: START + timedelta(hours=len(gateway.requests))

    events, stopped, _ = run(
        shop,
        tool_round(tool_call("c1", "lookup", {})),
        completion("Done."),
        clock_of=hours_by_requests_sent,
    )

    assert stopped is None
    assert [each.started_at for each in events[-1].rounds] == [
        START,
        START + timedelta(hours=1),
    ]


def test_a_round_without_usage_is_reported_as_such_and_leaves_the_turns_usage_unset(shop):
    events, stopped, _ = run(
        shop,
        tool_round(tool_call("c1", "lookup", {}), usage=usage_sent(100, 5)),
        completion("Done."),
    )

    final = events[-1]
    assert stopped is None
    assert final.usage is None
    assert [each.usage for each in final.rounds] == [a_turn_usage(100, 5), None]


def test_a_clock_that_reads_a_naive_time_fails_the_turn_with_no_naive_start(shop):
    with pytest.raises(ValidationError):
        run(shop, completion("Hi"), now=lambda: datetime(2026, 11, 22, 9))


def test_a_clock_in_another_zone_gives_the_start_in_utc(shop):
    zone = timezone(timedelta(hours=2))

    events, _, _ = run(shop, completion("Hi"), now=lambda: START.astimezone(zone))

    assert events[-1].rounds[0].started_at.utcoffset() == timedelta(0)
    assert events[-1].rounds[0].started_at == START
