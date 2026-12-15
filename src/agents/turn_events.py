"""The event family a provider turn streams to its in-process caller.

Every backend yields these types. They are in-process events and no wire format.
Their field names and defaults are a public contract.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from agents.turn import (
    JsonObject,
    RoundUsage,
    RunFile,
    ToolImage,
    TurnUsage,
    UnicodeText,
)


class StreamEvent(BaseModel):
    """Base class for every event a provider turn streams; each event names its own ``type``."""


class AssistantTextEvent(StreamEvent):
    """One piece of the assistant's text, yielded as the gateway streams it.

    A piece shows before its round is judged. Pieces come from every round, including a round
    that ends in tool calls, whose pieces come before its ``ToolCallEvent``s. The pieces after the
    turn's last ``ToolResultEvent``, joined, are ``FinalEvent.text``. A turn that ends with
    ``TurnStopped`` may have yielded pieces first; nothing withdraws them. An app that shows only
    judged text reads ``FinalEvent``.
    """

    type: Literal["assistant_text"] = "assistant_text"
    text: str


class ToolCallEvent(StreamEvent):
    """A served call, yielded before its handler runs: its id, its tool and its parsed input.

    A call that one call per reply did not run has no event.
    """

    type: Literal["tool_call"] = "tool_call"
    tool_use_id: str
    name: str
    input: JsonObject = Field(default_factory=dict)


class ToolResultEvent(StreamEvent):
    """The answer the model is shown for a served call: ``content``, ``is_error``, ``image`` and,
    for an answer that loads, the deferred tools it ``loads``."""

    type: Literal["tool_result"] = "tool_result"
    tool_use_id: str
    content: UnicodeText
    is_error: bool = False
    image: ToolImage | None = None
    loads: tuple[str, ...] = ()


class FinalEvent(StreamEvent):
    """A turn's ending: its words, the files it produced and the tokens it used.

    ``text`` is the pieces after the turn's last ``ToolResultEvent``, joined, so when tools ran,
    the turn's pieces joined need not be ``text``. A turn a tool answer ended
    (``ToolOutcome.ends_turn``) has none: its ``text`` is empty and it has no answer message, its
    last round being its last message. A picture turn ends with its one picture in ``files`` and
    empty ``text``; a text turn leaves ``files`` empty.

    ``usage`` is the sum of the usage of every round of a text turn. It is ``None`` when any
    round's usage is missing or unreadable, never a partial sum, and for a picture turn. A turn
    that stops ends with no final event and so reports none.

    ``rounds`` holds each round of a text turn in order, with its start and its own usage, so a
    host can read the last round's prompt tokens and start; ``usage`` is their sum. A picture
    turn has no rounds, and a turn that stops reports none, though its rounds were paid.
    """

    type: Literal["final"] = "final"
    text: str
    files: tuple[RunFile, ...] = ()
    usage: TurnUsage | None = None
    rounds: tuple[RoundUsage, ...] = ()
