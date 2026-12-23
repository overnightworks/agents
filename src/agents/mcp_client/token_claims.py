"""What an agent account reads of itself in the payload of its own token."""

from __future__ import annotations

import base64
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, JsonValue, SecretStr

from agents.errors import raise_without_chain
from agents.member_outcomes import INVALID_ANSWER_CODE, UnusableAnswer
from agents.turn import NonEmptyUnicodeText, Principal, UnicodeText


@dataclass(frozen=True)
class TokenClaims:
    """Who an account's own token says it is. Nothing here is verified, so it grants nothing.

    ``owner`` is ``None`` for a token that names no owner and for one whose ``agent_owner`` is no
    non-empty text, so a caller that needs an owner fails on ``None`` and never reads it as "has no
    owner".
    """

    principal: Principal
    name: str
    owner: str | None
    groups: frozenset[str]


class _Payload(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)

    iss: NonEmptyUnicodeText
    sub: NonEmptyUnicodeText
    agent_name: NonEmptyUnicodeText
    agent_owner: JsonValue = None
    groups: list[UnicodeText] = []


def claims_of(token: SecretStr) -> TokenClaims:
    """The claims in the payload of a granted token.

    The signature is never read: the app verifies the token, and these claims only tell the account
    who it is. Raises ``UnusableAnswer`` for a token that carries no such claims.
    """
    try:
        _, payload, _ = token.get_secret_value().split(".")
        padded = payload + "=" * (-len(payload) % 4)
        claims = _Payload.model_validate_json(
            base64.b64decode(padded, altchars=b"-_", validate=True)
        )
    except ValueError:
        raise_without_chain(UnusableAnswer(INVALID_ANSWER_CODE))
    owner = claims.agent_owner
    return TokenClaims(
        principal=Principal(iss=claims.iss, sub=claims.sub),
        name=claims.agent_name,
        owner=owner if isinstance(owner, str) and owner else None,
        groups=frozenset(claims.groups),
    )
