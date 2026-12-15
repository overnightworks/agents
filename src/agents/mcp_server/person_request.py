"""What a handler knows of its request: the verified caller, its scope and the call it carried.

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
    group; only an agent account reads the party fields of a record. The host's ``resolve_person``
    returns a bare ``Principal`` for a caller that is none."""

    principal: Principal
    agent_account: bool = False


type ResolvePerson = Callable[[Scope], Principal | Caller]
type OfferedTools = Callable[[Caller], Awaitable[Collection[str]]]
type AdmittedCall = Callable[[Caller, Scope], Awaitable[None]]
"""The host's async step before a request is dispatched, called with the resolved ``Caller`` and
the scope the front was called with; ``McpPersonFront`` says when it runs."""


@dataclass(frozen=True)
class PersonRequest:
    """What a handler knows of its request: the verified ``Caller``, the scope to replay the call
    from and, for a tool the guard concerns, the ``CallMeta`` the call carried once the guard
    passed it. The scope holds the bearer, ``Host`` and client address a handler replays, and
    carries the same meta for a marked route (``relayed_call``). A handler or route tells whom its
    answer showed with ``tell_answer_parties(request.scope, AnswerParties(audience, present))``
    (``agents.mcp_server.route_call``)."""

    caller: Caller
    scope: Scope
    call: CallMeta | None = None


type PersonToolHandler = Callable[[PersonRequest, JsonObject], Awaitable[ToolOutcome]]


@dataclass(frozen=True)
class PersonTool:
    """A tool the front serves: its declaration and the handler that answers a call of it.

    Two tools of one name raise ``ValueError`` when the front is built."""

    declaration: ToolDeclaration
    handler: PersonToolHandler


_CURRENT_REQUEST: Final[ContextVar[PersonRequest]] = ContextVar("agents_person_request")


def current_request() -> PersonRequest:
    """The request this task answers."""
    return _CURRENT_REQUEST.get()


def current_caller() -> Caller:
    """The caller of the request this task answers."""
    return _CURRENT_REQUEST.get().caller


@contextmanager
def answering(request: PersonRequest) -> Generator[None]:
    """Holds ``request`` as the current one for the block."""
    current = _CURRENT_REQUEST.set(request)
    try:
        yield
    finally:
        _CURRENT_REQUEST.reset(current)
