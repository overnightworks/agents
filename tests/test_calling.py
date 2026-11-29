"""What the calling standard decides on facts an app supplies: every decision, pure."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from datetime import UTC, datetime, timedelta
from itertools import product
from typing import Literal

import pytest

from agents.calling import (
    Accepted,
    AcceptFacts,
    AcceptRefused,
    BookEntry,
    CallFacts,
    CallOutcome,
    ControlOutcome,
    ControlRefusal,
    Ended,
    Invited,
    InviteRefusal,
    Offer,
    OfferState,
    OpenInvitation,
    OwnerAt,
    SeatedFacts,
    after_send_away,
    check_accept,
    check_decline,
    control_outcome,
    control_refusal,
    control_view,
    expired,
    invite,
    offer,
    owner_left,
    row_key,
    send_away_allowed,
    standing,
)
from agents.member import (
    INVITATION_SECONDS,
    AcceptInvitationArguments,
    AcceptInvitationRefusal,
    DeclineInvitationArguments,
    DeclineInvitationReason,
    DeclineInvitationRefusal,
    Invitation,
    ParentPlace,
    PlaceRef,
    Standing,
    StandingState,
)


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


def entry(epoch: int = 3, invitation: OpenInvitation | None = None) -> BookEntry:
    return BookEntry(epoch=epoch, invitation=invitation)


def call_facts(**changes: object) -> CallFacts:
    fields: dict[str, object] = {
        "inviter": "person-1",
        "inviter_present": True,
        "inviter_is_member": True,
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
        "holds_lease": True,
        "owner": "owner-1",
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


def standing_call(
    held: Literal[StandingState.ACTIVE, StandingState.PAUSED] | None,
    book: BookEntry | None,
    *,
    serves_view: bool = False,
    parent: ParentPlace | None = None,
) -> Standing | None:
    return standing(book, place(), held=held, serves_view=serves_view, parent=parent, now=now())


def failing_fact(refusal: InviteRefusal) -> dict[str, object]:
    return {
        InviteRefusal.NOT_PRESENT: {"inviter_present": False},
        InviteRefusal.NOT_A_MEMBER: {"inviter_is_member": False},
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
        "viewer_is_member": False,
        "viewer_is_owner": False,
        "place_right": False,
    }
    return SeatedFacts.model_validate(fields | changes)


@pytest.mark.parametrize("refusal", list(InviteRefusal))
def test_a_call_is_refused_for_the_one_fact_that_fails_calling_1_to_6(
    refusal: InviteRefusal,
) -> None:
    assert call_with_failing(refusal) == refusal


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (InviteRefusal.NOT_PRESENT, InviteRefusal.NOT_A_MEMBER),
        (InviteRefusal.NOT_A_MEMBER, InviteRefusal.ALREADY_THERE),
        (InviteRefusal.ALREADY_THERE, InviteRefusal.NOT_LISTENING),
        (InviteRefusal.NOT_LISTENING, InviteRefusal.INVITED_BY_ANOTHER),
        (InviteRefusal.INVITED_BY_ANOTHER, InviteRefusal.OWNER_ABSENT),
        (InviteRefusal.INVITED_BY_ANOTHER, InviteRefusal.OWNER_AWAY),
        (InviteRefusal.INVITED_BY_ANOTHER, InviteRefusal.OWNER_ELSEWHERE),
        (InviteRefusal.INVITED_BY_ANOTHER, InviteRefusal.NO_FREE_SEAT),
        (InviteRefusal.OWNER_ABSENT, InviteRefusal.NO_FREE_SEAT),
        (InviteRefusal.OWNER_AWAY, InviteRefusal.NO_FREE_SEAT),
        (InviteRefusal.OWNER_ELSEWHERE, InviteRefusal.NO_FREE_SEAT),
    ],
)
def test_the_first_refusal_in_the_ruled_order_wins_calling_1_to_6(
    first: InviteRefusal, second: InviteRefusal
) -> None:
    assert call_with_failing(second, first) == first


def test_the_same_inviters_open_invitation_is_returned_unchanged_calling_5() -> None:
    book = entry(epoch=2, invitation=open_invitation())

    result = invite(book, call_facts(), invitation_id="i-new", now=now())

    assert result == Invited(
        entry=book,
        invitation=Invitation(id="i-1", epoch=2, expires_at=now() + timedelta(seconds=30)),
    )


def test_the_same_inviters_open_invitation_stands_whatever_the_owner_and_the_seat_say() -> None:
    book = entry(invitation=open_invitation())
    facts = call_facts(owner_at=OwnerAt.ABSENT, seat_free=False)

    result = invite(book, facts, invitation_id="i-new", now=now())

    assert isinstance(result, Invited)
    assert result.entry == book


def test_the_same_inviters_open_invitation_is_still_refused_when_the_agent_does_not_listen() -> (
    None
):
    book = entry(invitation=open_invitation())

    result = invite(book, call_facts(agent_listens=False), invitation_id="i-new", now=now())

    assert result == InviteRefusal.NOT_LISTENING


@pytest.mark.parametrize("inviter", ["person-1", "person-2"])
@pytest.mark.parametrize("remaining_seconds", [0, -1])
def test_an_invitation_that_is_no_longer_open_counts_as_none_calling_8(
    inviter: str, remaining_seconds: int
) -> None:
    lapsed = open_invitation(
        inviter=inviter, expires_at=now() + timedelta(seconds=remaining_seconds)
    )

    result = invite(entry(invitation=lapsed), call_facts(), invitation_id="i-new", now=now())

    assert isinstance(result, Invited)
    assert result.invitation.id == "i-new"


@pytest.mark.parametrize(("book", "epoch"), [(None, 0), (entry(epoch=4), 4)])
def test_a_new_invitation_lasts_invitation_seconds_and_keeps_the_epoch_calling_6(
    book: BookEntry | None, epoch: int
) -> None:
    expires_at = now() + timedelta(seconds=INVITATION_SECONDS)
    opened = OpenInvitation(
        id="i-new", expires_at=expires_at, owner="owner-1", bound_to="seat-1", inviter="person-1"
    )

    result = invite(book, call_facts(), invitation_id="i-new", now=now())

    assert result == Invited(
        entry=BookEntry(epoch=epoch, invitation=opened),
        invitation=Invitation(id="i-new", epoch=epoch, expires_at=expires_at),
    )


@pytest.mark.parametrize(
    ("book", "arguments", "facts"),
    [
        pytest.param(None, acceptance(), accept_facts(), id="no row"),
        pytest.param(entry(), acceptance(), accept_facts(), id="no invitation"),
        pytest.param(
            entry(invitation=open_invitation()), acceptance("i-0"), accept_facts(), id="other id"
        ),
        pytest.param(
            entry(invitation=open_invitation()),
            acceptance(epoch=2),
            accept_facts(),
            id="other epoch",
        ),
        pytest.param(
            entry(invitation=open_invitation()),
            acceptance(),
            accept_facts(owner="owner-2"),
            id="other owner",
        ),
        pytest.param(
            entry(invitation=open_invitation()),
            acceptance(),
            accept_facts(agent_seated=True),
            id="already seated",
        ),
        pytest.param(
            entry(invitation=open_invitation()),
            acceptance(),
            accept_facts(holds_lease=False),
            id="no lease",
        ),
        pytest.param(
            entry(invitation=open_invitation(expires_at=now())),
            acceptance(),
            accept_facts(),
            id="expired",
        ),
        pytest.param(
            entry(invitation=open_invitation()),
            acceptance(),
            accept_facts(owner_at=OwnerAt.ABSENT, seat_free=False, holds_lease=False),
            id="stale before owner and seat",
        ),
    ],
)
def test_a_stale_accept_changes_nothing_calling_7(
    book: BookEntry | None, arguments: AcceptInvitationArguments, facts: AcceptFacts
) -> None:
    result = check_accept(book, arguments, facts, now=now())

    assert result == AcceptRefused(refusal=AcceptInvitationRefusal.STALE_INVITATION, ended=None)


@pytest.mark.parametrize(
    ("facts", "refusal", "outcome"),
    [
        pytest.param(
            accept_facts(owner_at=OwnerAt.ELSEWHERE),
            AcceptInvitationRefusal.TWO_SEATS,
            CallOutcome.OWNER_AWAY,
            id="two seats",
        ),
        pytest.param(
            accept_facts(owner_at=OwnerAt.ELSEWHERE, seat_free=False),
            AcceptInvitationRefusal.TWO_SEATS,
            CallOutcome.OWNER_AWAY,
            id="two seats before busy",
        ),
        pytest.param(
            accept_facts(owner_at=OwnerAt.ABSENT),
            AcceptInvitationRefusal.SPONSOR_AWAY,
            CallOutcome.OWNER_AWAY,
            id="owner absent",
        ),
        pytest.param(
            accept_facts(owner_at=OwnerAt.AWAY),
            AcceptInvitationRefusal.SPONSOR_AWAY,
            CallOutcome.OWNER_AWAY,
            id="owner away",
        ),
        pytest.param(
            accept_facts(seat_free=False),
            AcceptInvitationRefusal.BUSY,
            CallOutcome.BUSY,
            id="no free seat",
        ),
    ],
)
def test_a_refused_accept_ends_the_call_with_its_outcome_calling_7(
    facts: AcceptFacts, refusal: AcceptInvitationRefusal, outcome: CallOutcome
) -> None:
    book = entry(epoch=3, invitation=open_invitation())

    result = check_accept(book, acceptance(), facts, now=now())

    assert result == AcceptRefused(
        refusal=refusal,
        ended=Ended(entry=entry(epoch=3), inviter="person-1", outcome=outcome, at=now()),
    )


def test_an_accept_clears_the_invitation_and_keeps_the_epoch_calling_7() -> None:
    book = entry(epoch=3, invitation=open_invitation())

    result = check_accept(book, acceptance(), accept_facts(), now=now())

    assert result == Accepted(entry=entry(epoch=3))


@pytest.mark.parametrize(
    ("book", "arguments"),
    [
        pytest.param(None, decline(), id="no row"),
        pytest.param(entry(), decline(), id="no invitation"),
        pytest.param(entry(invitation=open_invitation()), decline("i-0"), id="other id"),
        pytest.param(entry(invitation=open_invitation()), decline(epoch=2), id="other epoch"),
        pytest.param(entry(invitation=open_invitation(expires_at=now())), decline(), id="expired"),
    ],
)
def test_a_stale_decline_is_refused_calling_30(
    book: BookEntry | None, arguments: DeclineInvitationArguments
) -> None:
    assert check_decline(book, arguments, now=now()) == DeclineInvitationRefusal.STALE_INVITATION


def test_a_decline_ends_the_call_busy_and_keeps_the_epoch_calling_30_31() -> None:
    book = entry(epoch=3, invitation=open_invitation())

    result = check_decline(book, decline(), now=now())

    assert result == Ended(
        entry=entry(epoch=3), inviter="person-1", outcome=CallOutcome.BUSY, at=now()
    )


@pytest.mark.parametrize("seconds_after_expiry", [0, 5])
def test_an_invitation_that_is_no_longer_open_ends_with_no_answer_at_its_expiry_calling_8(
    seconds_after_expiry: int,
) -> None:
    lapsed = open_invitation(expires_at=now() - timedelta(seconds=seconds_after_expiry))
    book = entry(epoch=3, invitation=lapsed)

    assert expired(book, now=now()) == Ended(
        entry=entry(epoch=3),
        inviter="person-1",
        outcome=CallOutcome.NO_ANSWER,
        at=lapsed.expires_at,
    )


@pytest.mark.parametrize(
    "book", [None, entry(), entry(invitation=open_invitation())], ids=["no row", "none", "open"]
)
def test_an_open_invitation_or_none_does_not_expire_calling_8(book: BookEntry | None) -> None:
    assert expired(book, now=now()) is None


def test_an_open_invitation_ends_with_owner_away_when_its_owner_leaves_calling_6() -> None:
    book = entry(epoch=3, invitation=open_invitation())

    assert owner_left(book, now=now()) == Ended(
        entry=entry(epoch=3), inviter="person-1", outcome=CallOutcome.OWNER_AWAY, at=now()
    )


@pytest.mark.parametrize(
    "book",
    [None, entry(), entry(invitation=open_invitation(expires_at=now()))],
    ids=["no row", "no invitation", "expired"],
)
def test_an_owner_leaving_ends_no_invitation_that_is_not_open_calling_6(
    book: BookEntry | None,
) -> None:
    assert owner_left(book, now=now()) is None


@pytest.mark.parametrize(
    ("member", "owner", "right"), [c for c in product([False, True], repeat=3) if any(c)]
)
def test_a_present_sender_with_any_one_title_may_send_away_calling_9(
    member: bool, owner: bool, right: bool
) -> None:
    assert send_away_allowed(
        sender_present=True, sender_is_member=member, sender_is_owner=owner, place_right=right
    )


def test_a_present_sender_with_no_title_may_not_send_away_calling_9() -> None:
    assert not send_away_allowed(
        sender_present=True, sender_is_member=False, sender_is_owner=False, place_right=False
    )


@pytest.mark.parametrize(("member", "owner", "right"), list(product([False, True], repeat=3)))
def test_an_absent_sender_may_not_send_away_whatever_their_titles_calling_9(
    member: bool, owner: bool, right: bool
) -> None:
    assert not send_away_allowed(
        sender_present=False, sender_is_member=member, sender_is_owner=owner, place_right=right
    )


@pytest.mark.parametrize(
    ("book", "epoch"),
    [
        (entry(epoch=2, invitation=open_invitation()), 3),
        (entry(epoch=0), 1),
        (None, 1),
    ],
)
def test_a_send_away_raises_the_epoch_and_drops_the_invitation_calling_10(
    book: BookEntry | None, epoch: int
) -> None:
    assert after_send_away(book) == BookEntry(epoch=epoch, invitation=None)


@pytest.mark.parametrize("held", [StandingState.ACTIVE, StandingState.PAUSED])
@pytest.mark.parametrize("book", [None, entry(invitation=open_invitation())])
def test_a_held_place_stands_as_its_state_with_no_invitation_calling_27(
    held: Literal[StandingState.ACTIVE, StandingState.PAUSED], book: BookEntry | None
) -> None:
    assert standing_call(held, book) == Standing(place=place(), state=held)


def test_an_open_invitation_stands_as_invited_calling_27() -> None:
    book = entry(epoch=2, invitation=open_invitation())

    assert standing_call(None, book) == Standing(
        place=place(),
        state=StandingState.INVITED,
        invitation=Invitation(id="i-1", epoch=2, expires_at=now() + timedelta(seconds=30)),
    )


@pytest.mark.parametrize(
    "book",
    [None, entry(), entry(invitation=open_invitation(expires_at=now()))],
    ids=["no row", "no invitation", "expired"],
)
def test_a_place_neither_held_nor_invited_has_no_standing_calling_27(
    book: BookEntry | None,
) -> None:
    assert standing_call(None, book) is None


@pytest.mark.parametrize("held", [None, StandingState.ACTIVE])
def test_a_standing_carries_serves_view_and_parent_calling_27(
    held: Literal[StandingState.ACTIVE, StandingState.PAUSED] | None,
) -> None:
    parent = ParentPlace(app="https://parent.example/mcp", place=PlaceRef(kind="hall", id="h-1"))

    result = standing_call(
        held, entry(invitation=open_invitation()), serves_view=True, parent=parent
    )

    assert result is not None
    assert (result.serves_view, result.parent) == (True, parent)


def test_a_book_entry_with_an_open_invitation_round_trips_through_json() -> None:
    book = entry(epoch=2, invitation=open_invitation())

    assert BookEntry.model_validate_json(book.model_dump_json()) == book


@pytest.mark.parametrize("refusal", list(InviteRefusal))
def test_an_offer_is_the_refusal_a_call_would_get_calling_1_to_5(refusal: InviteRefusal) -> None:
    book, facts = failing_call(refusal)

    assert offer(book, facts, now=now()) == Offer(answer=refusal)


def test_an_offer_is_available_for_a_call_that_would_stand_calling_4_14() -> None:
    assert offer(None, call_facts(), now=now()) == Offer(answer=OfferState.AVAILABLE)


def test_an_offer_is_inviting_with_the_end_of_the_viewers_own_invitation_calling_5_14() -> None:
    expires_at = now() + timedelta(seconds=45)
    book = entry(invitation=open_invitation(expires_at=expires_at))

    assert offer(book, call_facts(), now=now()) == Offer(
        answer=OfferState.INVITING, ends_at=expires_at
    )


@pytest.mark.parametrize(
    "fields",
    [
        {"answer": OfferState.AVAILABLE, "ends_at": now()},
        {"answer": InviteRefusal.ALREADY_THERE, "ends_at": now()},
        {"answer": OfferState.INVITING},
    ],
    ids=["available with an end", "a refusal with an end", "inviting without an end"],
)
def test_an_offer_has_an_end_exactly_when_it_is_inviting_calling_5_14(
    fields: dict[str, object],
) -> None:
    with pytest.raises(ValueError, match="inviting"):
        Offer.model_validate(fields)


def test_an_offer_is_inviting_whatever_the_owner_and_the_seat_say_calling_5() -> None:
    book = entry(invitation=open_invitation())
    facts = call_facts(owner_at=OwnerAt.ABSENT, seat_free=False)

    assert offer(book, facts, now=now()).answer == OfferState.INVITING


@pytest.mark.parametrize("inviter", ["person-1", "person-2"])
def test_an_invitation_that_is_no_longer_open_leaves_the_agent_available_calling_8(
    inviter: str,
) -> None:
    lapsed = open_invitation(inviter=inviter, expires_at=now())

    assert offer(entry(invitation=lapsed), call_facts(), now=now()) == Offer(
        answer=OfferState.AVAILABLE
    )


@pytest.mark.parametrize(
    "title",
    [{"viewer_is_member": True}, {"viewer_is_owner": True}, {"place_right": True}],
    ids=["member", "owner", "place right"],
)
def test_a_seated_agent_is_here_for_a_present_viewer_who_may_send_it_away_calling_16(
    title: dict[str, object],
) -> None:
    assert offer(None, seated_facts(**title), now=now()) == Offer(answer=OfferState.HERE)


def test_a_seated_agent_is_not_offered_to_a_present_viewer_without_the_title_calling_16() -> None:
    assert offer(None, seated_facts(), now=now()) == Offer(answer=InviteRefusal.NOT_A_MEMBER)


@pytest.mark.parametrize(("member", "owner", "right"), list(product([False, True], repeat=3)))
def test_a_seated_agent_is_not_offered_to_an_absent_viewer_whatever_their_titles_calling_16(
    member: bool, owner: bool, right: bool
) -> None:
    facts = seated_facts(
        viewer_present=False, viewer_is_member=member, viewer_is_owner=owner, place_right=right
    )

    assert offer(None, facts, now=now()) == Offer(answer=InviteRefusal.NOT_PRESENT)


def offer_with(answer: OfferState | InviteRefusal) -> Offer:
    return Offer(answer=answer, ends_at=now() if answer is OfferState.INVITING else None)


@pytest.mark.parametrize(
    ("answers", "present", "member", "right", "shown"),
    [
        ([OfferState.AVAILABLE], False, False, False, True),
        ([OfferState.INVITING], True, False, False, True),
        ([OfferState.HERE], False, False, False, True),
        ([], True, True, False, True),
        ([], True, False, True, True),
        ([InviteRefusal.NOT_LISTENING], True, True, False, True),
        ([], False, True, True, False),
        ([], True, False, False, False),
        ([InviteRefusal.NOT_A_MEMBER, InviteRefusal.OWNER_ABSENT], False, False, False, False),
    ],
    ids=[
        "an available agent shows it to an absent non-member",
        "an inviting agent shows it to a non-member",
        "a here agent shows it to an absent person",
        "a present member sees it with no agent",
        "the place's right sees it with no agent",
        "a present member sees it when every agent is refused",
        "an absent member with no agent does not",
        "a present non-member with no agent does not",
        "refused agents show it to nobody who is absent and no member",
    ],
)
def test_the_control_is_shown_to_whom_it_lists_an_agent_or_who_may_call_calling_17(
    answers: list[OfferState | InviteRefusal],
    present: bool,
    member: bool,
    right: bool,
    shown: bool,
) -> None:
    view = control_view(
        [offer_with(answer) for answer in answers],
        viewer_present=present,
        viewer_is_member=member,
        place_right=right,
        seat_free=True,
    )

    assert view.shown is shown


@pytest.mark.parametrize("answers", [[], [OfferState.AVAILABLE], [InviteRefusal.NOT_LISTENING]])
@pytest.mark.parametrize("seat_free", [True, False])
def test_the_control_is_full_exactly_when_the_place_has_no_free_seat_calling_17(
    answers: list[OfferState | InviteRefusal], seat_free: bool
) -> None:
    view = control_view(
        [offer_with(answer) for answer in answers],
        viewer_present=True,
        viewer_is_member=True,
        place_right=False,
        seat_free=seat_free,
    )

    assert view.full is not seat_free


@pytest.mark.parametrize("refusal", [*InviteRefusal, *AcceptInvitationRefusal])
def test_every_refusal_has_a_control_token_calling_24(
    refusal: InviteRefusal | AcceptInvitationRefusal,
) -> None:
    assert control_refusal(refusal) in set(ControlRefusal)


@pytest.mark.parametrize("outcome", list(CallOutcome))
def test_every_outcome_has_a_control_token_calling_24(outcome: CallOutcome) -> None:
    assert control_outcome(outcome) in set(ControlOutcome)


@pytest.mark.parametrize(
    ("refusal", "token"),
    [
        (InviteRefusal.NOT_PRESENT, ControlRefusal.NOT_ALLOWED),
        (InviteRefusal.NOT_A_MEMBER, ControlRefusal.NOT_ALLOWED),
        (InviteRefusal.OWNER_ABSENT, ControlRefusal.OWNER_ABSENT),
        (InviteRefusal.OWNER_AWAY, ControlRefusal.OWNER_ABSENT),
        (InviteRefusal.OWNER_ELSEWHERE, ControlRefusal.OWNER_ABSENT),
        (AcceptInvitationRefusal.SPONSOR_AWAY, ControlRefusal.OWNER_ABSENT),
        (AcceptInvitationRefusal.TWO_SEATS, ControlRefusal.OWNER_ABSENT),
        (InviteRefusal.NO_FREE_SEAT, ControlRefusal.PLACE_FULL),
        (AcceptInvitationRefusal.BUSY, ControlRefusal.PLACE_FULL),
        (InviteRefusal.ALREADY_THERE, ControlRefusal.AGENT_UNAVAILABLE),
        (InviteRefusal.NOT_LISTENING, ControlRefusal.AGENT_UNAVAILABLE),
        (InviteRefusal.INVITED_BY_ANOTHER, ControlRefusal.AGENT_UNAVAILABLE),
        (AcceptInvitationRefusal.STALE_INVITATION, ControlRefusal.AGENT_UNAVAILABLE),
    ],
    ids=lambda case: str(case),
)
def test_a_refusal_maps_onto_the_controls_reason_many_to_one_calling_24(
    refusal: InviteRefusal | AcceptInvitationRefusal, token: ControlRefusal
) -> None:
    assert control_refusal(refusal) is token


@pytest.mark.parametrize(
    ("outcome", "token"),
    [
        (CallOutcome.NO_ANSWER, ControlOutcome.NO_ANSWER),
        (CallOutcome.BUSY, ControlOutcome.BUSY),
        (CallOutcome.OWNER_AWAY, ControlOutcome.OWNER_ABSENT),
    ],
    ids=lambda case: str(case),
)
def test_an_outcome_maps_onto_the_controls_outcome_calling_14_24(
    outcome: CallOutcome, token: ControlOutcome
) -> None:
    assert control_outcome(outcome) is token


@pytest.mark.parametrize("principal", ["person-1", "agent-ünï"])
def test_the_row_key_is_the_same_for_the_same_secret_and_principal_calling_22(
    principal: str,
) -> None:
    first_key = row_key(b"secret-1", principal)
    second_key = row_key(b"secret-1", principal)

    assert first_key == second_key


@pytest.mark.parametrize(
    ("other_secret", "other_principal"),
    [(b"secret-2", "person-1"), (b"secret-1", "person-2")],
    ids=["another secret", "another principal"],
)
def test_the_row_key_differs_for_another_secret_or_principal_calling_22(
    other_secret: bytes, other_principal: str
) -> None:
    assert row_key(other_secret, other_principal) != row_key(b"secret-1", "person-1")


@pytest.mark.parametrize(
    "other_label",
    [b"agent-row-key\x00", b"other-app-agent-row-key\x00"],
    ids=["unprefixed label", "another app's label"],
)
def test_the_row_key_differs_from_the_key_under_another_apps_label_calling_22(
    other_label: bytes,
) -> None:
    secret, principal = b"secret-1", "person-1"
    digest = hmac.digest(secret, other_label + principal.encode(), hashlib.sha256)
    other_key = base64.urlsafe_b64encode(digest[:16]).rstrip(b"=").decode()

    assert row_key(secret, principal) != other_key


@pytest.mark.parametrize(
    ("secret", "principal"),
    [(b"", "person-1"), (b"secret-1", "")],
    ids=["empty secret", "empty principal"],
)
def test_the_row_key_refuses_an_empty_secret_or_principal_calling_22(
    secret: bytes, principal: str
) -> None:
    with pytest.raises(ValueError, match="row key"):
        row_key(secret, principal)


def test_the_row_key_is_22_url_safe_characters_with_no_padding_calling_22() -> None:
    assert re.fullmatch(r"[A-Za-z0-9_-]{22}", row_key(b"secret-1", "person-1"))
