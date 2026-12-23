"""What the scenario classes of the shared suite have in common: the session as the host's agent
account and the checks that fail a scenario."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import ClassVar

from pydantic import SecretStr

from agents.conformance.host import EndpointHost
from agents.conformance.session import PortalSession, open_portal_session
from agents.mcp_client import Relayed
from agents.member import CallMeta, CallReference, PartyKind, PlaceWindow, RelayedCallRefusal
from agents.tools import Principal, ToolOutcome


class Scenarios:
    """The base of a host's scenario classes: each runs the member client on the host's portal, as a
    runner reaches the host's endpoint."""

    wake_within_seconds: ClassVar[float] = 10
    """How long the member waits for a wake the host owes it; a host's subclass raises it by
    assigning it."""

    def _session(
        self, host: EndpointHost, bearer: Callable[[], SecretStr] | None = None
    ) -> AbstractContextManager[PortalSession]:
        """The host's agent account, or the holder of ``bearer``, as a runner reaches the app."""
        return open_portal_session(
            host.app,
            host.portal,
            host.url,
            host.agent_bearer if bearer is None else bearer,
            wake_within_seconds=self.wake_within_seconds,
        )


def expect(condition: bool, message: str) -> None:
    """Fails the scenario with ``message`` unless the condition holds."""
    if not condition:
        raise AssertionError(message)


def required[Value](value: Value | None, message: str) -> Value:
    """The value, or a failure of the scenario with ``message`` when the app left it out."""
    if value is None:
        raise AssertionError(message)
    return value


def told_by(
    window: PlaceWindow,
    *,
    listeners: tuple[Principal, ...] | None = None,
    concerned: tuple[Principal, ...] = (),
    reference: CallReference | None = None,
) -> CallMeta:
    """The meta of a call told from this read of the window: ``told_present`` is its ``present``,
    ``listeners`` are the people in it unless the scenario names them, and ``reference`` is the
    runner's name for what the call's words were built from."""
    present = window.present or ()
    if listeners is None:
        listeners = tuple(party.principal for party in present if party.kind is PartyKind.PERSON)
    return CallMeta(
        told_present=present, listeners=listeners, concerned=concerned, reference=reference
    )


def passed(answered: Relayed[ToolOutcome] | RelayedCallRefusal) -> Relayed[ToolOutcome]:
    """The answer of a relayed call that the front let through, whatever its tool's outcome."""
    if not isinstance(answered, Relayed):
        raise AssertionError(f"the front lets the relayed call through: {answered}")
    return answered
