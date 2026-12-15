"""The gateway's request bodies: the chat completion with its messages and tools, and the picture.

Pure: it imports no HTTP library and not ``backend.gateway``, which calls it.

A text turn is ``POST <origin>/v1/chat/completions``, and the body holds exactly ``model`` (the
request's ``text/<model>`` name), ``messages`` (the system prompt, then the turn's messages, then
the round's calls and results), ``user``, ``stream`` (``true``), ``stream_options``
(``{"include_usage": true}``, on every round) and, when the agent has tools, ``tools`` (OpenAI
function tools of each declaration's ``name``, ``description`` and ``parameters``, with
``"defer_loading": true`` on each deferred tool). It never holds ``parallel_tool_calls``,
``max_tokens``, ``metadata``, ``tags``, ``fallbacks``, ``num_retries``, ``mock_response`` or
``api_key``, and it does not depend on ``one_call_per_reply``. It holds a cache marker only when
the turn marks a message as the end of its cached prefix (``TurnMessage.ends_cached_prefix``): that
message is one text part carrying ``cache_control: {"type": "ephemeral"}``, and every round's body
of that turn also carries the top-level ``cache_control`` of the same value, so the provider moves
the tail's breakpoint from round to round. Neither mark carries a lifetime, so both last the
provider's five minutes, and the library adds no message mark of its own. The headers are
``Authorization: Bearer <key>``, ``Content-Type: application/json`` and the transport's own
defaults, with no ``x-litellm-*`` or ``anthropic-*`` header. ``user`` is
``agents.turn.person_fingerprint`` of the person, so one person has one budget in text and
pictures.

The same values in the same order give the same bytes, and within a turn a round's body begins
with the round before: its ``model``, its ``tools`` and its messages up to that round's last
message are byte-identical. The library sorts nothing, so a host that wants the provider's cache
to hit across turns keeps its tool order and its schemas' key order.

Each round is rendered once, by ``round_messages``, for the turn and for a replay: an assistant
message whose ``content`` is the round's text or ``null`` and whose ``tool_calls`` carry each
call's arguments as the text the model sent, then one ``tool`` message per call in reply order.
An answer that loads is its ``tool_reference`` parts alone. A result with an ``image`` is a
``tool`` message whose ``content`` is a list: an ``image_url`` part whose URL is
``data:image/jpeg;base64,`` followed by the image, then a ``text`` part (after ``Error: `` for an
error) unless the text is blank. Every later round sends that message again, image included, and
counts it in its ``input_tokens``.

A picture is ``POST <origin>/v1/images/generations`` with a text turn's headers and the same
request bound, and its body is exactly ``model`` (the request's ``image/<model>`` name),
``prompt`` (the agent's prompt, a blank line, the message), ``size`` and ``user``; ``n`` and
``response_format`` are never sent. A picture request holds exactly one user message and no tools,
refused when the ``TurnRequest`` is built.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Final, Literal, NotRequired, Required, TypedDict

from agents.agent_file import TurnRequest
from agents.backend import TurnStopped
from agents.backend.streamed_round import AssembledToolCall
from agents.tools import JsonObject, ToolDeclaration
from agents.turn import (
    MAX_EVENT_BYTES,
    TOOL_IMAGE_MEDIA_TYPE,
    RoundCall,
    ToolRound,
    TurnMessage,
    written_base64,
)

MAX_REQUEST_BYTES: Final = 4 * MAX_EVENT_BYTES
"""The most one request of a turn serialises to, images as base64; a larger one is not sent and
the turn is ``failed: limit_exceeded``. An assembled round of a reply is held to it too."""
# The chat format has no error flag on a tool message, so the text carries it to the model.
_ERROR_PREFIX: Final = "Error: "


class _CacheControl(TypedDict):
    type: Literal["ephemeral"]


_CACHE_MARK: Final[_CacheControl] = {"type": "ephemeral"}


class _TextPart(TypedDict):
    type: Literal["text"]
    text: str
    cache_control: NotRequired[_CacheControl]


class _ImageUrl(TypedDict):
    url: str


class _ImagePart(TypedDict):
    type: Literal["image_url"]
    image_url: _ImageUrl


class _ReferencePart(TypedDict):
    type: Literal["tool_reference"]
    tool_name: str


class Message(TypedDict):
    role: Required[str]
    content: NotRequired[str | list[_ImagePart | _TextPart | _ReferencePart] | None]
    tool_call_id: NotRequired[str]
    tool_calls: NotRequired[list[AssembledToolCall]]


class _FunctionSpec(TypedDict):
    name: str
    description: str
    parameters: JsonObject


class _FunctionTool(TypedDict):
    type: str
    function: _FunctionSpec
    defer_loading: NotRequired[bool]


class _PictureBody(TypedDict):
    model: str
    prompt: str
    size: str
    user: str


class _StreamOptions(TypedDict):
    include_usage: bool


class _Body(TypedDict):
    model: str
    messages: list[Message]
    user: str
    stream: bool
    stream_options: _StreamOptions
    tools: NotRequired[list[_FunctionTool]]
    cache_control: NotRequired[_CacheControl]


def opening_messages(request: TurnRequest) -> list[Message]:
    messages: list[Message] = [{"role": "system", "content": request.turn.system}]
    for message in request.turn.messages:
        if isinstance(message, ToolRound):
            messages += round_messages(message)
        else:
            messages.append(_conversation_message(message))
    return messages


def _conversation_message(message: TurnMessage) -> Message:
    if not message.ends_cached_prefix:
        return Message(role=message.role.value, content=message.text)
    part: _TextPart = {"type": "text", "text": message.text, "cache_control": _CACHE_MARK}
    return Message(role=message.role.value, content=[part])


def round_messages(tool_round: ToolRound) -> list[Message]:
    """The one rendering of a tool round, for the turn that runs it and for its replay."""
    call_message: Message = {
        "role": "assistant",
        "content": tool_round.text,
        "tool_calls": [
            {
                "id": call.call_id,
                "type": "function",
                "function": {
                    "name": call.tool,
                    "arguments": call.arguments,
                },
            }
            for call in tool_round.calls
        ],
    }
    return [call_message, *(_result_message(call) for call in tool_round.calls)]


def _result_message(call: RoundCall) -> Message:
    if call.loads:
        references: list[_ImagePart | _TextPart | _ReferencePart] = [
            {"type": "tool_reference", "tool_name": name} for name in call.loads
        ]
        return {"role": "tool", "tool_call_id": call.call_id, "content": references}
    text = _ERROR_PREFIX + call.result if call.is_error else call.result
    if call.image is None:
        return {"role": "tool", "tool_call_id": call.call_id, "content": text}
    # a text part the provider would refuse as blank is left out; the image goes first
    url = f"data:{TOOL_IMAGE_MEDIA_TYPE};base64,{written_base64(call.image.content)}"
    parts: list[_ImagePart | _TextPart | _ReferencePart] = [
        {"type": "image_url", "image_url": {"url": url}}
    ]
    if text.strip():
        parts.append({"type": "text", "text": text})
    return {"role": "tool", "tool_call_id": call.call_id, "content": parts}


def _tool_entry(tool: ToolDeclaration, *, deferred: bool) -> _FunctionTool:
    # ``effect`` is for the client, so the projection names its fields.
    entry: _FunctionTool = {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.parameters,
        },
    }
    if deferred:
        entry["defer_loading"] = True
    return entry


def request_body(request: TurnRequest, messages: list[Message], user: str) -> str:
    body: _Body = {
        "model": request.model,
        "messages": messages,
        "user": user,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if request.tools:
        body["tools"] = [
            _tool_entry(tool, deferred=tool.name in request.deferred_tools)
            for tool in request.tools
        ]
    if any(message.ends_cached_prefix for message in request.turn.conversation):
        body["cache_control"] = _CACHE_MARK
    return json.dumps(body)


def picture_body(request: TurnRequest, size: str, user: str) -> str:
    prompt = f"{request.turn.system}\n\n{request.turn.conversation[0].text}"
    body: _PictureBody = {
        "model": request.model,
        "prompt": prompt,
        "size": size,
        "user": user,
    }
    return json.dumps(body)


def bounded(body: str, exceeded: Callable[[], TurnStopped]) -> str:
    """A request over the one bound is not sent."""
    if len(body.encode("utf-8")) > MAX_REQUEST_BYTES:
        raise exceeded()
    return body
