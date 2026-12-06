"""What a handler knows of its request: the verified caller, the person, the scope and the ports.

The request of the task that answers is held in a context variable, which the front sets around
its answer and the tool path and the SDK's handlers read. No mcp library is imported here.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Final

from agents.mcp_wire import Scope
from agents.member import CallMeta
from agents.tools import ToolDeclaration, ToolOutcome
from agents.turn import JsonObject, Principal


@dataclass(frozen=True)
class Caller:
    """The verified caller and whether it is an agent account of the realm. An app's gate sets
    ``agent_account`` when the verified access token's ``groups`` claim holds the realm's agent
    group; only an agent account reads the party fields of a record."""

    principal: Principal
    agent_account: bool = False


type ResolvePerson = Callable[[Scope], Principal | Caller]
type OfferedTools = Callable[[Caller], Awaitable[Collection[str]]]
type AdmittedCall = Callable[[Caller, Scope], Awaitable[None]]


@dataclass(frozen=True)
class PersonRequest:
    """What a handler knows of its request: the person, the scope to replay the call from,
    whether the caller is an agent account of the realm and, for a tool the guard concerns, the
    ``CallMeta`` the call carried once the guard passed it. The scope carries the same meta for
    a marked route (``relayed_call``). A handler or route tells whom its answer showed with
    ``tell_answer_parties(request.scope, ...)``."""

    principal: Principal
    scope: Scope
    agent_account: bool = False
    call: CallMeta | None = None


type PersonToolHandler = Callable[[PersonRequest, JsonObject], Awaitable[ToolOutcome]]


@dataclass(frozen=True)
class PersonTool:
    declaration: ToolDeclaration
    handler: PersonToolHandler


_CURRENT_REQUEST: Final[ContextVar[PersonRequest]] = ContextVar("agents_person_request")


def current_request() -> PersonRequest:
    """The request this task answers."""
    return _CURRENT_REQUEST.get()


def current_caller() -> Caller:
    """The caller of the request this task answers."""
    request = _CURRENT_REQUEST.get()
    return Caller(request.principal, request.agent_account)


@contextmanager
def answering(request: PersonRequest) -> Generator[None]:
    """Holds ``request`` as the current one for the block."""
    current = _CURRENT_REQUEST.set(request)
    try:
        yield
    finally:
        _CURRENT_REQUEST.reset(current)
