"""Builders for a turn's provider stream and its person, which import no adapter."""

from __future__ import annotations

import json

from agents.backend import TurnPerson
from agents.turn import Principal, TurnUsage

API_GROUP = "/apps/example"


def a_chunk(
    content: str | None = None, *, tool_calls: list | None = None, finish_reason: str | None = None
) -> dict:
    """One ``chat.completion.chunk`` as the gateway writes it: a null field is absent."""
    delta = {} if content is None else {"content": content}
    if tool_calls is not None:
        delta["tool_calls"] = tool_calls
    choice = {"index": 0, "delta": delta}
    if finish_reason is not None:
        choice["finish_reason"] = finish_reason
    return {"choices": [choice]}


def a_fragment(index: int, *, call_id=None, name=None, arguments=None) -> dict:
    function = {} if name is None else {"name": name}
    if arguments is not None:
        function["arguments"] = arguments
    return {"index": index, **({} if call_id is None else {"id": call_id}), "function": function}


def an_event_stream(*events: dict | str, done: bool = True) -> bytes:
    """Events as ``data:`` lines (a string is written as it is), then ``[DONE]`` unless cut."""
    lines = [event if isinstance(event, str) else json.dumps(event) for event in events]
    lines += ["[DONE]"] if done else []
    return "".join(f"data: {line}\n\n" for line in lines).encode()


def usage_sent(prompt_tokens: int, completion_tokens: int, **details: int) -> dict:
    """The usage object a gateway sends for a round; the keywords are its prompt token details."""
    usage: dict = {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens}
    if details:
        usage["prompt_tokens_details"] = details
    return usage


def a_turn_usage(
    input_tokens: int,
    output_tokens: int,
    *,
    cached_input_tokens: int = 0,
    cache_write_tokens: int = 0,
    cache_write_1h_tokens: int = 0,
    requests: int = 1,
) -> TurnUsage:
    return TurnUsage(
        input_tokens=input_tokens,
        cached_input_tokens=cached_input_tokens,
        cache_write_tokens=cache_write_tokens,
        cache_write_1h_tokens=cache_write_1h_tokens,
        output_tokens=output_tokens,
        requests=requests,
    )


def a_person(groups: frozenset[str] = frozenset({API_GROUP})) -> TurnPerson:
    async def member_of() -> frozenset[str]:
        return groups

    principal = Principal(iss="https://issuer.example", sub="s-1")
    return TurnPerson(principal=principal, role="user", groups=member_of)
