"""A scripted ``AgentBackend``: the port an app consumes, with no adapter behind it.

A script is one turn: its parts are a ``TurnEvent`` the turn yields, a wait the turn awaits before
its next part, or a ``Raises`` that has it raise a fresh exception. A backend answers its n-th
``run`` with its n-th script, the last one repeating. The event builders below make the parts a
turn is written from.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from dataclasses import dataclass

from logline.trace import current_trace_id

from agents.agent_file import TurnRequest
from agents.backend import TurnEvent, TurnPerson
from agents.turn_events import (
    AssistantTextEvent,
    FinalEvent,
    StreamEvent,
    ToolCallEvent,
    ToolResultEvent,
)

type Wait = Callable[[], Awaitable[object]]


@dataclass(frozen=True)
class Raises:
    """A script part that raises what ``build`` returns, built anew at each raise."""

    build: Callable[[], Exception]


type ScriptPart = TurnEvent | Wait | Raises
type Script = Sequence[ScriptPart]


class ScriptedBackend:
    """Runs its scripts in order; it keeps each request and the trace current as it ran.

    ``traced_by`` has it record ``("closed",)`` whenever a turn's stream is closed, whether it
    ended or its reader closed it.
    """

    def __init__(self, *scripts: Script) -> None:
        if not scripts:
            raise ValueError("a scripted backend needs at least one script")
        self._scripts = list(scripts)
        self._record: Callable[[object], None] = _ignore
        self.requests: list[TurnRequest] = []
        self.trace_ids: list[str | None] = []

    def traced_by(self, record: Callable[[object], None]) -> None:
        self._record = record

    async def run(
        self, request: TurnRequest, person: TurnPerson
    ) -> AsyncGenerator[TurnEvent, None]:
        self.requests.append(request)
        self.trace_ids.append(current_trace_id())
        script = self._scripts.pop(0) if len(self._scripts) > 1 else self._scripts[0]
        try:
            for part in script:
                if isinstance(part, StreamEvent):
                    yield part
                elif isinstance(part, Raises):
                    raise part.build()
                else:
                    await part()
        finally:
            self._record(("closed",))


def _ignore(entry: object) -> None:
    del entry


def piece(text: str) -> AssistantTextEvent:
    """One piece of the answer's text."""
    return AssistantTextEvent(text=text)


def finish() -> FinalEvent:
    """A turn's end; the voice loop reads no final text, so the final carries none."""
    return FinalEvent(text="")


def pieces(*texts: str) -> list[AssistantTextEvent]:
    return [piece(text) for text in texts]


def completion(*texts: str) -> Script:
    """A turn that writes these pieces and ends with their text; ``completion()`` writes none."""
    return [*pieces(*texts), FinalEvent(text="".join(texts))]


def tool_call(call_id: str = "call-1", name: str = "look_up") -> ToolCallEvent:
    return ToolCallEvent(tool_use_id=call_id, name=name)


def tool_round(
    *calls: ToolCallEvent, content: str | None = None, between: Wait | None = None
) -> Script:
    """A round that writes ``content`` and calls these tools; ``between`` is awaited after the
    calls, before their results, as a tool that takes its time is."""
    results = [ToolResultEvent(tool_use_id=call.tool_use_id, content="gefunden") for call in calls]
    return [
        *([] if content is None else [piece(content)]),
        *calls,
        *([] if between is None else [between]),
        *results,
    ]
