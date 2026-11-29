"""Who said, received and witnessed a line of a place: the parties of the member records.

A ``Party`` is a ``Principal`` and whether it acts as a person or as an agent, so a person and her
own agent are two parties with one principal. The records carry parties as optional fields
(``PARTY_FIELDS``); an app serves them only to a caller that is an agent account of the realm, and
``without_parties`` is the one projection that takes them out. This module is base: a runner reads
the records without the ``mcp-server`` extra.
"""

from __future__ import annotations

from enum import StrEnum
from itertools import pairwise
from typing import Annotated, Final, cast

from pydantic import BaseModel, Field

from agents.turn import Principal, StrictModel


class PartyKind(StrEnum):
    """Whether a party acts as a ``person`` or as an ``agent``."""

    PERSON = "person"
    AGENT = "agent"


class Party(StrictModel):
    """One party of a record, by the principal the app's gate verified."""

    principal: Principal
    kind: Annotated[PartyKind, Field(strict=False)]


type Parties = tuple[Party, ...]

PARTY_FIELDS: Final = frozenset({"by", "audience", "present", "origin"})
"""The name of every party field of a member record, at any depth, ``origin`` included."""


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
    for parties in (audience, present):
        if parties is not None and len(set(parties)) != len(parties):
            raise ValueError("no party appears twice")
    named = [
        *([by] if by else []),
        *(audience or ()),
        *(present or ()),
        *([origin] if origin else []),
    ]
    if len({party.principal.iss for party in named}) > 1:
        raise ValueError("every party of a record names one issuer")
    layers = [
        frozenset(layer) for layer in ([by] if by else None, audience, present) if layer is not None
    ]
    if any(not inner.issubset(outer) for inner, outer in pairwise(layers)):
        raise ValueError("by is within audience, and audience within present")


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
