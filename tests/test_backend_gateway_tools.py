"""``GatewayBackend`` running an app's hand tools: the rows of the tool-loop matrix (M-L2)."""

from __future__ import annotations

import asyncio
import base64
import contextlib
from collections import UserString
from types import SimpleNamespace

import pytest

from agents.backend import TurnStopKind, TurnStopped
from agents.backend.fake_gateway import (
    FakeGateway,
    Reply,
    completion,
    tool_call,
    tool_round,
)
from agents.backend.gateway import GatewayBackend
from agents.tools import (
    ToolEffect,
    ToolOutcome,
)
from agents.turn import (
    MAX_EVENT_BYTES,
    MAX_TOOL_INPUT_DEPTH,
    TOOL_IMAGE_MEDIA_TYPE,
    TOOL_RESULT_TOO_LARGE_TEXT,
    FailureCode,
    RejectionCode,
)
from agents.turn_events import (
    AssistantTextEvent,
    FinalEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from tests.support.gateway_turn_support import (
    TURN_BUDGET_SECONDS,
    a_tool_request,
    answering,
    ending,
    sent,
    shop_turn,
    without_rounds,
)
from tests.support.provider_stream import a_person, a_turn_usage, usage_sent
from tests.support.tool_images import a_tool_image

pytestmark = pytest.mark.integration


PROVIDER_ERROR = (TurnStopKind.FAILED, FailureCode.PROVIDER_ERROR)
LIMIT_EXCEEDED = (TurnStopKind.FAILED, FailureCode.LIMIT_EXCEEDED)
BUSY = (TurnStopKind.REFUSED, RejectionCode.BUSY)


def a_seeing_answer(text: str, image, *, is_error: bool = False):
    """The answer of a tool that lets the agent see."""

    async def answer() -> ToolOutcome:
        return ToolOutcome(text, is_error=is_error, image=image)

    return answer


def read_data_url(url: str) -> tuple[str, bytes]:
    """The media type and the bytes a ``data:`` URL carries."""
    head, payload = url.removeprefix("data:").split(",", 1)
    media_type, encoding = head.split(";")
    assert encoding == "base64"
    return media_type, base64.b64decode(payload, validate=True)


def test_one_round_runs_the_call_then_the_answer_follows(shop):
    shop.add_tool("lookup")

    events, stopped, gateway = shop.run(
        tool_round(tool_call("c1", "lookup", {"topic": "x"})), completion("Done.")
    )

    assert stopped is None
    assert without_rounds(events) == [
        ToolCallEvent(tool_use_id="c1", name="lookup", input={"topic": "x"}),
        ToolResultEvent(tool_use_id="c1", content="noted", is_error=False),
        AssistantTextEvent(text="Done."),
        FinalEvent(text="Done."),
    ]
    assert [(name, arguments) for name, _, arguments in shop.seen] == [("lookup", {"topic": "x"})]
    assert shop.seen[0][1] == a_person().principal
    follow_up = sent(gateway, 1)["messages"][-2:]
    assert follow_up[0]["tool_calls"][0]["id"] == "c1"
    assert follow_up[1] == {"role": "tool", "tool_call_id": "c1", "content": "noted"}


def test_two_rounds_run_both_calls_before_the_answer(shop):
    shop.add_tool("lookup")

    events, stopped, gateway = shop.run(
        tool_round(tool_call("c1", "lookup", {})),
        tool_round(tool_call("c2", "lookup", {})),
        completion("Done."),
    )

    assert stopped is None
    assert [type(event) for event in events] == [
        ToolCallEvent,
        ToolResultEvent,
        ToolCallEvent,
        ToolResultEvent,
        AssistantTextEvent,
        FinalEvent,
    ]
    assert len(gateway.requests) == 3


def test_two_calls_in_one_round_run_in_order_each_between_its_events(shop):
    shop.add_tool("first")
    shop.add_tool("second")

    events, _, _ = shop.run(
        tool_round(tool_call("c1", "first", {}), tool_call("c2", "second", {})), completion("ok")
    )

    assert [(type(event), event.tool_use_id) for event in events[:4]] == [
        (ToolCallEvent, "c1"),
        (ToolResultEvent, "c1"),
        (ToolCallEvent, "c2"),
        (ToolResultEvent, "c2"),
    ]
    assert [name for name, _, _ in shop.seen] == ["first", "second"]


def asks_for_the_end(text: str = "seated", **changes) -> ToolOutcome:
    return ToolOutcome(text, is_error=False, ends_turn=True, **changes)


@pytest.mark.parametrize(
    "outcome",
    [asks_for_the_end(), asks_for_the_end("", image=a_tool_image())],
    ids=["text", "image"],
)
def test_a_tool_answer_that_ends_the_turn_sends_no_further_request_and_the_turn_is_answered(
    shop, outcome
):
    shop.add_tool("lookup", answer=answering(outcome))

    events, stopped, gateway = shop.run(
        tool_round(
            tool_call("c1", "lookup", {"topic": "x"}),
            content="Looking.",
            usage=usage_sent(100, 5),
        ),
        completion("never sent"),
    )

    assert stopped is None
    assert without_rounds(events) == [
        AssistantTextEvent(text="Looking."),
        ToolCallEvent(tool_use_id="c1", name="lookup", input={"topic": "x"}),
        ToolResultEvent(
            tool_use_id="c1", content=outcome.content, is_error=False, image=outcome.image
        ),
        FinalEvent(text="", usage=a_turn_usage(100, 5)),
    ]
    assert [each.usage for each in events[-1].rounds] == [a_turn_usage(100, 5)]
    assert len(gateway.requests) == 1


def test_a_tool_answer_that_ends_the_turn_after_two_rounds_reports_both_requests(shop):
    shop.add_tool("lookup", answer=answering(ToolOutcome("noted", False), asks_for_the_end()))

    events, stopped, gateway = shop.run(
        tool_round(tool_call("c1", "lookup", {}), usage=usage_sent(100, 5)),
        tool_round(tool_call("c2", "lookup", {}), usage=usage_sent(130, 8)),
        completion("never sent"),
    )

    assert stopped is None
    assert [type(event) for event in events] == [
        ToolCallEvent,
        ToolResultEvent,
        ToolCallEvent,
        ToolResultEvent,
        FinalEvent,
    ]
    assert events[-1].text == ""
    assert events[-1].files == ()
    assert events[-1].usage == a_turn_usage(230, 13, requests=2)
    assert [each.usage for each in events[-1].rounds] == [
        a_turn_usage(100, 5),
        a_turn_usage(130, 8),
    ]
    assert len(gateway.requests) == 2


@pytest.mark.parametrize(
    ("answers", "calls"),
    [
        ([asks_for_the_end(), ToolOutcome("plain", False)], 2),
        ([ToolOutcome("failed", True), asks_for_the_end()], 2),
        ([ToolOutcome("failed", True, ends_turn=True)], 1),
        ([asks_for_the_end("a" * (MAX_EVENT_BYTES + 1))], 1),
        ([asks_for_the_end(), RuntimeError("raised")], 2),
        ([asks_for_the_end()], 2),
    ],
    ids=[
        "only-an-earlier-answer-asks",
        "an-other-answer-is-an-error",
        "the-asking-answer-is-an-error",
        "the-asking-answer-is-over-the-bound",
        "a-later-handler-raises",
        "one-call-per-reply-left-a-call-unrun",
    ],
)
def test_the_turn_goes_on_when_the_round_is_not_one_whose_last_answer_alone_asks_for_the_end(
    shop, answers, calls
):
    shop.add_tool("lookup", answer=answering(*answers))

    events, stopped, gateway = shop.run(
        tool_round(*(tool_call(f"c{number}", "lookup", {}) for number in range(calls))),
        completion("Done."),
        one_call_per_reply=len(answers) < calls,
    )

    assert stopped is None
    assert without_rounds(events)[-1] == FinalEvent(text="Done.")
    assert len(gateway.requests) == 2


_NESTED_PAST_THE_DEPTH = '{"a": ' + "[" * MAX_TOOL_INPUT_DEPTH + "]" * MAX_TOOL_INPUT_DEPTH + "}"


@pytest.mark.parametrize(
    "bad_round",
    [
        tool_round(tool_call("c1", "lookup", {}), tool_call("c2", "unoffered", {})),
        tool_round(tool_call("c1", "lookup", "{not json")),
        tool_round(tool_call("c1", "lookup", "[]")),
        tool_round(tool_call("c1", "lookup", _NESTED_PAST_THE_DEPTH)),
        tool_round(tool_call("c1", "lookup", '{"a": NaN}')),
        tool_round(tool_call("c1", "lookup", '{"a": "\\ud800"}')),
        tool_round(tool_call("c1", "lookup", {}), tool_call("c1", "lookup", {})),
        tool_round(),
        tool_round(tool_call("\ud800", "lookup", {})),
        tool_round(tool_call("c1", "lookup", {}), tool_call("\ud800", "lookup", {})),
        tool_round(tool_call("c1", "lookup", {}), content="lone \ud800 surrogate"),
    ],
    ids=[
        "unoffered",
        "not-json",
        "not-an-object",
        "arguments-nested-past-the-depth",
        "arguments-not-finite",
        "arguments-lone-surrogate",
        "duplicate-id",
        "no-calls",
        "surrogate-id",
        "surrogate-id-second-call",
        "surrogate-content",
    ],
)
def test_a_round_that_is_not_whole_runs_nothing_and_shows_nothing(shop, bad_round):
    shop.add_tool("lookup", effect=ToolEffect.SIDE_EFFECTING)

    events, stopped, gateway = shop.run(bad_round, completion("never"))

    assert ending(stopped) == PROVIDER_ERROR
    assert (shop.seen, events, len(gateway.requests)) == ([], [], 1)


def test_a_call_to_a_tool_the_agent_did_not_select_is_refused(shop):
    shop.add_tool("lookup")
    shop.add_tool("erase", effect=ToolEffect.SIDE_EFFECTING)

    events, stopped, _ = shop.run(
        tool_round(tool_call("c1", "erase", {})), completion("never"), selected=("lookup",)
    )

    assert (ending(stopped), shop.seen, events) == (PROVIDER_ERROR, [], [])


def test_an_error_outcome_reaches_the_model_and_the_turn_goes_on(shop):
    async def failing() -> ToolOutcome:
        return ToolOutcome("no such note", is_error=True)

    shop.add_tool("lookup", answer=failing)

    events, stopped, gateway = shop.run(
        tool_round(tool_call("c1", "lookup", {})), completion("Sorry.")
    )

    assert stopped is None
    assert events[1] == ToolResultEvent(tool_use_id="c1", content="no such note", is_error=True)
    assert "no such note" in sent(gateway, 1)["messages"][-1]["content"]
    assert without_rounds(events)[-1] == FinalEvent(text="Sorry.")


def test_the_model_reads_an_error_outcome_differently_from_a_success_of_the_same_text(shop):
    shop.add_tool(
        "lookup",
        answer=answering(ToolOutcome("same", is_error=True), ToolOutcome("same", is_error=False)),
    )

    _, _, gateway = shop.run(
        tool_round(tool_call("c1", "lookup", {})),
        tool_round(tool_call("c2", "lookup", {})),
        completion("ok"),
    )

    results = [m for m in sent(gateway, 2)["messages"] if m["role"] == "tool"]
    assert results[0]["content"] != results[1]["content"]


@pytest.mark.parametrize(
    "unusable",
    [
        ToolOutcome("bad \udc80 name", is_error=False),
        ToolOutcome(UserString("ok"), is_error=False),
        None,
        ToolOutcome("ok", is_error=None),
        ToolOutcome("ok", is_error="maybe"),
        SimpleNamespace(content="done"),
        ToolOutcome("ok", is_error=False, ends_turn="yes"),
    ],
    ids=[
        "lone-surrogate",
        "content-not-text",
        "no-outcome",
        "error-flag-none",
        "error-flag-text",
        "no-error-flag",
        "end-flag-text",
    ],
)
def test_an_unusable_outcome_of_a_side_effecting_handler_is_an_error_and_the_turn_goes_on(
    shop, unusable
):
    """HOST-4: a handler's unusable outcome is an error to the model and the turn goes on."""

    async def answer() -> ToolOutcome:
        return unusable

    shop.add_tool("write", effect=ToolEffect.SIDE_EFFECTING, answer=answer)

    events, stopped, _ = shop.run(
        tool_round(tool_call("c1", "write", {})), Reply(429), max_tool_calls=3
    )

    assert len(shop.seen) == 1
    assert [type(event) for event in events] == [ToolCallEvent, ToolResultEvent]
    assert events[1].is_error
    assert ending(stopped) == BUSY


def test_a_raising_handler_is_a_failed_call_naming_its_class_only_and_the_model_gets_an_error(
    shop, log_lines
):
    """LINE-4: a raising handler is a failed line naming its class."""

    async def raising() -> ToolOutcome:
        raise KeyError("secret-note-title")

    shop.add_tool("lookup", answer=raising)

    events, stopped, gateway = shop.run(
        tool_round(tool_call("c1", "lookup", {})), completion("Sorry.")
    )

    assert stopped is None
    assert events[1].is_error
    (ended,) = log_lines.events("tool_call.ended")
    assert (ended["outcome"], ended["level"], ended["error_type"]) == (
        "failed",
        "warning",
        "KeyError",
    )
    assert (ended["tool_name"], ended["tool_call_id"]) == ("lookup", "c1")
    assert "secret-note-title" not in events[1].content
    assert "secret-note-title" not in gateway.requests[1].content.decode()
    assert "secret-note-title" not in log_lines.text()
    assert "Traceback" not in log_lines.text()
    assert "exception" not in ended


def test_a_handler_that_refuses_the_turn_ends_it_with_that_exception_and_no_further_round(
    shop, log_lines
):
    """LINE-6: a handler's refusal of the turn is a refused line."""
    ran = []
    refusal = TurnStopped(
        TurnStopKind.REFUSED, RejectionCode.BUSY, retry_after_s=7, detail="credentials"
    )

    async def refusing() -> ToolOutcome:
        raise refusal

    async def later() -> ToolOutcome:
        ran.append("later")
        return ToolOutcome("noted", is_error=False)

    shop.add_tool("lookup", answer=refusing)
    shop.add_tool("other", answer=later)

    events, stopped, gateway = shop.run(
        tool_round(tool_call("c1", "lookup", {}), tool_call("c2", "other", {})),
        completion("never"),
    )

    assert stopped is refusal
    assert (stopped.kind, stopped.code) == (TurnStopKind.REFUSED, RejectionCode.BUSY)
    assert (stopped.retry_after_s, stopped.detail) == (7, "credentials")
    assert [type(event) for event in events] == [ToolCallEvent]
    assert ran == []
    assert len(gateway.requests) == 1
    (ended,) = log_lines.events("tool_call.ended")
    assert (ended["outcome"], ended["reason"], ended["level"]) == ("refused", "busy", "info")


def test_a_handler_that_fails_the_turn_is_a_failed_call_at_warning_and_ends_the_turn(
    shop, log_lines
):
    """LINE-7: a handler's failing of the turn is a failed warning."""
    failure = TurnStopped(TurnStopKind.FAILED, FailureCode.PROVIDER_ERROR, detail="credentials")

    async def failing() -> ToolOutcome:
        raise failure

    shop.add_tool("lookup", answer=failing)

    _, stopped, gateway = shop.run(tool_round(tool_call("c1", "lookup", {})), completion("never"))

    assert stopped is failure
    assert len(gateway.requests) == 1
    (ended,) = log_lines.events("tool_call.ended")
    assert (ended["outcome"], ended["reason"], ended["level"]) == (
        "failed",
        "provider_error",
        "warning",
    )
    assert "error_type" not in ended
    assert "credentials" not in log_lines.text()


@pytest.mark.parametrize("image", [None, a_tool_image()], ids=["text", "image"])
def test_a_returned_error_is_one_refused_line_with_the_name_and_id_never_arguments_or_content(
    shop, log_lines, image
):
    """LINE-3: a returned error is a refused line."""
    shop.add_tool("lookup", answer=a_seeing_answer("content-canary", image, is_error=True))

    shop.run(tool_round(tool_call("c1", "lookup", {"k": "argument-canary"})), completion("ok"))

    (ended,) = log_lines.events("tool_call.ended")
    assert (ended["tool_name"], ended["tool_call_id"]) == ("lookup", "c1")
    assert (ended["outcome"], ended["reason"], ended["level"]) == ("refused", "tool_error", "info")
    written = log_lines.text()
    assert "argument-canary" not in written
    assert "content-canary" not in written
    if image is not None:
        assert base64.b64encode(image.content).decode("ascii") not in written
        assert repr(image.content) not in written


def test_a_valid_result_is_one_ok_line(shop, log_lines):
    """LINE-1 and LINE-2: a valid result closes the call with one ok line."""
    shop.add_tool("lookup")

    shop.run(tool_round(tool_call("c1", "lookup", {})), completion("ok"))

    (ended,) = log_lines.events("tool_call.ended")
    assert (ended["outcome"], ended["level"]) == ("ok", "info")
    assert "reason" not in ended


@pytest.mark.parametrize(
    ("replies", "calls_run"),
    [
        ((tool_round(tool_call("c1", "lookup", {}), tool_call("c2", "lookup", {})),), 0),
        (
            (
                tool_round(tool_call("c1", "lookup", {})),
                tool_round(tool_call("c2", "lookup", {})),
            ),
            1,
        ),
    ],
    ids=["one-round", "across-rounds"],
)
def test_crossing_max_tool_calls_fails_with_limit_exceeded(shop, replies, calls_run):
    shop.add_tool("lookup")

    _, stopped, _ = shop.run(*replies, completion("never"), max_tool_calls=1)

    assert ending(stopped) == LIMIT_EXCEEDED
    assert len(shop.seen) == calls_run


def test_a_deadline_during_a_handler_cancels_it_and_ends_the_turn_at_the_limit(shop, log_lines):
    """LINE-8: a deadline during a handler is a cancelled line."""
    cancelled = []

    async def stuck() -> ToolOutcome:
        asyncio.get_running_loop().skew_seconds += TURN_BUDGET_SECONDS + 1
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.append(True)
            raise
        return ToolOutcome("never", is_error=False)

    shop.add_tool("lookup", answer=stuck)

    events, stopped, gateway = shop.run(
        tool_round(tool_call("c1", "lookup", {})), completion("never")
    )

    assert ending(stopped) == LIMIT_EXCEEDED
    assert cancelled == [True]
    assert [type(event) for event in events] == [ToolCallEvent]
    assert len(gateway.requests) == 1
    (line,) = log_lines.events("tool_call.ended")
    assert line["outcome"] == "cancelled"


def test_a_call_event_taken_past_the_deadline_starts_no_handler_and_leaves_no_record(
    shop, log_lines
):
    shop.add_tool("write", effect=ToolEffect.SIDE_EFFECTING)

    events, stopped, gateway = shop.run(
        tool_round(tool_call("c1", "write", {})),
        completion("never"),
        late_after=ToolCallEvent,
    )

    assert ending(stopped) == LIMIT_EXCEEDED
    assert (shop.seen, [type(event) for event in events], len(gateway.requests)) == (
        [],
        [ToolCallEvent],
        1,
    )
    assert log_lines.events("tool_call.ended") == []


def test_a_deadline_that_passed_while_the_app_took_the_result_event_sends_no_next_request(shop):
    shop.add_tool("write", effect=ToolEffect.SIDE_EFFECTING)

    events, stopped, gateway = shop.run(
        tool_round(tool_call("c1", "write", {})),
        completion("never"),
        late_after=ToolResultEvent,
    )

    assert ending(stopped) == LIMIT_EXCEEDED
    assert ([type(event) for event in events], len(gateway.requests)) == (
        [ToolCallEvent, ToolResultEvent],
        1,
    )


def test_a_call_id_reused_in_a_later_round_refuses_that_round_after_the_first_call_ran(
    shop,
):
    shop.add_tool("write")

    events, stopped, gateway = shop.run(
        tool_round(tool_call("c1", "write", {})),
        tool_round(tool_call("c1", "write", {})),
        completion("never"),
    )

    assert ending(stopped) == PROVIDER_ERROR
    assert len(shop.seen) == 1
    assert [type(event) for event in events] == [ToolCallEvent, ToolResultEvent]
    assert len(gateway.requests) == 2


def test_cancelling_between_a_call_and_its_result_reaches_the_caller_unchanged(shop, log_lines):
    """LINE-8: a client cancelling is a cancelled line."""
    started = asyncio.Event()

    async def stuck() -> ToolOutcome:
        started.set()
        await asyncio.Event().wait()
        return ToolOutcome("never", is_error=False)

    shop.add_tool("lookup", effect=ToolEffect.SIDE_EFFECTING, answer=stuck)
    gateway = FakeGateway(tool_round(tool_call("c1", "lookup", {})), completion("never"))
    backend = GatewayBackend(shop.config(), tools=shop.tools, transport=gateway)
    events: list = []

    async def consume() -> None:
        request = a_tool_request(shop.tools, 3)
        async with contextlib.aclosing(backend.run(request, a_person())) as stream:
            async for event in stream:
                events.append(event)

    async def cancel_while_running() -> None:
        task = asyncio.create_task(consume())
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel_while_running())

    assert [type(event) for event in events] == [ToolCallEvent]
    assert len(gateway.requests) == 1
    (line,) = log_lines.events("tool_call.ended")
    assert line["outcome"] == "cancelled"


@pytest.mark.parametrize(
    ("extra_bytes", "reaches_the_model"), [(0, True), (1, False)], ids=["at-bound", "one-over"]
)
def test_a_tool_result_over_the_event_bound_is_replaced_and_the_call_still_ran(
    shop, log_lines, extra_bytes, reaches_the_model
):
    """LINE-5: a result over the bound is a refused line."""

    async def big() -> ToolOutcome:
        return ToolOutcome("a" * (MAX_EVENT_BYTES + extra_bytes), is_error=False)

    shop.add_tool("write", effect=ToolEffect.SIDE_EFFECTING, answer=big)

    events, stopped, gateway = shop.run(
        tool_round(tool_call("c1", "write", {})), Reply(429), max_tool_calls=3
    )

    result = events[1]
    (ended,) = log_lines.events("tool_call.ended")
    expected = ("ok", None) if reaches_the_model else ("refused", "result_too_large")
    observed = (ended["outcome"], ended.get("reason"))
    assert observed == expected
    assert (result.content == "a" * MAX_EVENT_BYTES) is reaches_the_model
    assert result.is_error is (not reaches_the_model)
    assert (result.content == TOOL_RESULT_TOO_LARGE_TEXT) is (not reaches_the_model)
    assert result.content in sent(gateway, 1)["messages"][-1]["content"]
    assert len(shop.seen) == 1


def test_repeated_large_results_stop_the_turn_before_a_request_over_the_bound(shop):
    async def big() -> ToolOutcome:
        return ToolOutcome("a" * MAX_EVENT_BYTES, is_error=False)

    shop.add_tool("write", effect=ToolEffect.SIDE_EFFECTING, answer=big)

    rounds = [tool_round(tool_call(f"c{number}", "write", {})) for number in range(8)]
    events, stopped, gateway = shop.run(*rounds, max_tool_calls=100)

    assert ending(stopped) == LIMIT_EXCEEDED
    assert max(len(request.content) for request in gateway.requests) <= 4 * MAX_EVENT_BYTES
    assert len(gateway.requests) == len(shop.seen)
    assert len(events) == 2 * len(shop.seen)


def tool_messages_of(gateway, request_index: int) -> list[dict]:
    return [m for m in sent(gateway, request_index)["messages"] if m["role"] == "tool"]


def tool_message_of(gateway, request_index: int) -> dict:
    (message,) = tool_messages_of(gateway, request_index)
    return message


def test_an_image_result_reaches_the_model_as_an_image_part_inside_its_tool_message(shop):
    image = a_tool_image()
    shop.add_tool("see", answer=a_seeing_answer("a doorway", image))

    events, stopped, gateway = shop.run(
        tool_round(tool_call("c1", "see", {})), completion("A doorway.")
    )

    assert stopped is None
    assert events[1] == ToolResultEvent(tool_use_id="c1", content="a doorway", image=image)
    message = tool_message_of(gateway, 1)
    assert (message["role"], message["tool_call_id"]) == ("tool", "c1")
    image_part, text_part = message["content"]
    assert (image_part["type"], text_part) == ("image_url", {"type": "text", "text": "a doorway"})
    assert read_data_url(image_part["image_url"]["url"]) == (TOOL_IMAGE_MEDIA_TYPE, image.content)


@pytest.mark.parametrize("text", ["", " \n\t"], ids=["empty", "blank"])
def test_an_image_with_no_text_is_sent_as_the_image_part_alone(shop, text):
    image = a_tool_image()
    shop.add_tool("see", answer=a_seeing_answer(text, image))

    _, stopped, gateway = shop.run(tool_round(tool_call("c1", "see", {})), completion("ok"))

    assert stopped is None
    (image_part,) = tool_message_of(gateway, 1)["content"]
    assert image_part["type"] == "image_url"
    assert read_data_url(image_part["image_url"]["url"])[1] == image.content


def test_an_error_outcome_with_an_image_sends_the_error_text_beside_it(shop):
    shop.add_tool("see", answer=a_seeing_answer("no light", a_tool_image(), is_error=True))

    _, _, gateway = shop.run(tool_round(tool_call("c1", "see", {})), completion("ok"))

    image_part, text_part = tool_message_of(gateway, 1)["content"]
    assert image_part["type"] == "image_url"
    assert text_part == {"type": "text", "text": "Error: no light"}


def test_every_later_round_of_the_turn_resends_the_image(shop):
    shop.add_tool("see", answer=a_seeing_answer("a doorway", a_tool_image()))
    shop.add_tool("note")

    _, stopped, gateway = shop.run(
        tool_round(tool_call("c1", "see", {})),
        tool_round(tool_call("c2", "note", {})),
        completion("ok"),
    )

    assert stopped is None
    look, later_note = tool_messages_of(gateway, 2)
    assert look == tool_message_of(gateway, 1)
    assert look["content"][0]["type"] == "image_url"
    assert later_note["content"] == "noted"


@pytest.mark.parametrize(
    ("image_bytes", "text_bytes", "reaches_the_model"),
    [
        (MAX_EVENT_BYTES - 10, 10, True),
        (MAX_EVENT_BYTES - 10, 11, False),
        (MAX_EVENT_BYTES, 0, True),
    ],
    ids=["text and image at the bound", "text and image one over", "an image alone at the bound"],
)
def test_an_image_result_over_the_event_bound_is_replaced_and_the_call_still_ran(
    shop, image_bytes, text_bytes, reaches_the_model
):
    image = a_tool_image(image_bytes)
    shop.add_tool(
        "see",
        effect=ToolEffect.SIDE_EFFECTING,
        answer=a_seeing_answer("a" * text_bytes, image),
    )

    events, stopped, gateway = shop.run(
        tool_round(tool_call("c1", "see", {})), Reply(429), max_tool_calls=3
    )

    result = events[1]
    assert (result.image == image) is reaches_the_model
    assert result.is_error is (not reaches_the_model)
    assert isinstance(tool_message_of(gateway, 1)["content"], list) is reaches_the_model
    assert len(shop.seen) == 1


def test_two_full_size_images_and_a_third_stop_the_turn_before_a_request_over_the_bound(shop):
    shop.add_tool(
        "see",
        effect=ToolEffect.SIDE_EFFECTING,
        answer=a_seeing_answer("", a_tool_image(MAX_EVENT_BYTES)),
    )

    rounds = [tool_round(tool_call(f"c{number}", "see", {})) for number in range(5)]
    _, stopped, gateway = shop.run(*rounds, max_tool_calls=100)

    assert ending(stopped) == LIMIT_EXCEEDED
    assert len(shop.seen) == 3
    assert len(gateway.requests) == 3
    assert max(len(request.content) for request in gateway.requests) <= 4 * MAX_EVENT_BYTES


def test_a_selected_tool_without_a_handler_raises_before_any_request(shop):
    shop.add_tool("lookup")
    gateway = FakeGateway(completion("never"))
    request = a_tool_request(shop.tools, 3)
    backend = GatewayBackend(shop.config(), tools=(), transport=gateway)
    turn = shop_turn(backend, request)

    with pytest.raises(ValueError, match="lookup"):
        asyncio.run(turn)

    assert gateway.requests == []


def test_two_tools_with_one_name_are_refused_at_construction(shop):
    shop.add_tool("lookup")
    shop.add_tool("lookup")
    config = shop.config()
    tools = shop.tools

    with pytest.raises(ValueError, match="lookup"):
        GatewayBackend(config, tools=tools)


def test_a_request_declaration_that_differs_from_its_handler_s_raises_before_any_request(shop):
    shop.add_tool("write", effect=ToolEffect.SIDE_EFFECTING)
    gateway = FakeGateway(completion("never"))
    declared_read_only = a_tool_request(shop.tools, 3).model_copy(
        update={
            "tools": (
                shop.tools[0].declaration.model_copy(update={"effect": ToolEffect.READ_ONLY}),
            )
        }
    )
    backend = GatewayBackend(shop.config(), tools=shop.tools, transport=gateway)
    turn = shop_turn(backend, declared_read_only)

    with pytest.raises(ValueError, match="write"):
        asyncio.run(turn)

    assert gateway.requests == []


def test_the_request_carries_only_model_messages_user_stream_options_and_tools_without_the_effect(
    shop,
):
    shop.add_tool("lookup", effect=ToolEffect.READ_ONLY)

    _, _, gateway = shop.run(completion("ok"))

    body = sent(gateway, 0)
    assert set(body) == {"model", "messages", "user", "stream", "stream_options", "tools"}
    assert body["tools"] == [
        {
            "type": "function",
            "function": {"name": "lookup", "description": "Use lookup.", "parameters": {}},
        }
    ]
