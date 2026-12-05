"""The verified caller of a request to the person front."""

from __future__ import annotations

from dataclasses import dataclass

from agents.turn import Principal


@dataclass(frozen=True)
class Caller:
    """The verified caller and whether it is an agent account of the realm. An app's gate sets
    ``agent_account`` when the verified access token's ``groups`` claim holds the realm's agent
    group; only an agent account reads the party fields of a record."""

    principal: Principal
    agent_account: bool = False
