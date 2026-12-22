"""What the control shows of the calling standard: offers, the view, tokens and the row key."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from collections import Counter
from collections.abc import Callable
from datetime import timedelta
from itertools import product

import pytest

from agents.calling import (
    BookEntry,
    CallOutcome,
    ControlOutcome,
    ControlRefusal,
    ControlRowState,
    ControlView,
    InviteRefusal,
    Offer,
    OfferState,
    OwnerAt,
    callers_group,
    calls_again,
    control_outcome,
    control_refusal,
    control_row,
    control_view,
    forget_told,
    offer,
    row_key,
    told_outcome,
)
from agents.member import AcceptInvitationRefusal
from tests.support.calling_facts import (
    call_facts,
    ended_call,
    entry,
    failing_call,
    failing_fact,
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


@pytest.mark.parametrize(
    "facts",
    [
        {},
        failing_fact(InviteRefusal.NOT_EVERYONE_AGREED),
        failing_fact(InviteRefusal.NO_SHARING_LIST),
    ],
    ids=["no admission refusal", "not everyone agreed", "no sharing list"],
)
def test_an_offer_is_inviting_with_the_end_of_the_viewers_own_invitation_calling_5_14(
    facts: dict[str, object],
) -> None:
    expires_at = now() + timedelta(seconds=45)
    book = entry(invitation=open_invitation(expires_at=expires_at))

    assert offer(book, call_facts(**facts), now=now()) == Offer(
        answer=OfferState.INVITING, ends_at=expires_at
    )


ADMISSION_REFUSALS = (InviteRefusal.NOT_EVERYONE_AGREED, InviteRefusal.NO_SHARING_LIST)


@pytest.mark.parametrize("admission", ADMISSION_REFUSALS)
@pytest.mark.parametrize(
    "refusal",
    [
        InviteRefusal.INVITED_BY_ANOTHER,
        InviteRefusal.ALREADY_THERE,
        InviteRefusal.NOT_LISTENING,
        InviteRefusal.OWNER_ABSENT,
        InviteRefusal.OWNER_AWAY,
        InviteRefusal.OWNER_ELSEWHERE,
        InviteRefusal.NO_FREE_SEAT,
    ],
)
def test_an_agent_refused_for_the_admission_is_no_row_where_calling_1_to_5_offer_none_calling_55(
    admission: InviteRefusal, refusal: InviteRefusal
) -> None:
    book, facts = failing_call(admission, refusal)

    result = offer(book, facts, now=now())

    assert result == Offer(answer=refusal)
    assert control_row(result, None) is None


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
    [
        {"viewer_groups": frozenset({callers_group("owner-1")})},
        {"viewer": "owner-1"},
        {"place_right": True},
    ],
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
        viewer_present=False,
        viewer="owner-1" if owner else "person-1",
        viewer_groups=frozenset({callers_group("owner-1")}) if member else frozenset(),
        place_right=right,
    )

    assert offer(None, facts, now=now()) == Offer(answer=InviteRefusal.NOT_PRESENT)


def offer_with(answer: OfferState | InviteRefusal) -> Offer:
    return Offer(answer=answer, ends_at=now() if answer is OfferState.INVITING else None)


@pytest.mark.parametrize(
    ("answer", "again"),
    [
        pytest.param(OfferState.AVAILABLE, True, id="an available offer calls again"),
        pytest.param(InviteRefusal.NOT_EVERYONE_AGREED, True, id="not everyone agreed calls again"),
        pytest.param(InviteRefusal.NO_SHARING_LIST, True, id="no sharing list calls again"),
        pytest.param(OfferState.INVITING, False, id="an inviting offer does not"),
        pytest.param(OfferState.HERE, False, id="a here offer does not"),
        *[
            pytest.param(refusal, False, id=f"the refusal {refusal} does not")
            for refusal in InviteRefusal
            if refusal not in {InviteRefusal.NOT_EVERYONE_AGREED, InviteRefusal.NO_SHARING_LIST}
        ],
    ],
)
def test_an_ended_row_calls_again_for_an_available_offer_and_the_admission_refusals_calling_14_55(
    answer: OfferState | InviteRefusal, again: bool
) -> None:
    assert calls_again(offer_with(answer)) is again


HOLDS_A_GROUP = ["/agent-callers/owner-2"]


@pytest.mark.parametrize(
    ("answers", "present", "groups", "right", "shown"),
    [
        ([OfferState.AVAILABLE], False, [], False, True),
        ([OfferState.INVITING], True, [], False, True),
        ([OfferState.HERE], False, [], False, True),
        ([], True, HOLDS_A_GROUP, False, True),
        ([], True, ["/members", "/agent-callers/owner-2"], False, True),
        ([], True, [], True, True),
        ([InviteRefusal.NOT_LISTENING], True, HOLDS_A_GROUP, False, True),
        ([InviteRefusal.NOT_EVERYONE_AGREED], True, HOLDS_A_GROUP, False, True),
        ([InviteRefusal.NO_SHARING_LIST], True, HOLDS_A_GROUP, False, True),
        ([], False, HOLDS_A_GROUP, True, False),
        ([], True, [], False, False),
        ([], True, ["/agent-callers"], False, False),
        ([], True, ["/agent-callers/"], False, False),
        ([], True, ["/agent-callers/owner-2/sub"], False, False),
        ([], True, ["/team/agent-callers/owner-2", "/members"], False, False),
        ([InviteRefusal.NOT_A_MEMBER, InviteRefusal.OWNER_ABSENT], False, [], False, False),
    ],
    ids=[
        "an available agent shows it to an absent person with no group",
        "an inviting agent shows it to a person with no group",
        "a here agent shows it to an absent person",
        "a present holder of an owner's group sees it with no agent",
        "a present holder of an owner's group among others sees it with no agent",
        "the place's right sees it with no agent",
        "a present holder sees it when every agent is refused",
        "a present holder still sees the agent whose place is not known yes",
        "a present holder still sees the agent under no sharing list",
        "an absent holder with no agent does not",
        "a present person with no group and no agent does not",
        "the parent group alone shows it to nobody",
        "a group with no owner id shows it to nobody",
        "a subgroup alone shows it to nobody",
        "groups outside the callers parent show it to nobody",
        "refused agents show it to nobody who is absent and holds no group",
    ],
)
def test_the_control_is_shown_to_whom_it_lists_an_agent_or_who_may_call_calling_17(
    answers: list[OfferState | InviteRefusal],
    present: bool,
    groups: list[str],
    right: bool,
    shown: bool,
) -> None:
    view = control_view(
        [control_row(offer_with(answer), None) for answer in answers],
        viewer_present=present,
        viewer_groups=frozenset(groups),
        place_right=right,
        seat_free=True,
    )

    assert view.shown is shown


@pytest.mark.parametrize(
    ("owner_at", "seat_free", "outcome"),
    [
        (OwnerAt.ELSEWHERE, True, CallOutcome.OWNER_AWAY),
        (OwnerAt.AWAY, True, CallOutcome.OWNER_AWAY),
        (OwnerAt.AT_BINDING, False, CallOutcome.BUSY),
    ],
    ids=["owner elsewhere", "owner's connection lost", "last seat taken"],
)
def test_the_control_shows_an_owner_without_a_group_their_ended_call_calling_14_17_86(
    owner_at: OwnerAt, seat_free: bool, outcome: CallOutcome
) -> None:
    book = entry(ended_call=ended_call(inviter="owner-1", outcome=outcome))
    facts = call_facts(
        inviter="owner-1", inviter_groups=frozenset(), owner_at=owner_at, seat_free=seat_free
    )
    told = told_outcome(book, "owner-1", now=now(), told_for=timedelta(seconds=30))

    view = control_view(
        [control_row(offer(book, facts, now=now()), told)],
        viewer_present=True,
        viewer_groups=frozenset(),
        place_right=False,
        seat_free=seat_free,
    )

    assert view == ControlView(shown=True, full=not seat_free)


@pytest.mark.parametrize("answers", [[], [OfferState.AVAILABLE], [InviteRefusal.NOT_LISTENING]])
@pytest.mark.parametrize("seat_free", [True, False])
def test_the_control_is_full_exactly_when_the_place_has_no_free_seat_calling_83(
    answers: list[OfferState | InviteRefusal], seat_free: bool
) -> None:
    view = control_view(
        [control_row(offer_with(answer), None) for answer in answers],
        viewer_present=True,
        viewer_groups=frozenset(HOLDS_A_GROUP),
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


TOLD_FOR = timedelta(minutes=10)

TOLD_AGAIN_ANSWERS = [
    OfferState.AVAILABLE,
    InviteRefusal.OWNER_ABSENT,
    InviteRefusal.OWNER_AWAY,
    InviteRefusal.OWNER_ELSEWHERE,
    InviteRefusal.NO_FREE_SEAT,
    InviteRefusal.NOT_EVERYONE_AGREED,
    InviteRefusal.NO_SHARING_LIST,
]

NOT_OFFERED_REFUSALS = [
    InviteRefusal.NOT_PRESENT,
    InviteRefusal.NOT_A_MEMBER,
    InviteRefusal.ALREADY_THERE,
    InviteRefusal.NOT_LISTENING,
    InviteRefusal.INVITED_BY_ANOTHER,
]


def lapsed_for(elapsed: timedelta) -> BookEntry:
    return entry(invitation=open_invitation(expires_at=now() - elapsed))


def ended_for(elapsed: timedelta) -> BookEntry:
    return entry(ended_call=ended_call(at=now() - elapsed))


ended_or_lapsed = pytest.mark.parametrize(
    "book_for",
    [ended_for, lapsed_for],
    ids=["an ended call", "a lapsed invitation"],
)


@pytest.mark.parametrize("outcome", list(CallOutcome))
def test_the_ended_call_is_told_to_its_inviter_as_the_controls_outcome_calling_14(
    outcome: CallOutcome,
) -> None:
    book = entry(ended_call=ended_call(outcome=outcome))

    assert told_outcome(book, "person-1", now=now(), told_for=TOLD_FOR) is control_outcome(outcome)


@pytest.mark.parametrize("viewer", ["person-2", "owner-1"])
@ended_or_lapsed
def test_an_ended_call_is_told_to_nobody_but_its_inviter_calling_14(
    viewer: str, book_for: Callable[[timedelta], BookEntry]
) -> None:
    assert told_outcome(book_for(timedelta(0)), viewer, now=now(), told_for=TOLD_FOR) is None


@pytest.mark.parametrize(
    ("elapsed", "told"),
    [
        pytest.param(timedelta(0), True, id="at its end"),
        pytest.param(TOLD_FOR - timedelta(seconds=1), True, id="just before the bound"),
        pytest.param(TOLD_FOR, False, id="at the bound"),
        pytest.param(TOLD_FOR + timedelta(seconds=1), False, id="after the bound"),
    ],
)
@ended_or_lapsed
def test_an_ended_call_is_told_until_told_for_after_its_end_calling_14(
    book_for: Callable[[timedelta], BookEntry], elapsed: timedelta, told: bool
) -> None:
    outcome = told_outcome(book_for(elapsed), "person-1", now=now(), told_for=TOLD_FOR)

    assert (outcome is not None) is told


def test_an_ended_call_is_told_to_a_read_whose_clock_is_behind_its_end_calling_14() -> None:
    book = ended_for(timedelta(seconds=-5))

    assert told_outcome(book, "person-1", now=now(), told_for=TOLD_FOR) is not None


def test_a_lapsed_invitation_not_yet_written_is_told_as_no_answer_calling_8_14() -> None:
    outcome = told_outcome(
        lapsed_for(timedelta(seconds=5)), "person-1", now=now(), told_for=TOLD_FOR
    )

    assert outcome is control_outcome(CallOutcome.NO_ANSWER)


@pytest.mark.parametrize(
    "book",
    [None, entry(), entry(invitation=open_invitation())],
    ids=["no row", "no call", "an open invitation"],
)
def test_no_ended_call_is_told_calling_14(book: BookEntry | None) -> None:
    assert told_outcome(book, "person-1", now=now(), told_for=TOLD_FOR) is None


@pytest.mark.parametrize(
    "told_for", [timedelta(0), timedelta(seconds=-1)], ids=["zero", "negative"]
)
@pytest.mark.parametrize("decide", [told_outcome, forget_told], ids=["told_outcome", "forget_told"])
def test_a_told_for_that_is_not_positive_is_refused_calling_14(
    told_for: timedelta, decide: Callable[..., object]
) -> None:
    book = entry(ended_call=ended_call())
    arguments = ("person-1",) if decide is told_outcome else ()

    with pytest.raises(ValueError, match="told_for"):
        decide(book, *arguments, now=now(), told_for=told_for)


@pytest.mark.parametrize(
    "elapsed", [TOLD_FOR, TOLD_FOR + timedelta(days=1)], ids=["at the bound", "long after"]
)
@ended_or_lapsed
def test_an_ended_call_kept_long_enough_is_forgotten_and_the_epoch_stays_calling_14(
    book_for: Callable[[timedelta], BookEntry], elapsed: timedelta
) -> None:
    assert forget_told(book_for(elapsed), now=now(), told_for=TOLD_FOR) == entry()


@pytest.mark.parametrize(
    "book",
    [
        ended_for(TOLD_FOR - timedelta(seconds=1)),
        lapsed_for(TOLD_FOR - timedelta(seconds=1)),
        ended_for(timedelta(seconds=-5)),
        entry(invitation=open_invitation()),
        entry(),
    ],
    ids=["told ended call", "told lapsed invitation", "clock behind", "open invitation", "no call"],
)
def test_an_entry_still_told_or_with_no_ended_call_is_forgotten_by_nothing_calling_14(
    book: BookEntry,
) -> None:
    assert forget_told(book, now=now(), told_for=TOLD_FOR) == book


@pytest.mark.parametrize("answer", [OfferState.AVAILABLE, OfferState.INVITING, OfferState.HERE])
def test_a_row_takes_the_state_of_an_offer_that_lists_the_agent_calling_14(
    answer: OfferState,
) -> None:
    assert control_row(offer_with(answer), None) is ControlRowState(answer.value)


@pytest.mark.parametrize("answer", TOLD_AGAIN_ANSWERS)
def test_a_told_outcome_shows_the_row_ended_calling_14(answer: OfferState | InviteRefusal) -> None:
    assert control_row(offer_with(answer), ControlOutcome.BUSY) is ControlRowState.ENDED


@pytest.mark.parametrize("answer", [OfferState.INVITING, OfferState.HERE])
def test_a_told_outcome_yields_to_an_inviting_or_here_row_calling_14_16(
    answer: OfferState,
) -> None:
    assert control_row(offer_with(answer), ControlOutcome.BUSY) is ControlRowState(answer.value)


@pytest.mark.parametrize("refusal", ADMISSION_REFUSALS)
def test_an_agent_refused_for_the_admission_stays_listed_available_calling_55(
    refusal: InviteRefusal,
) -> None:
    assert control_row(offer_with(refusal), None) is ControlRowState.AVAILABLE


@pytest.mark.parametrize("told", [None, ControlOutcome.BUSY], ids=["nothing told", "told"])
@pytest.mark.parametrize("refusal", NOT_OFFERED_REFUSALS)
def test_a_refusal_that_is_no_offer_lists_no_row_calling_1_to_4_16(
    refusal: InviteRefusal, told: ControlOutcome | None
) -> None:
    assert control_row(offer_with(refusal), told) is None


@pytest.mark.parametrize(
    "refusal",
    [
        InviteRefusal.OWNER_ABSENT,
        InviteRefusal.OWNER_AWAY,
        InviteRefusal.OWNER_ELSEWHERE,
        InviteRefusal.NO_FREE_SEAT,
    ],
)
def test_a_refusal_of_the_owner_or_the_seat_lists_no_row_while_nothing_is_told_calling_2_4(
    refusal: InviteRefusal,
) -> None:
    assert control_row(offer_with(refusal), None) is None


def test_every_offer_answer_is_classified_by_the_row_tests_exactly_once_calling_24() -> None:
    classified = [
        *TOLD_AGAIN_ANSWERS,
        *NOT_OFFERED_REFUSALS,
        OfferState.INVITING,
        OfferState.HERE,
    ]

    assert Counter(classified) == Counter([*OfferState, *InviteRefusal])


def test_the_controls_row_states_have_the_names_of_the_kit_calling_24() -> None:
    assert {state.value for state in ControlRowState} == {"available", "inviting", "here", "ended"}
