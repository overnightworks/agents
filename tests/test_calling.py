"""What the calling standard decides on facts an app supplies: every decision, pure."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from itertools import product
from typing import Literal

import pytest

from agents import calling
from agents.calling import (
    NO_BOOK_ENTRY,
    Accepted,
    AcceptFacts,
    AcceptRefused,
    BookEntry,
    CallFacts,
    CallOutcome,
    Ended,
    Invited,
    InviteRefusal,
    Offer,
    OfferState,
    OpenInvitation,
    OwnerAt,
    after_send_away,
    callers_group,
    check_accept,
    check_decline,
    expired,
    invite,
    offer,
    owner_left,
    send_away_allowed,
    standing,
)
from agents.member import (
    INVITATION_SECONDS,
    AcceptInvitationArguments,
    AcceptInvitationRefusal,
    DeclineInvitationArguments,
    DeclineInvitationRefusal,
    Invitation,
    ParentPlace,
    PlaceRef,
    Standing,
    StandingState,
)
from agents.sharing import Admission
from tests.support.calling_facts import (
    accept_facts,
    acceptance,
    call_facts,
    call_with_failing,
    decline,
    ended_call,
    entry,
    now,
    open_invitation,
    place,
    seated_facts,
)


def standing_call(
    held: Literal[StandingState.ACTIVE, StandingState.PAUSED] | None,
    book: BookEntry | None,
    *,
    serves_view: bool = False,
    parent: ParentPlace | None = None,
) -> Standing | None:
    return standing(book, place(), held=held, serves_view=serves_view, parent=parent, now=now())


@pytest.mark.parametrize("refusal", list(InviteRefusal))
def test_a_call_is_refused_for_the_one_fact_that_fails_calling_1_to_6(
    refusal: InviteRefusal,
) -> None:
    assert call_with_failing(refusal) == refusal


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (InviteRefusal.NOT_PRESENT, InviteRefusal.NOT_A_MEMBER),
        (InviteRefusal.NOT_A_MEMBER, InviteRefusal.NOT_EVERYONE_AGREED),
        (InviteRefusal.NOT_A_MEMBER, InviteRefusal.NO_SHARING_LIST),
        (InviteRefusal.NOT_A_MEMBER, InviteRefusal.ALREADY_THERE),
        (InviteRefusal.NOT_PRESENT, InviteRefusal.NOT_EVERYONE_AGREED),
        (InviteRefusal.NOT_PRESENT, InviteRefusal.NO_SHARING_LIST),
        (InviteRefusal.NOT_EVERYONE_AGREED, InviteRefusal.ALREADY_THERE),
        (InviteRefusal.NO_SHARING_LIST, InviteRefusal.ALREADY_THERE),
        (InviteRefusal.NOT_EVERYONE_AGREED, InviteRefusal.INVITED_BY_ANOTHER),
        (InviteRefusal.NO_SHARING_LIST, InviteRefusal.NO_FREE_SEAT),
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


@pytest.mark.parametrize(
    ("admission", "refusal"),
    [
        (Admission.NOT_KNOWN_YES, InviteRefusal.NOT_EVERYONE_AGREED),
        (Admission.NO_LIST, InviteRefusal.NO_SHARING_LIST),
    ],
    ids=["not known yes", "no list"],
)
def test_the_same_inviters_open_invitation_is_refused_when_the_place_is_not_admitted_calling_60(
    admission: Admission, refusal: InviteRefusal
) -> None:
    book = entry(invitation=open_invitation())

    result = invite(book, call_facts(present_admission=admission), invitation_id="i-new", now=now())

    assert result == refusal


@pytest.mark.parametrize("admission", [Admission.ADMITTED, None], ids=["admitted", "no fact"])
def test_a_call_stands_when_the_place_is_admitted_or_the_app_passes_no_admission_calling_60(
    admission: Admission | None,
) -> None:
    result = invite(None, call_facts(present_admission=admission), invitation_id="i-new", now=now())

    assert isinstance(result, Invited)


@pytest.mark.parametrize("admission", [*Admission, None], ids=lambda case: str(case))
@pytest.mark.parametrize("facts", [call_facts, accept_facts], ids=["call", "accept"])
def test_the_facts_accept_every_admission_and_none(
    facts: Callable[..., CallFacts | AcceptFacts], admission: Admission | None
) -> None:
    assert facts(present_admission=admission).present_admission is admission


def test_a_host_names_the_admission_of_the_facts_from_agents_calling() -> None:
    assert "Admission" in calling.__all__
    assert calling.Admission is Admission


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


@pytest.mark.parametrize(
    ("book", "epoch"),
    [
        pytest.param(None, 0, id="no row"),
        pytest.param(NO_BOOK_ENTRY, 0, id="the entry of no row"),
        pytest.param(entry(epoch=4), 4, id="no ended call"),
        pytest.param(entry(epoch=4, ended_call=ended_call()), 4, id="a kept ended call"),
    ],
)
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
            accept_facts(lease_owner="owner-2"),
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
            accept_facts(lease_owner=None),
            id="no lease and no owner given",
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
            accept_facts(owner_at=OwnerAt.ABSENT, seat_free=False, lease_owner=None),
            id="stale before owner and seat",
        ),
        pytest.param(
            entry(invitation=open_invitation()),
            acceptance(),
            accept_facts(lease_owner=None, present_admission=Admission.NOT_KNOWN_YES),
            id="stale before not everyone agreed",
        ),
        pytest.param(
            entry(invitation=open_invitation()),
            acceptance(),
            accept_facts(lease_owner=None, present_admission=Admission.NO_LIST),
            id="stale before no sharing list",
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
        pytest.param(
            accept_facts(present_admission=Admission.NOT_KNOWN_YES),
            AcceptInvitationRefusal.NOT_EVERYONE_AGREED,
            CallOutcome.NOT_EVERYONE_AGREED,
            id="not everyone agreed",
        ),
        pytest.param(
            accept_facts(
                present_admission=Admission.NOT_KNOWN_YES,
                owner_at=OwnerAt.ELSEWHERE,
                seat_free=False,
            ),
            AcceptInvitationRefusal.NOT_EVERYONE_AGREED,
            CallOutcome.NOT_EVERYONE_AGREED,
            id="not everyone agreed before owner and seat",
        ),
    ],
)
def test_a_refused_accept_ends_the_call_with_its_outcome_calling_7(
    facts: AcceptFacts, refusal: AcceptInvitationRefusal, outcome: CallOutcome
) -> None:
    book = entry(epoch=3, invitation=open_invitation())

    result = check_accept(book, acceptance(), facts, now=now())

    kept = ended_call(outcome=outcome)
    assert result == AcceptRefused(
        refusal=refusal,
        ended=Ended(
            entry=entry(epoch=3, ended_call=kept), inviter="person-1", outcome=outcome, at=now()
        ),
    )


@pytest.mark.parametrize(
    "facts",
    [
        accept_facts(present_admission=Admission.NO_LIST),
        accept_facts(
            present_admission=Admission.NO_LIST, owner_at=OwnerAt.ELSEWHERE, seat_free=False
        ),
    ],
    ids=["no sharing list", "no sharing list before owner and seat"],
)
def test_an_accept_under_no_valid_list_changes_nothing_calling_64_65(facts: AcceptFacts) -> None:
    book = entry(epoch=3, invitation=open_invitation())

    result = check_accept(book, acceptance(), facts, now=now())

    assert result == AcceptRefused(refusal=AcceptInvitationRefusal.NO_SHARING_LIST, ended=None)


@pytest.mark.parametrize("admission", [Admission.ADMITTED, None], ids=["admitted", "no fact"])
def test_an_accept_stands_when_the_place_is_admitted_or_the_app_passes_no_admission_calling_61(
    admission: Admission | None,
) -> None:
    book = entry(epoch=3, invitation=open_invitation())

    result = check_accept(book, acceptance(), accept_facts(present_admission=admission), now=now())

    assert result == Accepted(entry=entry(epoch=3))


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
        entry=entry(epoch=3, ended_call=ended_call(outcome=CallOutcome.BUSY)),
        inviter="person-1",
        outcome=CallOutcome.BUSY,
        at=now(),
    )


@pytest.mark.parametrize("seconds_after_expiry", [0, 5])
def test_an_invitation_that_is_no_longer_open_ends_with_no_answer_at_its_expiry_calling_8(
    seconds_after_expiry: int,
) -> None:
    lapsed = open_invitation(expires_at=now() - timedelta(seconds=seconds_after_expiry))
    book = entry(epoch=3, invitation=lapsed)

    assert expired(book, now=now()) == Ended(
        entry=entry(epoch=3, ended_call=ended_call(at=lapsed.expires_at)),
        inviter="person-1",
        outcome=CallOutcome.NO_ANSWER,
        at=lapsed.expires_at,
    )


@pytest.mark.parametrize(
    "book",
    [None, entry(), entry(invitation=open_invitation()), entry(ended_call=ended_call())],
    ids=["no row", "none", "open", "already ended"],
)
def test_an_open_invitation_or_none_does_not_expire_calling_8(book: BookEntry | None) -> None:
    assert expired(book, now=now()) is None


def test_an_open_invitation_ends_with_owner_away_when_its_owner_leaves_calling_6() -> None:
    book = entry(epoch=3, invitation=open_invitation())

    assert owner_left(book, now=now()) == Ended(
        entry=entry(epoch=3, ended_call=ended_call(outcome=CallOutcome.OWNER_AWAY)),
        inviter="person-1",
        outcome=CallOutcome.OWNER_AWAY,
        at=now(),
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


def may_call(person: str, groups: frozenset[str], owner: str) -> bool:
    facts = call_facts(inviter=person, inviter_groups=groups, owner=owner)
    return isinstance(invite(None, facts, invitation_id="i-new", now=now()), Invited)


def may_send_away(person: str, groups: frozenset[str], owner: str) -> bool:
    return send_away_allowed(
        sender_present=True,
        sender=person,
        sender_groups=groups,
        owner=owner,
        place_right=False,
    )


def sees_here(person: str, groups: frozenset[str], owner: str) -> bool:
    facts = seated_facts(viewer=person, viewer_groups=groups, owner=owner)
    return offer(None, facts, now=now()) == Offer(answer=OfferState.HERE)


each_decision = pytest.mark.parametrize(
    "may", [may_call, may_send_away, sees_here], ids=["call", "send-away", "seated offer"]
)


@pytest.mark.parametrize(
    ("person", "groups", "owner", "allowed"),
    [
        pytest.param("owner-1", [], "owner-1", True, id="the owner with no group"),
        pytest.param(
            "person-1", ["/agent-callers/owner-1"], "owner-1", True, id="the owner's group"
        ),
        pytest.param(
            "person-1",
            ["/agent-callers/owner-2", "/agent-callers/owner-1"],
            "owner-1",
            True,
            id="the owner's group among others",
        ),
        pytest.param("person-1", [], "owner-1", False, id="no group"),
        pytest.param(
            "owner-2", ["/agent-callers/owner-2"], "owner-1", False, id="another owner's group"
        ),
        pytest.param("person-1", ["/agent-callers/owner-1/sub"], "owner-1", False, id="a subgroup"),
        pytest.param("person-1", ["/agent-callers"], "owner-1", False, id="the parent group"),
        pytest.param(
            "person-1",
            ["/agent-callers/owner-10"],
            "owner-1",
            False,
            id="a group that only starts the same",
        ),
        pytest.param("person-1", ["/members"], "owner-1", False, id="a group of no owner"),
        pytest.param("owner-1", [], "owner-2", False, id="the former owner of a re-owned agent"),
        pytest.param(
            "person-1",
            ["/agent-callers/owner-1"],
            "owner-2",
            False,
            id="the former owner's group after re-owning",
        ),
        pytest.param("owner-2", [], "owner-2", True, id="the new owner of a re-owned agent"),
    ],
)
@each_decision
def test_only_the_owner_or_a_holder_of_exactly_that_owners_group_may_calling_9_19_86(
    may: Callable[[str, frozenset[str], str], bool],
    person: str,
    groups: list[str],
    owner: str,
    allowed: bool,
) -> None:
    assert may(person, frozenset(groups), owner) is allowed


@pytest.mark.parametrize("owner", ["owner-1/sub", "/owner-1"], ids=["inner slash", "lead slash"])
@each_decision
def test_an_owner_id_with_a_slash_is_refused_loudly_even_for_that_owner_calling_19(
    may: Callable[[str, frozenset[str], str], bool], owner: str
) -> None:
    with pytest.raises(ValueError, match="owner id"):
        may(owner, frozenset(), owner)


@pytest.mark.parametrize("owner", ["owner-1/sub", "/owner-1", ""], ids=["inner", "lead", "empty"])
def test_no_group_path_is_spelled_for_an_owner_id_that_names_no_single_group_calling_19(
    owner: str,
) -> None:
    with pytest.raises(ValueError, match="owner id"):
        callers_group(owner)


def send_away_with(*, present: bool, member: bool, owner: bool, right: bool) -> bool:
    return send_away_allowed(
        sender_present=present,
        sender="owner-1" if owner else "person-1",
        sender_groups=frozenset({callers_group("owner-1")}) if member else frozenset(),
        owner="owner-1",
        place_right=right,
    )


@pytest.mark.parametrize(
    ("member", "owner", "right"), [c for c in product([False, True], repeat=3) if any(c)]
)
def test_a_present_sender_with_any_one_title_may_send_away_calling_9(
    member: bool, owner: bool, right: bool
) -> None:
    assert send_away_with(present=True, member=member, owner=owner, right=right)


def test_a_present_sender_with_no_title_may_not_send_away_calling_9() -> None:
    assert not send_away_with(present=True, member=False, owner=False, right=False)


@pytest.mark.parametrize(("member", "owner", "right"), list(product([False, True], repeat=3)))
def test_an_absent_sender_may_not_send_away_whatever_their_titles_calling_9_81(
    member: bool, owner: bool, right: bool
) -> None:
    assert not send_away_with(present=False, member=member, owner=owner, right=right)


@pytest.mark.parametrize(
    ("book", "epoch"),
    [
        (entry(epoch=2, invitation=open_invitation()), 3),
        (entry(epoch=2, ended_call=ended_call()), 3),
        (entry(epoch=0), 1),
        (None, 1),
    ],
)
def test_a_send_away_raises_the_epoch_and_drops_the_invitation_calling_10(
    book: BookEntry | None, epoch: int
) -> None:
    assert after_send_away(book) == BookEntry(epoch=epoch)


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


@pytest.mark.parametrize(
    "book",
    [
        pytest.param(entry(epoch=2, invitation=open_invitation()), id="an open invitation"),
        pytest.param(
            entry(epoch=2, ended_call=ended_call(outcome=CallOutcome.BUSY)), id="an ended call"
        ),
    ],
)
def test_a_book_entry_round_trips_through_json_calling_14(book: BookEntry) -> None:
    assert BookEntry.model_validate_json(book.model_dump_json()) == book


def test_a_book_entry_stored_without_an_ended_call_reads_none_calling_14() -> None:
    assert BookEntry.model_validate({"epoch": 2}).ended_call is None


def test_a_book_entry_with_an_invitation_and_an_ended_call_is_refused_calling_14() -> None:
    with pytest.raises(ValueError, match="ended call"):
        BookEntry(epoch=2, invitation=open_invitation(), ended_call=ended_call())
