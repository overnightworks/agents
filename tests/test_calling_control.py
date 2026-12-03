"""What the control shows of the calling standard: offers, the view, tokens and the row key."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from datetime import timedelta
from itertools import product

import pytest

from agents.calling import (
    CallOutcome,
    ControlOutcome,
    ControlRefusal,
    InviteRefusal,
    Offer,
    OfferState,
    OwnerAt,
    control_outcome,
    control_refusal,
    control_view,
    offer,
    row_key,
)
from agents.member import AcceptInvitationRefusal
from tests.support.calling_facts import (
    call_facts,
    entry,
    failing_call,
    now,
    open_invitation,
    seated_facts,
)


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
        ([InviteRefusal.NOT_EVERYONE_AGREED], True, True, False, True),
        ([InviteRefusal.NO_SHARING_LIST], True, True, False, True),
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
        "a present member still sees the agent whose place is not known yes",
        "a present member still sees the agent under no sharing list",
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
        (InviteRefusal.NOT_EVERYONE_AGREED, ControlRefusal.NOT_EVERYONE_AGREED),
        (AcceptInvitationRefusal.NOT_EVERYONE_AGREED, ControlRefusal.NOT_EVERYONE_AGREED),
        (InviteRefusal.NO_SHARING_LIST, ControlRefusal.TRY_AGAIN),
        (AcceptInvitationRefusal.NO_SHARING_LIST, ControlRefusal.TRY_AGAIN),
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
        (CallOutcome.NOT_EVERYONE_AGREED, ControlOutcome.NOT_EVERYONE_AGREED),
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


@pytest.mark.parametrize(
    "token", [ControlRefusal.NOT_EVERYONE_AGREED, ControlOutcome.NOT_EVERYONE_AGREED]
)
def test_the_controls_token_for_a_place_that_is_not_known_yes_has_the_name_design_declared(
    token: ControlRefusal | ControlOutcome,
) -> None:
    assert token == "not-everyone-agreed"
