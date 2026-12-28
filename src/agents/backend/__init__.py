"""How an app runs one agent turn: the port, who asks, and how a turn ends short.

``AgentBackend`` is the port an app consumes inside ``contextlib.aclosing``:
closing the generator runs the backend's cleanup; ``HeldAgentBackend`` is the port a host
holds, which also answers ``admission`` and closes with ``aclose``. This module imports no HTTP
library; ``backend.gateway`` and ``backend.fake_gateway`` need the ``backend`` extra.

An app installs its backend as ``src/<app>/agent/backend.py`` and its tools in
``src/<app>/agent/tools.py``. Code that only runs turns takes ``AgentBackend``; a host names
``GatewayBackend``, the one implementation, only where it builds it. ``GatewayBackend`` is
``@final`` and derives from ``HeldAgentBackend``, so pyright over ``src`` fails on a member that
is missing or differs. ``model_prices`` is on neither port.

A turn ends short of its answer with one exception, ``TurnStopped``. A cancel reaches the caller
as ``CancelledError``. The library never re-runs a turn: a re-run is a new turn that the app or
the person starts, and what the stopped turn already yielded stays shown. A host that re-runs
one by itself knows what its own tools did, which the library cannot know.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Protocol

from agents.agent_file import TurnRequest
from agents.turn import (
    AgentRole,
    FailureCode,
    Principal,
    RejectionCode,
    StopOutcome,
    outcome_of_stop,
)
from agents.turn_events import (
    AssistantTextEvent,
    FinalEvent,
    ToolCallEvent,
    ToolResultEvent,
)

TurnEvent = AssistantTextEvent | ToolCallEvent | ToolResultEvent | FinalEvent

MAX_RETRY_AFTER_S: Final = 600


GroupSource = Callable[[], Awaitable[frozenset[str]]]


@dataclass(frozen=True)
class TurnPerson:
    """The verified person a turn is for: who they are, their app role and their groups.

    ``principal`` is the verified ``(iss, sub)``, and ``groups`` an async callable that returns the
    person's groups; a turn calls it once. A ``TurnPerson`` is always a person, never the app.
    """

    principal: Principal
    role: AgentRole
    groups: GroupSource


class TurnStopKind(StrEnum):
    """Whether the turn was refused (a ``RejectionCode``) or failed (a ``FailureCode``)."""

    REFUSED = "refused"
    FAILED = "failed"


class TurnStopped(Exception):
    """The one way a turn ends short of its answer.

    ``code`` is required: a ``RejectionCode`` when refused, a ``FailureCode`` when failed.
    ``detail`` is a closed label, never text from the wire or a token. ``retry_after_s`` comes
    only with ``RejectionCode.BUSY``, as the gateway gave it, and the outcome never changes it.
    ``outcome`` is what the stop means to a person, a ``StopOutcome`` derived from ``code`` and
    never stored beside it.
    """

    def __init__(
        self,
        kind: TurnStopKind,
        code: RejectionCode | FailureCode,
        *,
        retry_after_s: int | None = None,
        detail: str | None = None,
    ) -> None:
        super().__init__(f"{kind.value}: {code.value}")
        self.kind = kind
        self.code = code
        self.retry_after_s = retry_after_s
        self.detail = detail

    @property
    def outcome(self) -> StopOutcome:
        return outcome_of_stop(self.code)


class AgentBackend(Protocol):
    """The port that runs a turn: ``run`` is an async generator of ``TurnEvent``s."""

    def run(self, request: TurnRequest, person: TurnPerson) -> AsyncGenerator[TurnEvent, None]:
        """Stream the turn's events; raise ``TurnStopped`` when it ends short of its answer.

        A tool's handler runs only on the pull after its ``ToolCallEvent``: a consumer that holds
        that pull back keeps the handler from starting, and one that closes the stream instead
        keeps it from running at all.
        """
        ...


class HeldAgentBackend(AgentBackend, Protocol):
    """The backend a host composes once and holds: it also answers admission and closes once."""

    async def admission(self, person: TurnPerson) -> RejectionCode | None:
        """``None`` when a turn of ``person`` would pass the group check, else the rejection."""
        ...

    async def aclose(self) -> None:
        """Release the backend's resources; the holder calls it once, after its last turn."""
        ...
