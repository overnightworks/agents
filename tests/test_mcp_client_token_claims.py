"""What an agent account reads of itself in the payload of its own token."""

from __future__ import annotations

import base64
import json

import pytest
from pydantic import SecretStr

from agents.mcp_client.token_claims import TokenClaims, claims_of
from agents.member_outcomes import UnusableAnswer
from agents.turn import Principal

MARKER = "marker-claim"


def segment(content: bytes) -> str:
    return base64.urlsafe_b64encode(content).rstrip(b"=").decode()


def a_token(payload: bytes, signature: str = "signature") -> SecretStr:
    return SecretStr(f"{segment(b'{}')}.{segment(payload)}.{signature}")


def a_payload(*without: str, **changes: object) -> bytes:
    """An agent account's claims: ``changes`` replace them and ``without`` drops them."""
    claims: dict[str, object] = {
        "iss": "https://id.test",
        "sub": "agent-subject",
        "agent_name": "visitor",
        "agent_owner": "owner-subject",
        "groups": ["agents", "readers"],
        "email": MARKER,
    } | changes
    return json.dumps(
        {name: value for name, value in claims.items() if name not in without}
    ).encode()


@pytest.mark.parametrize("signature", ["signature", "another-signature"])
def test_the_claims_are_read_from_the_payload_and_the_signature_is_never_read(
    signature: str,
) -> None:
    claims = claims_of(a_token(a_payload(), signature))

    assert claims == TokenClaims(
        principal=Principal(iss="https://id.test", sub="agent-subject"),
        name="visitor",
        owner="owner-subject",
        groups=frozenset({"agents", "readers"}),
    )


@pytest.mark.parametrize(
    ("payload", "owner", "groups"),
    [
        pytest.param(a_payload("groups"), "owner-subject", set(), id="no groups"),
        pytest.param(a_payload("agent_owner"), None, {"agents", "readers"}, id="no owner"),
        pytest.param(a_payload(agent_owner=""), None, {"agents", "readers"}, id="an empty owner"),
        pytest.param(
            a_payload(agent_owner=None), None, {"agents", "readers"}, id="an owner of null"
        ),
        pytest.param(
            a_payload(agent_owner=["owner-subject"]),
            None,
            {"agents", "readers"},
            id="an owner that is no text",
        ),
    ],
)
def test_an_absent_claim_reads_as_no_groups_and_an_unusable_owner_as_none(
    payload: bytes, owner: str | None, groups: set[str]
) -> None:
    claims = claims_of(a_token(payload))

    assert (claims.owner, claims.groups) == (owner, frozenset(groups))


HEADER = segment(b"{}")
PAYLOAD = segment(a_payload())


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(SecretStr(f"{HEADER}.{PAYLOAD}"), id="two segments"),
        pytest.param(SecretStr(f"{HEADER}.{PAYLOAD}.signature.more"), id="four segments"),
        pytest.param(
            SecretStr(f"{HEADER}.!!!!{PAYLOAD}.signature"), id="a payload that is no base64"
        ),
        pytest.param(a_token(b"\xff\xfe" + a_payload()), id="a payload that is no UTF-8"),
        pytest.param(a_token(MARKER.encode()), id="a payload that is no JSON"),
        pytest.param(a_token(json.dumps([MARKER]).encode()), id="a payload that is no object"),
        pytest.param(a_token(a_payload(iss="")), id="an empty issuer"),
        pytest.param(a_token(a_payload(sub=7)), id="a subject that is no text"),
        pytest.param(a_token(a_payload(agent_name=None)), id="a name of null"),
        pytest.param(a_token(a_payload("agent_name")), id="no name"),
        pytest.param(a_token(a_payload(groups=MARKER)), id="groups that are no list"),
        pytest.param(a_token(a_payload(groups=[MARKER, 7])), id="a number among the groups"),
    ],
)
def test_a_token_that_carries_no_such_claims_is_unusable_and_names_none_of_them(
    token: SecretStr,
) -> None:
    try:
        raise KeyError("the caller's own error")
    except KeyError:
        with pytest.raises(UnusableAnswer) as caught:
            claims_of(token)

    error = caught.value
    shown = str(error) + repr(error) + repr(error.args)
    assert error.code == "invalid_answer"
    assert (error.__cause__, error.__context__) == (None, None)
    assert not [
        claim
        for claim in (MARKER, "agent-subject", "visitor", token.get_secret_value())
        if claim in shown
    ]
