"""The port a host passes to the suite: what the suite asks of the host's place, in the host's own
terms."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from anyio.from_thread import BlockingPortal
from pydantic import SecretStr

from agents.mcp_wire import AsgiApp
from agents.member import Party, PlaceRef
from agents.tools import JsonObject, Principal


@dataclass(frozen=True)
class AtPlaceCall:
    """A call of one of the host's ``at_place`` tools that writes an entry at the place."""

    name: str
    arguments: JsonObject


class PlaceHost(Protocol):
    """What a host does so that the suite drives its real MCP endpoint through the member client.

    The members are synchronous: the suite calls them from the test's thread, while the host's app
    runs on the loop of ``portal``. Each member moves the host through the host's own means, as the
    people and the app's other parts would, and returns once the change is visible to a read and
    has been signalled to the member (``ResourceChanges.changed``).

    A scenario seats at most the parties the host's place admits: beside the opener, the agent and
    the parties ``call_at_place`` seats in its preparation, it adds one party of its own through
    ``seat_person``.
    """

    @property
    def app(self) -> AsgiApp:
        """The host's whole ASGI app, its gate included, that serves ``url``."""
        ...

    @property
    def portal(self) -> BlockingPortal:
        """The portal whose loop runs the app's lifespan, on the asyncio backend. The host's
        stores, its person front's ``running()`` and its place subscriptions live on that loop."""
        ...

    @property
    def url(self) -> str:
        """The endpoint URL the host's gate accepts. The suite sends its requests to ``app`` and
        opens no connection to it."""
        ...

    @property
    def agent(self) -> Principal:
        """The agent account of the realm (a member of the agent group) that ``agent_bearer``
        authenticates."""
        ...

    def agent_bearer(self) -> SecretStr:
        """A token of ``agent`` that the host's gate accepts now."""
        ...

    def open_place(self) -> PlaceRef:
        """A person opens a place and is seated there."""
        ...

    def invite_agent(self, place: PlaceRef) -> None:
        """The person invites ``agent`` to the place; the suite accepts through the member client,
        as a runner does.

        Each invitation after ``send_agent_away`` starts a stay that the host tells apart from the
        earlier ones (HEARING-37). A host whose test clock is fake moves it, so that two stays never
        share a window ``generation``.
        """
        ...

    def send_agent_away(self, place: PlaceRef) -> None:
        """The person sends ``agent`` away: its stay at the place ends."""
        ...

    def seat_person(self, place: PlaceRef) -> Party:
        """A person joins the place, seated or watching as the host's presence is, and the party
        is returned. A watcher who sees the place is a seat: a party in ``present`` and ``audience``
        of what the app writes from then on."""
        ...

    def unseat_person(self, place: PlaceRef, party: Party) -> None:
        """The party leaves the place. This is a leave and not a lost connection."""
        ...

    def call_at_place(self, place: PlaceRef) -> AtPlaceCall:
        """Brings the place into a state in which a call of an ``at_place`` tool writes an entry,
        and returns that call.

        What the preparation needs (a dealt table, a turn) is the host's to arrange. The parties it
        seats count as parties at the place; a scenario's own joiner comes through ``seat_person``
        after this call.
        """
        ...
