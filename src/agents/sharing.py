"""Who may share a place with a realm agent, and what may be public, on platform's served list.

Platform's people-sharing service owns the list: each person's choice to share places with
agents, a separate switch for what she stands at to be public, and which accounts are realm
agents. This module parses the list's bytes and decides over it; it keeps no state, reads no
clock and performs no I/O, so an app's core may import it. The app fetches the list with
``agents.sharing_fetch`` and passes it in with ``now``.

Only a valid list, unexpired and of a known version, says that a person omitted from it said no.
No valid list is unknown: ``shares_with_agents`` answers ``Admission.NO_LIST`` and ``is_public``
answers false, which closes places and ends public views and erases nothing.

The app knows a realm agent at its place from how it seated it, never from the list (CALLING-57).
It stores the wide set of ``PersonRequest.call`` with an item for ``is_public``, or ``None`` for a
call without ``CallMeta``. ``agent_accounts`` makes nobody yes or public.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime, timedelta
from enum import Enum
from typing import Annotated, Final

from pydantic import AwareDatetime, ConfigDict, Field, StrictInt, ValidationError
from pydantic_core import ErrorDetails

from agents.turn import NonEmptyUnicodeText, Principal, StrictModel

__all__ = [
    "Admission",
    "SHARING_LIST_MARGIN",
    "SHARING_POLL_INTERVAL",
    "SharingList",
    "SharingListError",
    "SharingListRefusal",
    "is_public",
    "shares_with_agents",
    "sharing_list_from_json",
    "valid_sharing_list",
]

# The format's maximum interval between a reader's fetches, and how far past its fetch a list may
# be valid; platform owns both numbers.
SHARING_POLL_INTERVAL: Final = timedelta(seconds=5)
SHARING_LIST_MARGIN: Final = timedelta(seconds=60)


class SharingList(StrictModel):
    """The served list: ``agents`` holds the subs whose choice is yes, ``public`` the subs whose
    switch is on and ``agent_accounts`` the subs of the realm's agents. Keys this version does not
    know are ignored."""

    model_config = ConfigDict(extra="ignore")

    # Not Literal[1]: that reads the JSON values true and 1.0 as version 1.
    version: Annotated[StrictInt, Field(ge=1, le=1)]
    issuer: NonEmptyUnicodeText
    valid_until: AwareDatetime
    agents: frozenset[str]
    public: frozenset[str]
    agent_accounts: frozenset[str]


class SharingListRefusal(Enum):
    """Why bytes are no list this module reads."""

    MALFORMED = "malformed"
    UNKNOWN_VERSION = "unknown_version"
    BEYOND_MARGIN = "beyond_margin"


class SharingListError(ValueError):
    """The bytes are no list this module reads; ``reason`` says why. The host then holds no list."""

    def __init__(self, reason: SharingListRefusal, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class Admission(Enum):
    """Whether a place may hold a realm agent: ``ADMITTED`` when everyone there is known yes,
    ``NOT_KNOWN_YES`` when a valid list does not say yes for someone, and ``NO_LIST`` when there is
    no valid list. ``NO_LIST`` is an outage, not a person's no: it refuses and closes, and never
    reaches an erase path. It never crosses the wire, and it is no truth value: compare with
    ``is Admission.ADMITTED``."""

    ADMITTED = "admitted"
    NOT_KNOWN_YES = "not_known_yes"
    NO_LIST = "no_list"

    def __bool__(self) -> bool:
        raise TypeError("an Admission is no truth value: compare with `is Admission.ADMITTED`")


def _is_unknown_version(error: ErrorDetails) -> bool:
    return error["loc"] == ("version",) and error["type"] in {
        "greater_than_equal",
        "less_than_equal",
    }


def sharing_list_from_json(data: bytes, *, fetched_at: datetime) -> SharingList:
    """Parse the served list, requiring all six keys, as fetched at ``fetched_at``.

    A list valid for longer than ``SHARING_LIST_MARGIN`` past its fetch is refused as
    ``BEYOND_MARGIN``; a ``valid_until`` at or before ``fetched_at`` still parses, because expiry is
    judged at use. A version that is an integer other than 1 is refused as ``UNKNOWN_VERSION``,
    whatever else the bytes hold, and every other malformation as ``MALFORMED``. ``fetched_at`` must
    be timezone-aware.
    """
    if fetched_at.utcoffset() is None:
        raise ValueError("fetched_at must be timezone-aware")
    try:
        parsed = SharingList.model_validate_json(data)
    except ValidationError as error:
        reason = SharingListRefusal.MALFORMED
        if any(_is_unknown_version(each) for each in error.errors()):
            reason = SharingListRefusal.UNKNOWN_VERSION
        raise SharingListError(
            reason, f"the sharing list is refused as {reason.value} ({error.error_count()} errors)"
        ) from error
    if parsed.valid_until - fetched_at > SHARING_LIST_MARGIN:
        raise SharingListError(
            SharingListRefusal.BEYOND_MARGIN,
            f"the sharing list is valid for longer than {SHARING_LIST_MARGIN} past its fetch",
        )
    return parsed


def valid_sharing_list(sharing: SharingList | None, now: datetime) -> SharingList | None:
    """The list while ``now`` lies before its ``valid_until``; ``None`` for no list and from the
    expiry on. The one expiry rule: every decision and every reader reads the list through it."""
    return sharing if sharing is not None and now < sharing.valid_until else None


def shares_with_agents(
    sharing: SharingList | None,
    principals: Collection[Principal],
    now: datetime,
    *,
    unidentified: int,
) -> Admission:
    """The one test of known yes for a place that holds or will hold a realm agent.

    ``principals`` are the participants the app can name; a person's own assistant carries her
    principal and counts as her. ``unidentified`` counts those it cannot name by ``iss`` and
    ``sub``, and any above zero is not known yes. With a valid list, the place is ``ADMITTED``
    when every principal has the list's issuer and a sub in ``agent_accounts`` or ``agents``, so
    two realm agents never refuse each other."""
    if unidentified < 0:
        raise ValueError("unidentified counts participants and cannot be negative")
    valid = valid_sharing_list(sharing, now)
    if valid is None:
        return Admission.NO_LIST
    yes = valid.agent_accounts | valid.agents
    known_yes = unidentified == 0 and all(
        each.iss == valid.issuer and each.sub in yes for each in principals
    )
    return Admission.ADMITTED if known_yes else Admission.NOT_KNOWN_YES


def is_public(
    sharing: SharingList | None, people: Collection[Principal] | None, now: datetime
) -> bool:
    """Whether an item is public: the list is valid and every person in its wide set, which holds
    persons only, has the list's issuer and a sub in both ``agents`` and ``public``. An empty wide
    set is public on a valid list; ``None`` means the item's people are unknown (its call carried
    no sets) and is never public."""
    valid = valid_sharing_list(sharing, now)
    return (
        people is not None
        and valid is not None
        and all(
            each.iss == valid.issuer and each.sub in valid.agents and each.sub in valid.public
            for each in people
        )
    )
