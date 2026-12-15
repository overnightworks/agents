"""Running one tool call of a turn: its handler's outcome as the result event the model is shown.

A handler is the app's code, so what it raises or answers invalidly is a host defect that fails
the call and not the turn. This module is the one owner of that bound for the backend; the size
bound and the texts it shares with the MCP person front are ``agents.turn``'s. It writes the call's
one ``tool_call.ended`` line with its name and id, never its arguments, content or a handler's
message.
"""

from __future__ import annotations

import copy
import logging
from dataclasses import dataclass
from typing import Final

from logline import StepTimer
from pydantic import StrictBool, TypeAdapter

from agents.backend import TurnPerson, TurnStopKind, TurnStopped
from agents.tools import HandToolHandler, JsonObject, ToolOutcome
from agents.turn import (
    TOOL_FAILED_TEXT,
    ToolRefusal,
    refuse_oversized_result,
    refuse_undeferred_loads,
    refuse_unrenderable_loads,
)
from agents.turn_events import ToolResultEvent

__all__ = ["RequestedCall", "ServedCall", "serve"]

_LOGGER: Final = logging.getLogger(__name__)
_ENDS_TURN: Final = TypeAdapter(StrictBool)


@dataclass(frozen=True)
class RequestedCall:
    id: str
    name: str
    arguments: JsonObject
    arguments_text: str


@dataclass(frozen=True)
class ServedCall:
    """A call's result event and whether its answer asks to end the turn after the round.

    A failed call and an error answer never ask: ``ends_turn`` is true only for a usable answer
    with no error that asked.
    """

    result: ToolResultEvent
    ends_turn: bool = False


async def serve(
    handler: HandToolHandler,
    person: TurnPerson,
    call: RequestedCall,
    loadable: frozenset[str],
) -> ServedCall:
    """Run one handler; an outcome that is no valid result event is a host defect like a raise.

    ``loadable`` is the request's deferred tools: an outcome that loads another tool, or that
    loads beside text, an error or an image, is such a defect, as is an ``ends_turn`` that is no
    bool.

    The one raise that is no defect is ``TurnStopped``: the handler ends the turn, so it passes.
    A refusing stop is the call's ``refused`` line, a failing one its ``failed`` line with the
    stop's code as the reason.
    """
    try:
        async with StepTimer(
            "tool_call.ended", _LOGGER, tool_name=call.name, tool_call_id=call.id
        ) as step:
            step.handled()
            served = await _run(step, handler, person, call, loadable)
    except Exception:  # a handler is the app's code; its failure is a host defect
        return ServedCall(_failed_event(call, TOOL_FAILED_TEXT))
    if isinstance(served, TurnStopped):
        raise served
    return served


async def _run(
    step: StepTimer,
    handler: HandToolHandler,
    person: TurnPerson,
    call: RequestedCall,
    loadable: frozenset[str],
) -> ServedCall | TurnStopped:
    """The served call, or a stop handed back so the line closes before it is raised."""
    try:
        # the round is recorded from the model's arguments, which a handler cannot change
        outcome = await handler(person.principal, copy.deepcopy(call.arguments))
    except TurnStopped as stopped:
        if stopped.kind is TurnStopKind.REFUSED:
            step.refuse(stopped.code.value)
        else:
            step.fail(stopped.code.value)
        return stopped
    return _result_event(step, call, outcome, loadable)


def _result_event(
    step: StepTimer, call: RequestedCall, outcome: ToolOutcome, loadable: frozenset[str]
) -> ServedCall:
    event = ToolResultEvent.model_validate(
        {
            "tool_use_id": call.id,
            "content": outcome.content,
            "is_error": outcome.is_error,
            "image": outcome.image,
            "loads": outcome.loads,
        },
        strict=True,
    )
    ends_turn = _ENDS_TURN.validate_python(outcome.ends_turn, strict=True)
    refuse_undeferred_loads(event.loads, loadable)
    refuse_unrenderable_loads(
        content=event.content, is_error=event.is_error, image=event.image, loads=event.loads
    )
    too_large_text = refuse_oversized_result(step, event.content, event.image)
    if too_large_text is not None:
        return ServedCall(_failed_event(call, too_large_text))
    if event.is_error:
        step.refuse(ToolRefusal.TOOL_ERROR)
    return ServedCall(event, ends_turn=ends_turn and not event.is_error)


def _failed_event(call: RequestedCall, text: str) -> ToolResultEvent:
    return ToolResultEvent(tool_use_id=call.id, content=text, is_error=True)
