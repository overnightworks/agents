"""A caller marks the end of its cacheable prefix, and the request bodies carry the marks."""

from __future__ import annotations

import pytest

from agents.backend.fake_gateway import completion, tool_call, tool_round
from agents.turn import Turn, TurnMessage, TurnRole
from tests.support.gateway_turn_support import a_picture_request, a_round_call, a_tool_round, sent

pytestmark = pytest.mark.integration

MARK = {"type": "ephemeral"}


def user(text: str, *, marked: bool = False) -> TurnMessage:
    return TurnMessage(role=TurnRole.USER, text=text, ends_cached_prefix=marked)


def assistant(text: str, *, marked: bool = False) -> TurnMessage:
    return TurnMessage(role=TurnRole.ASSISTANT, text=text, ends_cached_prefix=marked)


def marked_part(text: str) -> list[dict]:
    return [{"type": "text", "text": text, "cache_control": MARK}]


def bodies(shop, history, *, tool_rounds: int = 0) -> list[dict]:
    """The body of each round of a turn over ``history``, with ``tool_rounds`` calls of its own."""
    if not shop.tools:
        shop.add_tool("lookup")
    replies = [tool_round(tool_call(f"c{n}", "lookup", {})) for n in range(tool_rounds)]
    _, stopped, gateway = shop.run(*replies, completion("Done."), history=history)
    assert stopped is None
    return [sent(gateway, index) for index in range(len(gateway.requests))]


@pytest.mark.parametrize(
    ("marked_role", "history"),
    [
        ("user", lambda marked: [user("Hello"), assistant("Hi"), user("Again", marked=marked)]),
        (
            "assistant",
            lambda marked: [user("Hello"), assistant("Hi", marked=marked), user("Again")],
        ),
    ],
    ids=["a-user-message", "an-assistant-message"],
)
def test_a_marked_message_is_sent_as_one_text_part_with_the_five_minute_mark(
    shop, marked_role, history
):
    (marked,) = bodies(shop, history(True))
    (plain,) = bodies(shop, history(False))

    index = next(
        i
        for i, (a, b) in enumerate(zip(marked["messages"], plain["messages"], strict=True))
        if a != b
    )
    text = plain["messages"][index]["content"]
    swapped = {"role": marked_role, "content": marked_part(text)}
    expected = plain | {
        "messages": plain["messages"][:index] + [swapped] + plain["messages"][index + 1 :]
    }
    assert marked == expected | {"cache_control": MARK}


def test_a_marked_turn_carries_the_top_level_mark_and_an_unmarked_turn_carries_none(shop):
    (marked,) = bodies(shop, [user("Hello", marked=True)])
    (plain,) = bodies(shop, [user("Hello")])

    assert marked["cache_control"] == MARK
    assert "cache_control" not in str(plain)


def test_a_mark_before_the_turns_own_tool_round_is_sent_once_and_the_top_level_mark_every_round(
    shop,
):
    history = [user("Hello"), assistant("Hi", marked=True), user("Again")]

    first, second = bodies(shop, history, tool_rounds=1)

    for body in (first, second):
        assert body["cache_control"] == MARK
        assert body["messages"][2] == {"role": "assistant", "content": marked_part("Hi")}
        assert str(body["messages"]).count("cache_control") == 1
    assert second["messages"][-1]["role"] == "tool"


def test_a_turn_without_a_mark_carries_no_mark_in_any_round(shop):
    first, second = bodies(shop, [user("Hello"), assistant("Hi"), user("Again")], tool_rounds=1)

    assert "cache_control" not in str(first) + str(second)


def test_a_mark_before_a_replayed_tool_round_sits_on_the_message_before_it(shop):
    history = [
        user("Hi", marked=True),
        a_tool_round(a_round_call("a", result="first")),
        assistant("Done."),
        user("Again"),
    ]

    (body,) = bodies(shop, history)

    assert body["cache_control"] == MARK
    assert body["messages"][1] == {"role": "user", "content": marked_part("Hi")}
    assert [message["role"] for message in body["messages"]] == [
        "system",
        "user",
        "assistant",
        "tool",
        "assistant",
        "user",
    ]
    assert str(body["messages"]).count("cache_control") == 1


@pytest.mark.parametrize(
    "messages",
    [
        [user("Hello", marked=True), assistant("Hi", marked=True)],
        [user("  ", marked=True)],
        [user("Hello"), assistant("", marked=True), user("Again")],
    ],
    ids=["two-marks", "blank-user", "blank-assistant"],
)
def test_a_turn_with_two_marks_or_a_marked_blank_message_is_refused(messages):
    with pytest.raises(ValueError):
        Turn(system="Answer briefly.", messages=messages)


def test_a_picture_request_with_a_mark_is_refused():
    turn = Turn(system="Paint it.", messages=[user("a cat", marked=True)])

    with pytest.raises(ValueError):
        a_picture_request(turn=turn)
