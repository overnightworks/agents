"""The client-credentials grant at a realm's token endpoint."""

from __future__ import annotations

from http import HTTPStatus

import httpx2
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator

from agents.errors import raise_without_chain
from agents.http_client import is_bearer_value
from agents.mcp_client.kept_token import GrantedToken
from agents.member_outcomes import (
    INVALID_ANSWER_CODE,
    TokenStatusFailure,
    Unreachable,
    UnusableAnswer,
)


class _Grant(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)

    access_token: str
    token_type: str = Field(pattern=r"(?i)^bearer$")
    expires_in: float = Field(gt=0, allow_inf_nan=False)

    @field_validator("access_token")
    @classmethod
    def _is_a_header_value(cls, token: str) -> str:
        if not is_bearer_value(token):
            raise ValueError("is no bearer value")
        return token


async def client_credentials_token(
    client: httpx2.AsyncClient,
    endpoint: str,
    *,
    client_id: str,
    client_secret: SecretStr,
    scope: str,
) -> GrantedToken:
    """Asks the realm at ``endpoint`` for a token of ``scope`` by the client-credentials grant.

    ``client`` is the host's, built with ``agents.http_client.policy_client`` under its own timeouts
    and trust; those timeouts are the only time bound, and there is no retry. The request follows no
    redirect, whatever the client's own setting, so the secret goes to ``endpoint`` alone.

    Raises ``TokenStatusFailure`` for a status other than 200, ``UnusableAnswer`` for a 200 that
    grants no bearer token, ``Unreachable`` when the request does not end in an answer and
    ``ValueError``, before any request, for a form value that is no encodable text, each without
    cause or context and naming no value.
    """
    form = {
        "grant_type": "client_credentials",
        "client_id": client_id,
        "client_secret": client_secret.get_secret_value(),
        "scope": scope,
    }
    try:
        response = await client.post(endpoint, data=form, follow_redirects=False)
    except httpx2.HTTPError:
        raise_without_chain(Unreachable("the token endpoint did not answer"))
    except UnicodeError:
        # The encoder's error carries the whole value it failed on, which may be the secret.
        raise_without_chain(ValueError("the grant's form is not encodable"))
    if response.status_code != HTTPStatus.OK:
        raise_without_chain(TokenStatusFailure(response.status_code))
    return _granted(response.content)


def _granted(body: bytes) -> GrantedToken:
    try:
        grant = _Grant.model_validate_json(body)
    except ValidationError:
        raise_without_chain(UnusableAnswer(INVALID_ANSWER_CODE))
    return GrantedToken(SecretStr(grant.access_token), grant.expires_in)
