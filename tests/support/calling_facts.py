"""Builders for what the calling standard decides: the facts, the book and the invitation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from agents.calling import (
    AcceptFacts,
    BookEntry,
    CallFacts,
    CallOutcome,
    EndedCall,
    Invited,
    InviteRefusal,
    OpenInvitation,
    OwnerAt,
    SeatedFacts,
    callers_group,
    invite,
)
from agents.member import (
    AcceptInvitationArguments,
    DeclineInvitationArguments,
    DeclineInvitationReason,
    PlaceRef,
)
from agents.sharing import Admission


def now() -> datetime:
    return datetime(2026, 11, 22, 12, 0, tzinfo=UTC)


def place() -> PlaceRef:
    return PlaceRef(kind="room", id="r-1")


def open_invitation(**changes: object) -> OpenInvitation:
    fields: dict[str, object] = {
        "id": "i-1",
        "expires_at": now() + timedelta(seconds=30),
        "owner": "owner-1",
        "bound_to": "seat-1",
        "inviter": "person-1",
    }
    return OpenInvitation.model_validate(fields | changes)


def ended_call(**changes: object) -> EndedCall:
    fields: dict[str, object] = {
        "inviter": "person-1",
        "outcome": CallOutcome.NO_ANSWER,
        "at": now(),
    }
    return EndedCall.model_validate(fields | changes)


def entry(
    epoch: int = 3,
    invitation: OpenInvitation | None = None,
    ended_call: EndedCall | None = None,
) -> BookEntry:
    return BookEntry(epoch=epoch, invitation=invitation, ended_call=ended_call)


def call_facts(**changes: object) -> CallFacts:
    fields: dict[str, object] = {
        "inviter": "person-1",
        "inviter_present": True,
        "inviter_groups": frozenset({callers_group("owner-1")}),
        "agent_listens": True,
        "agent_seated": False,
        "owner": "owner-1",
        "owner_at": OwnerAt.AT_BINDING,
        "bound_to": "seat-1",
        "seat_free": True,
    }
    return CallFacts.model_validate(fields | changes)


def accept_facts(**changes: object) -> AcceptFacts:
    fields: dict[str, object] = {
        "lease_owner": "owner-1",
        "owner_at": OwnerAt.AT_BINDING,
        "agent_seated": False,
        "seat_free": True,
    }
    return AcceptFacts.model_validate(fields | changes)


def acceptance(invitation: str = "i-1", epoch: int = 3) -> AcceptInvitationArguments:
    return AcceptInvitationArguments(place=place(), invitation=invitation, epoch=epoch)


def decline(invitation: str = "i-1", epoch: int = 3) -> DeclineInvitationArguments:
    return DeclineInvitationArguments(
        place=place(), invitation=invitation, epoch=epoch, reason=DeclineInvitationReason.BUSY
    )


def failing_fact(refusal: InviteRefusal) -> dict[str, object]:
    return {
        InviteRefusal.NOT_PRESENT: {"inviter_present": False},
        InviteRefusal.NOT_A_MEMBER: {"inviter_groups": frozenset()},
        InviteRefusal.NOT_EVERYONE_AGREED: {"present_admission": Admission.NOT_KNOWN_YES},
        InviteRefusal.NO_SHARING_LIST: {"present_admission": Admission.NO_LIST},
        InviteRefusal.ALREADY_THERE: {"agent_seated": True},
        InviteRefusal.NOT_LISTENING: {"agent_listens": False},
        InviteRefusal.OWNER_ABSENT: {"owner_at": OwnerAt.ABSENT},
        InviteRefusal.OWNER_AWAY: {"owner_at": OwnerAt.AWAY},
        InviteRefusal.OWNER_ELSEWHERE: {"owner_at": OwnerAt.ELSEWHERE},
        InviteRefusal.NO_FREE_SEAT: {"seat_free": False},
    }.get(refusal, {})


def failing_call(*refusals: InviteRefusal) -> tuple[BookEntry | None, CallFacts]:
    facts: dict[str, object] = {}
    for refusal in refusals:
        facts |= failing_fact(refusal)
    book = (
        entry(invitation=open_invitation(inviter="person-2"))
        if InviteRefusal.INVITED_BY_ANOTHER in refusals
        else None
    )
    return book, call_facts(**facts)


def call_with_failing(*refusals: InviteRefusal) -> Invited | InviteRefusal:
    book, facts = failing_call(*refusals)
    return invite(book, facts, invitation_id="i-new", now=now())


def seated_facts(**changes: object) -> SeatedFacts:
    fields: dict[str, object] = {
        "viewer_present": True,
        "viewer": "person-1",
        "viewer_groups": frozenset(),
        "owner": "owner-1",
        "place_right": False,
    }
    return SeatedFacts.model_validate(fields | changes)
