"""What the calling standard decides, on facts an app supplies, written once.

An app calls an agent to a place and sends it away by the same rules as every other app
(``docs/calling.md``). This module holds those decisions and nothing else: it keeps no state,
reads no clock, store, token or realm, and performs no I/O. The app supplies the facts (who is
present, where the owner is, whether a seat is free), the time (``now``) and the invitation's id,
keeps each agent's row (``BookEntry``) in its own store and writes the entry a decision returns,
in the same step as its seats. A binding is an opaque, non-empty text the app chooses, compared by
equality only. An invitation is open while ``now < expires_at``.

The refusals and outcomes here are this module's own vocabulary; ``control_refusal`` and
``control_outcome`` map them onto the tokens the shared control declares. The module imports
pydantic, the standard library and agents' pure modules (``member``, ``sharing``, ``turn``) only,
so an app's core may import it.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final, Literal

from pydantic import AwareDatetime, Field, model_validator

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
from agents.sharing import Admission
from agents.turn import NonEmptyUnicodeText, StrictModel

__all__ = [
    "NO_BOOK_ENTRY",
    "AcceptFacts",
    "AcceptRefused",
    "Accepted",
    "Admission",
    "BookEntry",
    "CallFacts",
    "CallOutcome",
    "ControlOutcome",
    "ControlRefusal",
    "ControlRowState",
    "ControlView",
    "Ended",
    "EndedCall",
    "InviteRefusal",
    "Invited",
    "Offer",
    "OfferState",
    "OpenInvitation",
    "OwnerAt",
    "SeatedFacts",
    "after_send_away",
    "callers_group",
    "calls_again",
    "check_accept",
    "check_decline",
    "control_outcome",
    "control_refusal",
    "control_row",
    "control_view",
    "expired",
    "forget_told",
    "holds_a_callers_group",
    "invite",
    "may_call_and_send_away",
    "offer",
    "owner_left",
    "row_key",
    "send_away_allowed",
    "standing",
    "told_outcome",
]


class OpenInvitation(StrictModel):
    """An invitation as an app stores it: ``owner`` is the owner's account subject, ``bound_to``
    where the app judges the owner's presence and ``inviter`` who called, the only one told the
    outcome."""

    id: NonEmptyUnicodeText
    expires_at: AwareDatetime
    owner: NonEmptyUnicodeText
    bound_to: NonEmptyUnicodeText
    inviter: NonEmptyUnicodeText


class CallOutcome(StrEnum):
    """How a call ended without a seat."""

    NO_ANSWER = "no_answer"
    BUSY = "busy"
    OWNER_AWAY = "owner_away"
    NOT_EVERYONE_AGREED = "not_everyone_agreed"


class EndedCall(StrictModel):
    """A call that ended without a seat, as the entry keeps it: ``inviter`` is the one told
    ``outcome``, ``at`` is when the call ended. An app stores it in its own nullable columns; the
    field of ``BookEntry`` is optional, so a stored entry without one stays valid."""

    inviter: NonEmptyUnicodeText
    outcome: CallOutcome
    at: AwareDatetime


class BookEntry(StrictModel):
    """One agent's row at one place, which the app keys and stores. ``epoch`` is the place's
    removal epoch for that agent; a missing row counts as ``NO_BOOK_ENTRY``.
    ``ended_call`` is the call that last ended without a seat, kept until the app forgets it
    (``forget_told``) or a new call replaces it;
    an entry holds an invitation or an ended call, never both."""

    epoch: int = Field(ge=0)
    invitation: OpenInvitation | None = None
    ended_call: EndedCall | None = None

    @model_validator(mode="after")
    def _hold_an_invitation_or_an_ended_call(self) -> BookEntry:
        if self.invitation is not None and self.ended_call is not None:
            raise ValueError("an entry holds an invitation or an ended call, never both")
        return self


NO_BOOK_ENTRY: Final = BookEntry(epoch=0)


class OwnerAt(StrEnum):
    """Where an owner is, as the app derives it from its presence rule: ``AT_BINDING`` present
    where the invitation is or will be bound, ``ABSENT`` not at the place, ``AWAY`` its seat lost
    its connection and waits to resume, ``ELSEWHERE`` present, but not on exactly that binding,
    such as on two seats."""

    AT_BINDING = "at_binding"
    ABSENT = "absent"
    AWAY = "away"
    ELSEWHERE = "elsewhere"


class CallFacts(StrictModel):
    """What an app reads when a person calls an agent: ``inviter`` is that person's account id,
    ``inviter_groups`` their realm group paths, read fresh at the call, ``owner`` the account id
    the agent's token names as ``agent_owner``, ``agent_listens`` whether the agent's runner
    listens for invitations and ``present_admission`` whether everyone present said yes to agents
    (``shares_with_agents``); ``None`` is an app that has not adopted the admission and keeps
    today's decisions. ``present_admission`` is the ``Admission`` (re-exported here) of everyone
    present."""

    inviter: NonEmptyUnicodeText
    inviter_present: bool
    inviter_groups: frozenset[str]
    agent_listens: bool
    agent_seated: bool
    owner: NonEmptyUnicodeText
    owner_at: OwnerAt
    bound_to: NonEmptyUnicodeText
    seat_free: bool
    present_admission: Admission | None = None


class AcceptFacts(StrictModel):
    """What an app reads when an agent accepts: ``lease_owner`` is the agent's owner as its lease
    now carries it, ``None`` when the agent holds no lease, and ``present_admission`` as
    ``CallFacts`` has it."""

    lease_owner: NonEmptyUnicodeText | None
    owner_at: OwnerAt
    agent_seated: bool
    seat_free: bool
    present_admission: Admission | None = None


class InviteRefusal(StrEnum):
    """Why a call is refused, one reason per fact; ``invite`` judges them in this order and the
    first that holds wins.

    ``NOT_PRESENT``, ``NOT_A_MEMBER``, then the admission (``NOT_EVERYONE_AGREED`` or
    ``NO_SHARING_LIST``, CALLING-60, CALLING-63), then ``ALREADY_THERE``, ``NOT_LISTENING`` and
    ``INVITED_BY_ANOTHER``. An open invitation by the same inviter is then returned unchanged;
    otherwise ``OWNER_ABSENT``, ``OWNER_AWAY``, ``OWNER_ELSEWHERE`` and ``NO_FREE_SEAT`` follow
    (CALLING-1 to 6). ``NOT_A_MEMBER`` says the person is neither the agent's owner nor in that
    owner's callers group (CALLING-19). This module's words only: an app maps them onto its own
    refusal tokens.
    """

    NOT_PRESENT = "not_present"
    NOT_A_MEMBER = "not_a_member"
    NOT_EVERYONE_AGREED = "not_everyone_agreed"
    NO_SHARING_LIST = "no_sharing_list"
    ALREADY_THERE = "already_there"
    NOT_LISTENING = "not_listening"
    INVITED_BY_ANOTHER = "invited_by_another"
    OWNER_ABSENT = "owner_absent"
    OWNER_AWAY = "owner_away"
    OWNER_ELSEWHERE = "owner_elsewhere"
    NO_FREE_SEAT = "no_free_seat"


class Invited(StrictModel):
    """A call that stands: ``entry`` is the row to store next."""

    entry: BookEntry
    invitation: Invitation


class Accepted(StrictModel):
    """An accept the app seats in the same write as it stores ``entry``."""

    entry: BookEntry


class Ended(StrictModel):
    """A call ended without a seat: ``entry`` is the row to store next, with its epoch, no
    invitation and the call as its ``ended_call`` (equal to ``inviter``, ``outcome`` and ``at``)."""

    entry: BookEntry
    inviter: NonEmptyUnicodeText
    outcome: CallOutcome
    at: AwareDatetime


class AcceptRefused(StrictModel):
    """An accept the app refuses with ``refusal``; ``ended`` is the call's end, ``None`` for an
    accept that changes nothing: a stale one, or one under no valid sharing list."""

    refusal: AcceptInvitationRefusal
    ended: Ended | None = None


class OfferState(StrEnum):
    """What an agent is to a person: ``AVAILABLE`` to call, ``INVITING`` for the person's own open
    call, ``HERE`` at a seat the person may send it away from (CALLING-14)."""

    AVAILABLE = "available"
    INVITING = "inviting"
    HERE = "here"


class Offer(StrictModel):
    """What a person's call to one agent comes to now: a state of the row, or the refusal a call
    would get. ``ends_at`` is when the open invitation of an ``INVITING`` answer ends."""

    answer: OfferState | InviteRefusal
    ends_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def _end_only_an_inviting_answer(self) -> Offer:
        if (self.answer is OfferState.INVITING) != (self.ends_at is not None):
            raise ValueError("an offer has an end exactly when its answer is inviting")
        return self


class SeatedFacts(StrictModel):
    """What an app reads about a person and an agent that holds a seat: ``viewer`` is that person's
    account id, ``viewer_groups`` the realm group paths the view holds, ``owner`` the agent's owner
    as ``CallFacts`` has it and ``place_right`` a right the place's own rules give."""

    viewer_present: bool
    viewer: NonEmptyUnicodeText
    viewer_groups: frozenset[str]
    owner: NonEmptyUnicodeText
    place_right: bool


class ControlView(StrictModel):
    """What the control shows a person: whether at all, and whether it says the place is full."""

    shown: bool
    full: bool


class ControlRefusal(StrEnum):
    """The reasons the shared control has a sentence for. ``TRY_AGAIN`` is also the app's own answer
    to a failed read or a reused command id; ``control_refusal`` maps both ``not_everyone_agreed``
    values onto ``NOT_EVERYONE_AGREED`` and both ``no_sharing_list`` values onto ``TRY_AGAIN``
    (CALLING-24)."""

    NOT_ALLOWED = "not-allowed"
    OWNER_ABSENT = "owner-absent"
    PLACE_FULL = "place-full"
    AGENT_UNAVAILABLE = "agent-unavailable"
    NOT_EVERYONE_AGREED = "not-everyone-agreed"
    TRY_AGAIN = "try-again"


class ControlOutcome(StrEnum):
    """The outcomes the shared control shows on an inviter's row."""

    NO_ANSWER = "no-answer"
    BUSY = "busy"
    OWNER_ABSENT = "owner-absent"
    NOT_EVERYONE_AGREED = "not-everyone-agreed"


class ControlRowState(StrEnum):
    """The states the shared control draws an agent's row in (CALLING-14): ``ENDED`` shows the
    outcome of the person's last call."""

    AVAILABLE = "available"
    INVITING = "inviting"
    HERE = "here"
    ENDED = "ended"


_OWNER_REFUSALS: Final = {
    OwnerAt.ABSENT: InviteRefusal.OWNER_ABSENT,
    OwnerAt.AWAY: InviteRefusal.OWNER_AWAY,
    OwnerAt.ELSEWHERE: InviteRefusal.OWNER_ELSEWHERE,
}

_ACCEPT_OWNER_REFUSALS: Final = {
    OwnerAt.ELSEWHERE: AcceptInvitationRefusal.TWO_SEATS,
    OwnerAt.ABSENT: AcceptInvitationRefusal.SPONSOR_AWAY,
    OwnerAt.AWAY: AcceptInvitationRefusal.SPONSOR_AWAY,
}

_ACCEPT_OUTCOMES: Final = {
    AcceptInvitationRefusal.TWO_SEATS: CallOutcome.OWNER_AWAY,
    AcceptInvitationRefusal.SPONSOR_AWAY: CallOutcome.OWNER_AWAY,
    AcceptInvitationRefusal.BUSY: CallOutcome.BUSY,
    AcceptInvitationRefusal.NOT_EVERYONE_AGREED: CallOutcome.NOT_EVERYONE_AGREED,
}

_ADMISSION_REFUSALS: Final = {
    Admission.NOT_KNOWN_YES: InviteRefusal.NOT_EVERYONE_AGREED,
    Admission.NO_LIST: InviteRefusal.NO_SHARING_LIST,
}

_ACCEPT_ADMISSION_REFUSALS: Final = {
    Admission.NOT_KNOWN_YES: AcceptInvitationRefusal.NOT_EVERYONE_AGREED,
    Admission.NO_LIST: AcceptInvitationRefusal.NO_SHARING_LIST,
}

_DECLINE_OUTCOMES: Final = {DeclineInvitationReason.BUSY: CallOutcome.BUSY}

_CONTROL_REFUSALS: Final[dict[InviteRefusal | AcceptInvitationRefusal, ControlRefusal]] = {
    InviteRefusal.NOT_PRESENT: ControlRefusal.NOT_ALLOWED,
    InviteRefusal.NOT_A_MEMBER: ControlRefusal.NOT_ALLOWED,
    InviteRefusal.OWNER_ABSENT: ControlRefusal.OWNER_ABSENT,
    InviteRefusal.OWNER_AWAY: ControlRefusal.OWNER_ABSENT,
    InviteRefusal.OWNER_ELSEWHERE: ControlRefusal.OWNER_ABSENT,
    AcceptInvitationRefusal.SPONSOR_AWAY: ControlRefusal.OWNER_ABSENT,
    AcceptInvitationRefusal.TWO_SEATS: ControlRefusal.OWNER_ABSENT,
    InviteRefusal.NO_FREE_SEAT: ControlRefusal.PLACE_FULL,
    AcceptInvitationRefusal.BUSY: ControlRefusal.PLACE_FULL,
    InviteRefusal.ALREADY_THERE: ControlRefusal.AGENT_UNAVAILABLE,
    InviteRefusal.NOT_LISTENING: ControlRefusal.AGENT_UNAVAILABLE,
    InviteRefusal.INVITED_BY_ANOTHER: ControlRefusal.AGENT_UNAVAILABLE,
    AcceptInvitationRefusal.STALE_INVITATION: ControlRefusal.AGENT_UNAVAILABLE,
    InviteRefusal.NOT_EVERYONE_AGREED: ControlRefusal.NOT_EVERYONE_AGREED,
    AcceptInvitationRefusal.NOT_EVERYONE_AGREED: ControlRefusal.NOT_EVERYONE_AGREED,
    InviteRefusal.NO_SHARING_LIST: ControlRefusal.TRY_AGAIN,
    AcceptInvitationRefusal.NO_SHARING_LIST: ControlRefusal.TRY_AGAIN,
}

_CONTROL_OUTCOMES: Final = {
    CallOutcome.NO_ANSWER: ControlOutcome.NO_ANSWER,
    CallOutcome.BUSY: ControlOutcome.BUSY,
    CallOutcome.OWNER_AWAY: ControlOutcome.OWNER_ABSENT,
    CallOutcome.NOT_EVERYONE_AGREED: ControlOutcome.NOT_EVERYONE_AGREED,
}

_OFFER_ROWS: Final[dict[OfferState | InviteRefusal, ControlRowState]] = {
    OfferState.AVAILABLE: ControlRowState.AVAILABLE,
    OfferState.INVITING: ControlRowState.INVITING,
    OfferState.HERE: ControlRowState.HERE,
    InviteRefusal.NOT_EVERYONE_AGREED: ControlRowState.AVAILABLE,
    InviteRefusal.NO_SHARING_LIST: ControlRowState.AVAILABLE,
}

_ANSWERS_THAT_SHOW_AN_ENDED_CALL: Final = frozenset(
    {
        OfferState.AVAILABLE,
        InviteRefusal.OWNER_ABSENT,
        InviteRefusal.OWNER_AWAY,
        InviteRefusal.OWNER_ELSEWHERE,
        InviteRefusal.NO_FREE_SEAT,
        InviteRefusal.NOT_EVERYONE_AGREED,
        InviteRefusal.NO_SHARING_LIST,
    }
)

_CALLERS_PARENT: Final = "/agent-callers"

_ROW_KEY_LABEL: Final = b"agents-agent-row-key\x00"
_ROW_KEY_BYTES: Final = 16


def _open_invitation(entry: BookEntry | None, now: datetime) -> OpenInvitation | None:
    if entry is None or entry.invitation is None or entry.invitation.expires_at <= now:
        return None
    return entry.invitation


def _epoch(entry: BookEntry | None) -> int:
    return 0 if entry is None else entry.epoch


def _invited(epoch: int, invitation: OpenInvitation) -> Invited:
    return Invited(
        entry=BookEntry(epoch=epoch, invitation=invitation),
        invitation=_invitation_view(epoch, invitation),
    )


def _invitation_view(epoch: int, invitation: OpenInvitation) -> Invitation:
    return Invitation(id=invitation.id, epoch=epoch, expires_at=invitation.expires_at)


def _for_admission[Refusal](
    refusals: Mapping[Admission, Refusal], admission: Admission | None
) -> Refusal | None:
    return None if admission is None else refusals.get(admission)


def callers_group(owner: str) -> str:
    """The realm group whose members may call and send away ``owner``'s agents (CALLING-19);
    ``owner`` is the account id the agent's token names as ``agent_owner``. An id that is empty
    or holds a ``/`` names no single group and raises ``ValueError``."""
    if not owner or "/" in owner:
        raise ValueError("an owner id is non-empty and holds no '/'")
    return f"{_CALLERS_PARENT}/{owner}"


def may_call_and_send_away(*, person: str, groups: frozenset[str], owner: str) -> bool:
    """Whether ``person`` may call and send away ``owner``'s agents (CALLING-19, CALLING-86): the
    owner, or a holder of exactly ``callers_group(owner)`` among their ``groups``, the full group
    paths the realm names them in. Neither a subgroup, the parent nor another owner's group counts.
    An ``owner`` that ``callers_group`` refuses raises, for the owner too."""
    group = callers_group(owner)
    return person == owner or group in groups


def holds_a_callers_group(groups: frozenset[str]) -> bool:
    """Whether ``groups`` hold the group of any owner, for the display alone (CALLING-17): it
    grants no right over an agent."""
    return any(
        parent == _CALLERS_PARENT and owner != ""
        for parent, _, owner in (group.rpartition("/") for group in groups)
    )


def _call_refusal(
    facts: CallFacts, standing_invitation: OpenInvitation | None
) -> InviteRefusal | None:
    if not facts.inviter_present:
        return InviteRefusal.NOT_PRESENT
    if not may_call_and_send_away(
        person=facts.inviter, groups=facts.inviter_groups, owner=facts.owner
    ):
        return InviteRefusal.NOT_A_MEMBER
    admission_refusal = _for_admission(_ADMISSION_REFUSALS, facts.present_admission)
    if admission_refusal is not None:
        return admission_refusal
    if facts.agent_seated:
        return InviteRefusal.ALREADY_THERE
    if not facts.agent_listens:
        return InviteRefusal.NOT_LISTENING
    if standing_invitation is not None and standing_invitation.inviter != facts.inviter:
        return InviteRefusal.INVITED_BY_ANOTHER
    return None


def _refusal(facts: CallFacts, standing_invitation: OpenInvitation | None) -> InviteRefusal | None:
    refusal = _call_refusal(facts, standing_invitation)
    if refusal is not None or standing_invitation is not None:
        return refusal
    owner_refusal = _OWNER_REFUSALS.get(facts.owner_at)
    if owner_refusal is not None:
        return owner_refusal
    return None if facts.seat_free else InviteRefusal.NO_FREE_SEAT


def _offer_refusal(
    facts: CallFacts, standing_invitation: OpenInvitation | None
) -> InviteRefusal | None:
    refusal = _refusal(facts, standing_invitation)
    if refusal not in _ADMISSION_REFUSALS.values():
        return refusal
    without_admission = _refusal(
        facts.model_copy(update={"present_admission": None}), standing_invitation
    )
    if without_admission is not None or standing_invitation is not None:
        return without_admission
    return refusal


def invite(
    entry: BookEntry | None, facts: CallFacts, *, invitation_id: str, now: datetime
) -> Invited | InviteRefusal:
    """Decide a call (CALLING-1 to 6, 60, 63): the first refusal that holds wins, in the order of
    the ``InviteRefusal`` checks below; an open invitation by the same inviter is returned
    unchanged, otherwise the entry gets a new one that expires ``INVITATION_SECONDS`` after
    ``now``."""
    standing_invitation = _open_invitation(entry, now)
    refusal = _refusal(facts, standing_invitation)
    if refusal is not None:
        return refusal
    if standing_invitation is not None:
        return _invited(_epoch(entry), standing_invitation)
    opened = OpenInvitation(
        id=invitation_id,
        expires_at=now + timedelta(seconds=INVITATION_SECONDS),
        owner=facts.owner,
        bound_to=facts.bound_to,
        inviter=facts.inviter,
    )
    return _invited(_epoch(entry), opened)


def offer(entry: BookEntry | None, facts: CallFacts | SeatedFacts, *, now: datetime) -> Offer:
    """What a person's call to one agent comes to now (CALLING-1 to 5, 14, 16). For an agent that
    holds a seat: ``HERE`` exactly when the person may send it away (CALLING-16), otherwise
    ``NOT_A_MEMBER`` for a present person and ``NOT_PRESENT`` for an absent one. For any other
    agent: the refusals of CALLING-1 to 5 first, in ``invite``'s order but with the admission taken
    as no refusal, so an agent a call would not offer anyway is refused for that; with none,
    ``INVITING`` with the end of the person's own open invitation, otherwise the admission refusal
    (``not_everyone_agreed``, ``no_sharing_list``) that keeps the agent offered (CALLING-55), and
    ``AVAILABLE`` when nothing refuses. A call keeps CALLING-60's order, the admission before the
    seat. It needs no invitation id and changes nothing."""
    if isinstance(facts, SeatedFacts):
        may_send_away = send_away_allowed(
            sender_present=facts.viewer_present,
            sender=facts.viewer,
            sender_groups=facts.viewer_groups,
            owner=facts.owner,
            place_right=facts.place_right,
        )
        if may_send_away:
            return Offer(answer=OfferState.HERE)
        return Offer(
            answer=InviteRefusal.NOT_A_MEMBER if facts.viewer_present else InviteRefusal.NOT_PRESENT
        )
    standing_invitation = _open_invitation(entry, now)
    refusal = _offer_refusal(facts, standing_invitation)
    if refusal is not None:
        return Offer(answer=refusal)
    if standing_invitation is None:
        return Offer(answer=OfferState.AVAILABLE)
    return Offer(answer=OfferState.INVITING, ends_at=standing_invitation.expires_at)


def control_view(
    rows: Iterable[ControlRowState | None],
    *,
    viewer_present: bool,
    viewer_groups: frozenset[str],
    place_right: bool,
    seat_free: bool,
) -> ControlView:
    """What the control shows a person (CALLING-17, CALLING-83): ``rows`` is what ``control_row``
    gives for each agent's offer and the person's ``told_outcome``, the rows the control draws.
    ``shown`` when any of them lists an agent, an ended call's row included, or the person is
    present and in any owner's group among ``viewer_groups`` or holds the place's right; ``full``
    when the place has no free seat, whether or not an agent is offered."""
    lists_an_agent = any(row is not None for row in rows)
    shown_with_no_agent = viewer_present and (holds_a_callers_group(viewer_groups) or place_right)
    return ControlView(shown=lists_an_agent or shown_with_no_agent, full=not seat_free)


def control_row(offer: Offer, told: ControlOutcome | None) -> ControlRowState | None:
    """The state an agent's row is drawn in for a person, or ``None`` when the agent is not listed
    (CALLING-1 to 4, 14, 16, 55). ``told`` is what ``told_outcome`` tells the person. A told outcome
    shows the row ``ENDED`` where the agent would be called again, or is refused for the owner, the
    seat or the admission, and yields to ``INVITING`` and ``HERE``. An agent refused for the
    admission stays listed ``AVAILABLE``, and a press shows the refusal's token; every other refusal
    lists no row."""
    if told is not None and offer.answer in _ANSWERS_THAT_SHOW_AN_ENDED_CALL:
        return ControlRowState.ENDED
    return _OFFER_ROWS.get(offer.answer)


def calls_again(offer: Offer) -> bool:
    """Whether a press on an ended call's row calls the agent again (CALLING-14, CALLING-55): the
    value of the shared kit's ``callsAgain`` on an ended row. It holds for an available offer and
    for the refusals of the admission, ``not_everyone_agreed`` and ``no_sharing_list``, and for
    no other answer."""
    return control_row(offer, None) is ControlRowState.AVAILABLE


def control_refusal(refusal: InviteRefusal | AcceptInvitationRefusal) -> ControlRefusal:
    """The control's reason for a refusal of a call or an accept, many to one (CALLING-24)."""
    return _CONTROL_REFUSALS[refusal]


def control_outcome(outcome: CallOutcome) -> ControlOutcome:
    """The control's outcome for a call that ended without a seat (CALLING-24)."""
    return _CONTROL_OUTCOMES[outcome]


def row_key(secret: bytes, principal: str) -> str:
    """An agent's row key (CALLING-22): opaque, stable, and the same on every pod that holds
    ``secret``. It names the row and grants no right: every act checks the person. An empty
    ``secret`` is refused because every key would be computable by anyone, an empty
    ``principal`` because it names no one."""
    if not secret or not principal:
        raise ValueError("a row key needs a non-empty secret and principal")
    digest = hmac.digest(secret, _ROW_KEY_LABEL + principal.encode(), hashlib.sha256)
    return base64.urlsafe_b64encode(digest[:_ROW_KEY_BYTES]).rstrip(b"=").decode()


def _ended(epoch: int, invitation: OpenInvitation, outcome: CallOutcome, at: datetime) -> Ended:
    ended_call = EndedCall(inviter=invitation.inviter, outcome=outcome, at=at)
    return Ended(
        entry=BookEntry(epoch=epoch, ended_call=ended_call),
        inviter=ended_call.inviter,
        outcome=ended_call.outcome,
        at=ended_call.at,
    )


def _accept_is_stale(
    epoch: int,
    invitation: OpenInvitation,
    acceptance: AcceptInvitationArguments,
    facts: AcceptFacts,
) -> bool:
    return (
        invitation.id != acceptance.invitation
        or epoch != acceptance.epoch
        or invitation.owner != facts.lease_owner
        or facts.agent_seated
    )


def check_accept(
    entry: BookEntry | None,
    acceptance: AcceptInvitationArguments,
    facts: AcceptFacts,
    *,
    now: datetime,
) -> Accepted | AcceptRefused:
    """Decide an agent's accept (CALLING-7, 61, 64). A stale one changes nothing, and neither does
    one under no valid sharing list. Otherwise the admission, the owner and the seat are judged in
    that order, and a refusal ends the call: not everyone agreed for ``not_everyone_agreed``, owner
    away for ``two_seats`` and ``sponsor_away``, busy for ``busy``. An accept clears the invitation
    and keeps the epoch; the app seats the agent in the same write."""
    epoch = _epoch(entry)
    invitation = _open_invitation(entry, now)
    if invitation is None or _accept_is_stale(epoch, invitation, acceptance, facts):
        return AcceptRefused(refusal=AcceptInvitationRefusal.STALE_INVITATION)
    refusal = _for_admission(_ACCEPT_ADMISSION_REFUSALS, facts.present_admission)
    if refusal is AcceptInvitationRefusal.NO_SHARING_LIST:
        return AcceptRefused(refusal=refusal)
    if refusal is None:
        refusal = _ACCEPT_OWNER_REFUSALS.get(facts.owner_at)
    if refusal is None and not facts.seat_free:
        refusal = AcceptInvitationRefusal.BUSY
    if refusal is None:
        return Accepted(entry=BookEntry(epoch=epoch))
    return AcceptRefused(
        refusal=refusal, ended=_ended(epoch, invitation, _ACCEPT_OUTCOMES[refusal], now)
    )


def check_decline(
    entry: BookEntry | None, decline: DeclineInvitationArguments, *, now: datetime
) -> Ended | DeclineInvitationRefusal:
    """Decide an agent's decline (CALLING-30, 31): a standing invitation ends the call at
    ``now`` with the outcome of the reason."""
    epoch = _epoch(entry)
    invitation = _open_invitation(entry, now)
    if invitation is None or invitation.id != decline.invitation or epoch != decline.epoch:
        return DeclineInvitationRefusal.STALE_INVITATION
    return _ended(epoch, invitation, _DECLINE_OUTCOMES[decline.reason], now)


def expired(entry: BookEntry | None, *, now: datetime) -> Ended | None:
    """End a lapsed invitation with no answer, at its ``expires_at`` (CALLING-8)."""
    if entry is None or entry.invitation is None or _open_invitation(entry, now) is not None:
        return None
    return _ended(entry.epoch, entry.invitation, CallOutcome.NO_ANSWER, entry.invitation.expires_at)


def owner_left(entry: BookEntry | None, *, now: datetime) -> Ended | None:
    """End an open invitation with owner away, at ``now``, when its owner leaves the place by the
    app's presence rule (CALLING-6)."""
    invitation = _open_invitation(entry, now)
    if invitation is None:
        return None
    return _ended(_epoch(entry), invitation, CallOutcome.OWNER_AWAY, now)


def _lapsed_or_ended(entry: BookEntry | None, now: datetime) -> EndedCall | None:
    if entry is not None and entry.ended_call is not None:
        return entry.ended_call
    lapsed = expired(entry, now=now)
    return None if lapsed is None else lapsed.entry.ended_call


def _require_positive(told_for: timedelta) -> None:
    if told_for <= timedelta(0):
        raise ValueError("told_for must be positive")


def _told_window_is_over(ended_call: EndedCall, now: datetime, told_for: timedelta) -> bool:
    return now >= ended_call.at + told_for


def told_outcome(
    entry: BookEntry | None, viewer: str, *, now: datetime, told_for: timedelta
) -> ControlOutcome | None:
    """The control's outcome of the entry's ended call (CALLING-14), or of an invitation that
    lapsed and was not yet written as ended (CALLING-8): exactly when ``viewer`` is its inviter and
    ``now`` is before ``told_for`` after its end; a clock behind the end tells it too. ``told_for``
    is how long the app keeps the call, and so the inviter's id, for its page; how long the row
    shows the outcome is the kit's (``outcomeMilliseconds``, ``onOutcomeEnd``), so the app keeps
    the ended call at least the kit's duration plus its read interval, or its row drops the outcome
    early. It takes no offer: ``control_row`` decides where the outcome
    shows. A ``told_for`` that is not positive raises ``ValueError``."""
    _require_positive(told_for)
    ended_call = _lapsed_or_ended(entry, now)
    if (
        ended_call is None
        or ended_call.inviter != viewer
        or _told_window_is_over(ended_call, now, told_for)
    ):
        return None
    return control_outcome(ended_call.outcome)


def forget_told(entry: BookEntry, *, now: datetime, told_for: timedelta) -> BookEntry:
    """The entry once its ended call, or its lapsed invitation, was kept ``told_for`` (CALLING-14):
    the epoch alone, so the inviter's id goes; otherwise the entry itself, so the app writes only
    what differs. A ``told_for`` that is not positive raises ``ValueError``."""
    _require_positive(told_for)
    ended_call = _lapsed_or_ended(entry, now)
    if ended_call is None or not _told_window_is_over(ended_call, now, told_for):
        return entry
    return BookEntry(epoch=entry.epoch)


def send_away_allowed(
    *,
    sender_present: bool,
    sender: str,
    sender_groups: frozenset[str],
    owner: str,
    place_right: bool,
) -> bool:
    """Whether a person may send an agent of ``owner`` away (CALLING-9): present at the place,
    and either allowed by ``may_call_and_send_away`` for their account id ``sender`` and
    ``sender_groups``, read fresh at the send-away, or holding a right the place's own rules
    give."""
    return sender_present and (
        may_call_and_send_away(person=sender, groups=sender_groups, owner=owner) or place_right
    )


def after_send_away(entry: BookEntry | None) -> BookEntry:
    """The row after a send-away (CALLING-10, 12): the epoch raised by one, no invitation and no
    ended call."""
    return BookEntry(epoch=_epoch(entry) + 1)


def standing(
    entry: BookEntry | None,
    place: PlaceRef,
    *,
    held: Literal[StandingState.ACTIVE, StandingState.PAUSED] | None,
    serves_view: bool,
    parent: ParentPlace | None,
    now: datetime,
) -> Standing | None:
    """The agent's standing at a place (CALLING-27): the state the place holds, ``ACTIVE`` or
    ``PAUSED``, with no invitation; otherwise ``INVITED`` while an invitation is open; otherwise
    none."""
    if held is not None:
        return Standing(place=place, state=held, serves_view=serves_view, parent=parent)
    invitation = _open_invitation(entry, now)
    if invitation is None:
        return None
    return Standing(
        place=place,
        state=StandingState.INVITED,
        invitation=_invitation_view(_epoch(entry), invitation),
        serves_view=serves_view,
        parent=parent,
    )
