"""The ports a host passes to the suite: what the suite asks of the host's endpoint, its place and
its keeping call, in the host's own terms."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from anyio.from_thread import BlockingPortal
from pydantic import SecretStr

from agents.mcp_wire import AsgiApp
from agents.member import Party, PlaceRef
from agents.tools import JsonObject, Principal


@dataclass(frozen=True)
class ToolCall:
    """A call of one of the host's tools: its name and arguments."""

    name: str
    arguments: JsonObject


@dataclass(frozen=True)
class AtPlaceCall(ToolCall):
    """A call of one of the host's ``at_place`` tools that writes one entry at the place.

    ``shows_place`` says whether the call's answer shows the place's state; the host declares the
    branch its own call has and proves it (HEARING-149, HEARING-153, HEARING-154).
    """

    shows_place: bool


class EndpointHost(Protocol):
    """What a host hands the suite so that it reaches the host's real MCP endpoint as a runner does:
    the app, the portal that serves it, the endpoint URL and the agent account with its token."""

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


class CallingHost(EndpointHost, Protocol):
    """What a host does so that the suite calls its agent to a place and sends it away, as the
    app's person does.

    The members are synchronous: the suite calls them from the test's thread, while the host's app
    runs on the loop of ``portal``. The app uses its real person route, with the owner present and
    an inviter who may call. Each member returns once its change is visible to a read and has been
    signalled to the member (``ResourceChanges.changed``).
    """

    def open_place(self) -> PlaceRef:
        """A person opens a place and is seated there."""
        ...

    def invite_agent(self, place: PlaceRef) -> None:
        """The person invites ``agent`` to the place; the suite answers through the member client,
        as a runner does.

        The suite invites while the member listens. The host waits until its own view of who
        listens has caught up, returns once the invitation stands and raises when the route refuses.
        """
        ...

    def send_agent_away(self, place: PlaceRef) -> None:
        """The person sends ``agent`` away: its stay at the place ends."""
        ...


class PlaceHost(CallingHost, Protocol):
    """What a host does so that the suite drives its real MCP endpoint through the member client.

    The members are synchronous: the suite calls them from the test's thread, while the host's app
    runs on the loop of ``portal``. Each member moves the host through the host's own means, as the
    people and the app's other parts would, and returns once the change is visible to a read and
    has been signalled to the member (``ResourceChanges.changed``).

    A scenario seats at most the parties the host's place admits: beside the opener, the agent and
    the parties ``call_at_place`` seats in its preparation, it adds one party of its own through
    ``seat_person``, or through ``seat_own_agent`` the opener's own agent.

    Each invitation after ``send_agent_away`` starts a stay that the host tells apart from the
    earlier ones (HEARING-37). A host whose test clock is fake moves it, so that two stays never
    share a window ``generation``.
    """

    def seat_person(self, place: PlaceRef) -> Party:
        """A person joins the place, seated or watching as the host's presence is, and the party
        is returned. A watcher who sees the place is a seat: a party in ``present`` and ``audience``
        of what the app writes from then on, except a line whose words began before the party came
        (HEARING-156)."""
        ...

    def unseat_person(self, place: PlaceRef, party: Party) -> None:
        """The party leaves the place. This is a leave and not a lost connection."""
        ...

    def cut_delivery(self, place: PlaceRef) -> Party:
        """Drops the connection of a party other than ``agent`` that keeps its place while the
        connection is gone, without a leave, and returns that party.

        The host picks the party: on some hosts only a seated party keeps its place when its
        connection drops. The party's seat waits to resume, so it stays in the window's ``present``,
        in a line's ``present`` and in the view's ``audience``, and what the app writes while the
        connection is gone leaves it out of the line's ``audience`` (HEARING-34, HEARING-35,
        HEARING-146, HEARING-150, HEARING-156).
        """
        ...

    def seat_own_agent(self, place: PlaceRef) -> SecretStr:
        """Seats the opening person's own agent at the place and returns its token: the gate
        accepts it as that person's principal, and it is no agent account of the realm.

        A scenario calls it before ``call_at_place``, so that a host whose offer follows seat state
        counts the own agent among the place's parties.
        """
        ...

    def call_at_place(self, place: PlaceRef) -> AtPlaceCall:
        """Brings the place into a state in which a call of an ``at_place`` tool writes one entry,
        and returns that call.

        What the preparation needs (a dealt table, a turn) is the host's to arrange. The parties it
        seats count as parties at the place; a scenario's own joiner comes through ``seat_person``
        after this call. A scenario may ask again at the same place after it relayed the call
        before; each call it returns writes one entry of its own, the window still holds the entry
        of the call before, and a later preparation seats no further party.
        """
        ...


@dataclass(frozen=True)
class Erased:
    """What the host's people erase of one person counted, dry or done: the sum of the counts of the
    route's ``kinds`` and the sum of the counts of its ``affects_others``."""

    kinds: int
    affects_others: int


class KeepHost(EndpointHost, Protocol):
    """What a host does so that the suite drives a call of its tool that keeps and the people erase
    that reaches what the call kept.

    The members are synchronous, as those of ``PlaceHost`` are, and each returns once its change is
    visible to a read. The host seats the agent by its own means, an accepted invitation included:
    the suite accepts nothing for a ``KeepHost``.
    """

    @property
    def opener(self) -> Principal:
        """The person who holds the place ``seated_place`` returns.

        The opener is a person whom nothing in the agent's or its owner's activity names, never the
        agent's owner: the agent's erase ends its owner's admission and stay, and the owner's erase
        ends the agent's stay, so an owner as opener leaves the scenarios nothing to read.
        """
        ...

    def seated_place(self) -> PlaceRef:
        """A place ``opener`` holds with ``agent`` seated, so that ``agent`` reads its window."""
        ...

    def bystander(self) -> Principal:
        """A person of the agent's issuer who is not ``opener`` and sits at no place."""
        ...

    def keep_call(self, place: PlaceRef) -> ToolCall:
        """A call of the app's tool that keeps, at ``place``, ready to pass the guard."""
        ...

    def erase(self, person: Principal, *, dry_run: bool) -> Erased:
        """The people erase of ``person``'s data, through the route the host mounts, as a dry run
        or done; the host's driver passes ``person.sub``, which is the account's own ``sub`` for
        ``agent``. It raises unless the route answers ``200``."""
        ...
