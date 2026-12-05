"""An example keeping host of the shared suite: one tool that keeps an item with the people of its
call, and a people erase over what it kept.

The tool sits behind the scripted gate inside Starlette's test client, as a host serves its app. The
agent holds one place with its opener. A ``KeepVariant`` breaks one rule of the keeping section of
``docs/connector.md``; the value of each is the id of the case that uses it.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from enum import StrEnum

from anyio.from_thread import BlockingPortal
from pydantic import SecretStr

from agents.conformance import Erased, ToolCall
from agents.mcp_server import PersonRequest, PersonTool
from agents.mcp_wire import AsgiApp
from agents.member import Party, PartyKind, PlaceRef, PlaceWindow
from agents.tools import JsonObject, Principal, ToolEffect, ToolKind, ToolOutcome
from tests.support.mcp_person_support import declared_with
from tests.support.mcp_server_support import (
    HOST_MCP_URL,
    MemberApp,
    a_member,
    served_app,
    serving,
    window_uri,
)
from tests.support.member_session_support import SUBJECT, a_bearer_let_in
from tests.support.scripted_gate import ScriptedGate
from tests.support.tool_facts import facts_of

KEEP_TOOL = "pin"
KIND = "call"


class KeepVariant(StrEnum):
    """What the example does differently, each breaking one rule of the keeping section."""

    FORGETS_THE_LISTENERS = "forgets_the_listeners_keep_21"
    FORGETS_THE_CONCERNED = "forgets_the_concerned_keep_21"
    DECLARES_NO_KEEPS = "declares_no_keeps_keep_25"
    ERASE_REDACTS_THE_PERSON = "erase_redacts_the_person_keep_26"
    ERASE_OF_THE_AGENT_SPARES_THE_ITEMS = "erase_of_the_agent_spares_the_items_keep_27"
    ERASE_COUNTS_WHAT_IT_DELETED_AGAIN = "erase_counts_what_it_deleted_again_keep_28"


@dataclass(frozen=True)
class _Item:
    """What one keeping call wrote: the people it carried and the agent whose call it was."""

    listeners: tuple[Principal, ...]
    concerned: tuple[Principal, ...]
    origin: Principal

    @property
    def holders(self) -> frozenset[Principal]:
        return frozenset({*self.listeners, *self.concerned, self.origin})

    def without(self, person: Principal) -> _Item:
        return replace(
            self,
            listeners=tuple(each for each in self.listeners if each != person),
            concerned=tuple(each for each in self.concerned if each != person),
        )


class KeepingHost:
    """One place held by its opener, one agent account, a bystander and a tool that keeps; a
    ``KeepHost``."""

    def __init__(self, *variants: KeepVariant) -> None:
        self._variants = frozenset(variants)
        self._resources = MemberApp()
        self._gate = ScriptedGate(self._resources, tools=[self._tool()])
        self._served = served_app(self._gate.front, self._gate)
        self._url = HOST_MCP_URL
        self._portal: BlockingPortal | None = None
        self._items: list[_Item] = []
        self._deleted: dict[Principal, int] = {}
        self._place = PlaceRef(kind=KIND, id="place-1")
        self._agent = a_member(SUBJECT)

    @contextmanager
    def serving(self) -> Iterator[KeepingHost]:
        with serving(self._served) as portal:
            self._portal = portal
            yield self

    @property
    def app(self) -> AsgiApp:
        return self._served

    @property
    def portal(self) -> BlockingPortal:
        if self._portal is None:
            raise RuntimeError("the host is not serving")
        return self._portal

    @property
    def url(self) -> str:
        return self._url

    @property
    def agent(self) -> Principal:
        return self._agent

    def agent_bearer(self) -> SecretStr:
        return a_bearer_let_in(self._gate, agent_account=True)

    @property
    def opener(self) -> Principal:
        return a_member("opener")

    def bystander(self) -> Principal:
        return a_member("bystander")

    def seated_place(self) -> PlaceRef:
        present = (
            Party(principal=self.opener, kind=PartyKind.PERSON),
            Party(principal=self.agent, kind=PartyKind.AGENT),
        )
        window = PlaceWindow(generation="stay-1", starts_at=1, entries=(), present=present)
        self._resources.readable[self.agent] = {window_uri(self._place.id): window}
        return self._place

    def keep_call(self, place: PlaceRef) -> ToolCall:
        return ToolCall(KEEP_TOOL, {"place": place.id})

    def erase(self, person: Principal, *, dry_run: bool) -> Erased:
        held = [item for item in self._items if person in item.holders]
        counted = Erased(
            kinds=len(held) + self._deleted.get(person, 0),
            affects_others=sum(item.holders != {person} for item in held),
        )
        if not dry_run:
            self._delete(person)
        return counted

    def _delete(self, person: Principal) -> None:
        held = [item for item in self._items if person in item.holders]
        if (
            person == self.agent
            and KeepVariant.ERASE_OF_THE_AGENT_SPARES_THE_ITEMS in self._variants
        ):
            return
        if person != self.agent and KeepVariant.ERASE_REDACTS_THE_PERSON in self._variants:
            self._items = [item.without(person) for item in self._items]
        else:
            self._items = [item for item in self._items if item not in held]
        if KeepVariant.ERASE_COUNTS_WHAT_IT_DELETED_AGAIN in self._variants:
            self._deleted[person] = self._deleted.get(person, 0) + len(held)

    def _tool(self) -> PersonTool:
        facts = facts_of(
            ToolKind.AT_PLACE,
            keeps=KeepVariant.DECLARES_NO_KEEPS not in self._variants,
            place_argument="place",
            place_kind=KIND,
        )
        return PersonTool(declared_with(KEEP_TOOL, ToolEffect.SIDE_EFFECTING, facts), self._pinned)

    async def _pinned(self, request: PersonRequest, _arguments: JsonObject) -> ToolOutcome:
        told = request.call
        listeners = () if told is None else told.listeners or ()
        concerned = () if told is None else told.concerned or ()
        if KeepVariant.FORGETS_THE_LISTENERS in self._variants:
            listeners = ()
        if KeepVariant.FORGETS_THE_CONCERNED in self._variants:
            concerned = ()
        self._items.append(_Item(listeners, concerned, request.principal))
        return ToolOutcome("{}", is_error=False)
