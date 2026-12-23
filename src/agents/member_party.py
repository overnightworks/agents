"""Who said, received and witnessed a line of a place: the parties of the member records.

A ``Party`` is a ``Principal`` and whether it acts as a person or as an agent, so a person and her
own agent are two parties with one principal. The records carry parties as optional fields
(``PARTY_FIELDS``); an app serves them only to a caller that is an agent account of the realm, and
``without_parties`` is the one projection that takes them out. ``CallMeta`` is the other direction:
the people a runner says a relayed call concerns and its name for what the call's words were built
from, which the person front checks before the app's handler runs. ``AnswerParties`` is the way
back: who received an answer and who was present, which the app tells and the front returns on the
relayed call alone. This module is base: a runner reads the records without the ``mcp-server``
extra.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from enum import StrEnum
from itertools import pairwise
from typing import Annotated, Final, Self, cast

from pydantic import (
    BaseModel,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)

from agents.turn import Principal, StrictModel, is_none


class PartyKind(StrEnum):
    """Whether a party acts as a ``person`` or as an ``agent``."""

    PERSON = "person"
    AGENT = "agent"


class Party(StrictModel):
    """One party of a record, by the principal the app's gate verified."""

    principal: Principal
    kind: Annotated[PartyKind, Field(strict=False)]


type Parties = tuple[Party, ...]

type CallReference = Annotated[
    str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
]
"""A runner's opaque name for what the words of one of its relayed calls were built from."""

PARTY_FIELDS: Final = frozenset({"by", "audience", "present", "origin", "origin_reference"})
"""The name of every party field of a member record, at any depth, ``origin`` and its reference
included."""


def refuse_unsound_parties(
    *,
    by: Party | None = None,
    audience: Parties | None = None,
    present: Parties | None = None,
    origin: Party | None = None,
) -> None:
    """Raises ``ValueError`` unless the parties of one record keep the rules: ``by`` is within
    ``audience`` and ``audience`` within ``present`` (a field the record leaves out is skipped),
    no party appears twice in a list, and every party of the record names one issuer."""
    named = [
        *([by] if by else []),
        *(audience or ()),
        *(present or ()),
        *([origin] if origin else []),
    ]
    _refuse_repeats_and_mixed_issuers(
        [parties for parties in (audience, present) if parties is not None],
        [party.principal.iss for party in named],
        "party",
    )
    layers = [
        frozenset(layer) for layer in ([by] if by else None, audience, present) if layer is not None
    ]
    if any(not inner.issubset(outer) for inner, outer in pairwise(layers)):
        raise ValueError("by is within audience, and audience within present")


class RelayedCallRefusal(StrEnum):
    """Why the person front refuses a relayed call before the app's handler runs: ``people_missing``
    when a keeping call lacks its ``listeners`` or its ``concerned``; ``audience_changed`` when
    the place's window shows a party outside the call's ``told_present``; ``not_held`` when the
    caller's window read of the place is ``None``, as for ``SetTurnStateRefusal.NOT_HELD``;
    ``not_an_agent_account`` when a caller that is no agent account sent the meta;
    ``another_issuer`` when the meta names an issuer other than the caller's."""

    PEOPLE_MISSING = "people_missing"
    AUDIENCE_CHANGED = "audience_changed"
    NOT_HELD = "not_held"
    NOT_AN_AGENT_ACCOUNT = "not_an_agent_account"
    ANOTHER_ISSUER = "another_issuer"


class RelayedCallRefused(StrictModel):
    """What the person front answers on a refusal of a relayed call, as JSON in an ``is_error``
    result."""

    refused: Annotated[RelayedCallRefusal, Field(strict=False)]


class CallMeta(StrictModel):
    """What a runner says of one relayed call, in the call's ``_meta`` under ``CALL_META_KEY``.

    ``told_present`` is who the runner believed was at the place, the place's ``present`` at its
    latest read of the window: the app's window shows a party outside it when someone joined
    since. A runner fills ``listeners`` and ``concerned`` by their meaning: ``listeners`` are the
    people the turn's words reached and ``concerned`` every other person the model request that
    produced the call drew on, both by the stable person ids platform's people erasure names, so
    an agent working for its owner alone names its owner as listener. A keeping call carries
    both, and an empty set is a set, so only an absent one is missing. The sets are disjoint and
    hold no one twice, and every party and person of the meta names one issuer. The place comes
    from the call's arguments and the origin from the verified caller: the meta names neither.

    ``reference`` is the runner's own name for what the call's words were built from, no person,
    place or text; a reader resolves it only under the ``origin`` of the line that carries it. A
    runner gives two calls one reference only when both were built from the same people, and never
    gives a reference a second meaning under one account, in any store that speaks as it, while a
    line may still carry it. Neither the front nor an app checks this; a runner that cannot keep it
    sends none.
    """

    told_present: Parties
    listeners: tuple[Principal, ...] | None = Field(default=None, exclude_if=is_none)
    concerned: tuple[Principal, ...] | None = Field(default=None, exclude_if=is_none)
    reference: CallReference | None = Field(default=None, exclude_if=is_none)

    @property
    def issuer(self) -> str | None:
        """The one issuer every party and person of the meta names; ``None`` for a meta that names
        no one."""
        named = [party.principal for party in self.told_present]
        named += [*(self.listeners or ()), *(self.concerned or ())]
        return named[0].iss if named else None

    @field_validator("told_present")
    @classmethod
    def _told_present_keeps_the_party_rules(cls, told_present: Parties) -> Parties:
        refuse_unsound_parties(present=told_present)
        return told_present

    @field_validator("listeners")
    @classmethod
    def _listeners_keep_the_people_rules(
        cls, listeners: tuple[Principal, ...] | None, info: ValidationInfo
    ) -> tuple[Principal, ...] | None:
        told_present: Parties = info.data.get("told_present", ())
        _refuse_unsound_people(listeners or (), [party.principal for party in told_present])
        return listeners

    @field_validator("concerned")
    @classmethod
    def _concerned_keep_the_people_rules(
        cls, concerned: tuple[Principal, ...] | None, info: ValidationInfo
    ) -> tuple[Principal, ...] | None:
        told_present: Parties = info.data.get("told_present", ())
        listeners: tuple[Principal, ...] = info.data.get("listeners") or ()
        named = [party.principal for party in told_present] + list(listeners)
        _refuse_unsound_people(concerned or (), named)
        if set(concerned or ()) & set(listeners):
            raise ValueError("no one listens and is concerned")
        return concerned


class AnswerParties(StrictModel):
    """Who an app's answer to a relayed call shows it to, in the result's ``_meta`` under
    ``ANSWER_PARTIES_META_KEY``.

    ``audience`` is whom the app gave the answer to and ``present`` who was present with them: for
    an answer that shows a stored item its narrow and its wide set, for a place's state whom the app
    shows it to and the window's ``present``. ``audience`` lies within ``present``, no party
    appears twice and every party names one issuer. Empty sets are sets: an answer that shows no
    person tells them, and only an answer without the record is unknown to the runner. The listener
    view and the audience of an answer that shows a stored item read the narrow set alone; such an
    answer's ``present`` is the wide set.
    """

    audience: Parties
    present: Parties

    @model_validator(mode="after")
    def _keep_the_party_rules(self) -> Self:
        refuse_unsound_parties(audience=self.audience, present=self.present)
        return self


def _refuse_unsound_people(people: tuple[Principal, ...], others: list[Principal]) -> None:
    """Raises ``ValueError`` when a person appears twice or ``people`` and ``others`` name more than
    one issuer between them."""
    _refuse_repeats_and_mixed_issuers(
        [people], [person.iss for person in [*people, *others]], "person"
    )


def _refuse_repeats_and_mixed_issuers(
    lists: Sequence[Sequence[object]], issuers: Iterable[str], noun: str
) -> None:
    """Raises ``ValueError`` when an entry of a list appears twice or the entries of a record name
    more than one issuer."""
    if any(len(set(entries)) != len(entries) for entries in lists):
        raise ValueError(f"no {noun} appears twice")
    if len(set(issuers)) > 1:
        raise ValueError("a record names one issuer")


def without_parties[RecordT: BaseModel](record: RecordT) -> RecordT:
    """The record with every party field set to none at any depth, a record nested in a field or
    in a tuple included; the same record type. A field that holds a JSON document (a view's
    ``state``) is the app's own and stays untouched."""
    return record.model_copy(update=_party_free_fields(record))


def _party_free_fields(record: BaseModel) -> dict[str, object]:
    return {
        name: None if name in PARTY_FIELDS else _party_free(getattr(record, name))
        for name in type(record).model_fields
    }


def _party_free(value: object) -> object:
    if isinstance(value, BaseModel):
        return without_parties(value)
    if isinstance(value, tuple):
        return tuple(_party_free(item) for item in cast("tuple[object, ...]", value))
    return value
