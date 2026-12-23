"""The client-credentials grant against a realm's token endpoint on a loopback socket."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator, Callable
from http import HTTPStatus
from urllib.parse import parse_qs

import httpx2
import pytest
from pydantic import SecretStr

from agents.http_client import policy_client
from agents.mcp_client import GrantedToken, KeptToken, client_credentials_token
from agents.member_outcomes import CallFailure, TokenStatusFailure, Unreachable, UnusableAnswer
from tests.support.served_answer import ServedAnswer, serving_answer
from tests.support.waiting import until

pytestmark = [pytest.mark.anyio, pytest.mark.integration]

SECRET_MARKER = "marker-client-secret"
TOKEN_MARKER = "marker-access-token"
BODY_MARKER = "marker-realm-body"


def token_answer(*without: str, **changes: object) -> bytes:
    """The realm's answer to a grant: ``changes`` replace its keys and ``without`` drops them."""
    answer: dict[str, object] = {
        "access_token": TOKEN_MARKER,
        "token_type": "Bearer",
        "expires_in": 300,
        "error_description": BODY_MARKER,
    } | changes
    return json.dumps({key: value for key, value in answer.items() if key not in without}).encode()


@contextlib.asynccontextmanager
async def realm(body: bytes = b"", status: int = 200) -> AsyncIterator[ServedAnswer]:
    async with serving_answer("/token", body or token_answer(), status) as served:
        yield served


async def granted(
    client: httpx2.AsyncClient, served: ServedAnswer, secret: str = SECRET_MARKER
) -> GrantedToken:
    return await client_credentials_token(
        client,
        served.url,
        client_id="visitor",
        client_secret=SecretStr(secret),
        scope="app-scope",
    )


def a_client(*, read_seconds: float = 10.0) -> httpx2.AsyncClient:
    return policy_client(timeout=httpx2.Timeout(10.0, read=read_seconds))


@pytest.mark.parametrize(
    ("answer", "lifetime"),
    [
        pytest.param(token_answer(), 300.0, id="Bearer"),
        pytest.param(token_answer(token_type="bearer"), 300.0, id="bearer"),
        pytest.param(token_answer(token_type="BEARER"), 300.0, id="BEARER"),
        pytest.param(token_answer(expires_in=0.5), 0.5, id="a fraction of a second"),
        pytest.param(
            token_answer(scope="app-scope", refresh_expires_in=0, session_state=None),
            300.0,
            id="unknown keys beside the three",
        ),
    ],
)
async def test_a_grant_answers_the_token_and_its_lifetime(answer: bytes, lifetime: float) -> None:
    async with realm(answer) as served, a_client() as client:
        token = await granted(client, served)

    assert token == GrantedToken(SecretStr(TOKEN_MARKER), lifetime)


async def test_a_grant_sends_one_form_post_that_carries_everything_in_its_body() -> None:
    secret = "se cret&=+%"

    async with realm() as served, a_client() as client:
        await granted(client, served, secret)

    (request,) = served.received
    assert (request.method, request.target) == ("POST", "/token")
    assert request.headers["content-type"] == "application/x-www-form-urlencoded"
    assert parse_qs(request.body.decode(), strict_parsing=True) == {
        "grant_type": ["client_credentials"],
        "client_id": ["visitor"],
        "client_secret": [secret],
        "scope": ["app-scope"],
    }


@pytest.mark.parametrize("status", [201, 400, 401, 403, 500])
async def test_a_status_other_than_200_is_a_token_status_failure_of_that_status(
    status: int,
) -> None:
    async with realm(status=status) as served, a_client() as client:
        with pytest.raises(TokenStatusFailure) as caught:
            await granted(client, served)

    assert caught.value.status == status
    assert str(caught.value) == f"HTTP status {status}"


async def test_a_redirect_is_not_followed_even_by_a_client_that_follows_them() -> None:
    async with (
        realm() as target,
        realm(status=HTTPStatus.TEMPORARY_REDIRECT) as served,
        httpx2.AsyncClient(follow_redirects=True, trust_env=False) as client,
    ):
        served.location = target.url
        with pytest.raises(TokenStatusFailure) as caught:
            await granted(client, served)

    assert caught.value.status == HTTPStatus.TEMPORARY_REDIRECT
    assert served.requests == 1
    assert not target.received


def a_raw_lifetime(written: str) -> bytes:
    return token_answer(expires_in=0).replace(
        b'"expires_in": 0', f'"expires_in": {written}'.encode()
    )


UNUSABLE_ANSWERS = [
    pytest.param(f"<html>{BODY_MARKER}</html>".encode(), id="no JSON"),
    pytest.param(json.dumps([TOKEN_MARKER]).encode(), id="no object"),
    pytest.param(token_answer("access_token"), id="no token"),
    pytest.param(token_answer(access_token=17), id="a token that is no text"),
    pytest.param(token_answer(access_token=""), id="an empty token"),
    pytest.param(token_answer("token_type"), id="no token type"),
    pytest.param(token_answer(token_type="DPoP"), id="another token type"),
    pytest.param(token_answer(token_type="bearer "), id="a token type with a space"),
    pytest.param(token_answer("expires_in"), id="no lifetime"),
    pytest.param(token_answer(expires_in=0), id="a lifetime of zero"),
    pytest.param(token_answer(expires_in=-1), id="a negative lifetime"),
    pytest.param(token_answer(expires_in=True), id="a boolean lifetime"),
    pytest.param(token_answer(expires_in="300"), id="a lifetime in text"),
    pytest.param(a_raw_lifetime("NaN"), id="a lifetime of NaN"),
    pytest.param(a_raw_lifetime("Infinity"), id="an infinite lifetime"),
    pytest.param(a_raw_lifetime("1" + "0" * 400), id="a whole number beyond a float"),
    pytest.param(b"[" * 100_000, id="nesting beyond the parser's limit"),
]


@pytest.mark.parametrize(
    "answer",
    [
        *UNUSABLE_ANSWERS,
        pytest.param(token_answer(access_token="two words"), id="a token with a space"),
        pytest.param(token_answer(access_token="a\r\nb"), id="a token with a CR LF"),
        pytest.param(token_answer(access_token="a\x07b"), id="a token with a control character"),
    ],
)
async def test_an_answer_that_grants_no_bearer_token_is_unusable(answer: bytes) -> None:
    async with realm(answer) as served, a_client() as client:
        with pytest.raises(UnusableAnswer) as caught:
            await granted(client, served)

    assert caught.value.code == "invalid_answer"


type Arrangement = Callable[
    [], contextlib.AbstractAsyncContextManager[tuple[ServedAnswer, httpx2.AsyncClient]]
]


@contextlib.asynccontextmanager
async def a_refused_connection() -> AsyncIterator[tuple[ServedAnswer, httpx2.AsyncClient]]:
    async with realm() as served, a_client() as client:
        served.stop()
        yield served, client


@contextlib.asynccontextmanager
async def a_silent_realm() -> AsyncIterator[tuple[ServedAnswer, httpx2.AsyncClient]]:
    async with realm() as served, a_client(read_seconds=0.2) as client:
        served.release = asyncio.Event()
        yield served, client


@contextlib.asynccontextmanager
async def a_connection_broken_off() -> AsyncIterator[tuple[ServedAnswer, httpx2.AsyncClient]]:
    async with realm() as served, a_client() as client:
        served.release = asyncio.Event()

        async def break_off() -> None:
            await until(lambda: served.requests == 1)
            served.stop()

        breaking = asyncio.create_task(break_off())
        yield served, client
        await breaking


def answered(body: bytes = b"", status: int = 200) -> Arrangement:
    @contextlib.asynccontextmanager
    async def arranged() -> AsyncIterator[tuple[ServedAnswer, httpx2.AsyncClient]]:
        async with realm(body, status) as served, a_client() as client:
            yield served, client

    return arranged


@pytest.mark.parametrize(
    "arrange",
    [
        pytest.param(a_refused_connection, id="a refused connection"),
        pytest.param(a_silent_realm, id="no answer within the client's timeout"),
        pytest.param(a_connection_broken_off, id="a connection broken off"),
    ],
)
async def test_a_request_the_realm_does_not_answer_is_unreachable(arrange: Arrangement) -> None:
    async with arrange() as (served, client):
        with pytest.raises(Unreachable):
            await granted(client, served)


@pytest.mark.parametrize(
    ("arrange", "failure"),
    [
        pytest.param(answered(status=401), TokenStatusFailure, id="a refusal"),
        pytest.param(answered(status=500), TokenStatusFailure, id="a server error"),
        pytest.param(answered(status=307), TokenStatusFailure, id="a redirect"),
        *(
            pytest.param(answered(*case.values), UnusableAnswer, id=case.id)
            for case in UNUSABLE_ANSWERS
        ),
        pytest.param(
            answered(token_answer(access_token=f"{TOKEN_MARKER} two")),
            UnusableAnswer,
            id="a token that is no header value",
        ),
        pytest.param(a_refused_connection, Unreachable, id="a refused connection"),
        pytest.param(a_silent_realm, Unreachable, id="a silent realm"),
        pytest.param(a_connection_broken_off, Unreachable, id="a connection broken off"),
    ],
)
async def test_a_failure_carries_no_chain_and_nothing_of_the_secret_token_or_answer(
    arrange: Arrangement, failure: type[CallFailure], caplog: pytest.LogCaptureFixture
) -> None:
    capture_every_logger(caplog)

    async with arrange() as (served, client):
        try:
            raise KeyError("the caller's own error")
        except KeyError:
            with pytest.raises(failure) as caught:
                await granted(client, served)

    error = caught.value
    shown = "\n".join(
        [str(error), repr(error), repr(error.args), *map(caplog.handler.format, caplog.records)]
    )
    assert (error.__cause__, error.__context__) == (None, None)
    for marker in (SECRET_MARKER, TOKEN_MARKER, BODY_MARKER):
        assert marker not in shown


async def test_a_secret_that_is_no_text_is_refused_before_any_request_and_named_nowhere() -> None:
    async with realm() as served, a_client() as client:
        with pytest.raises(ValueError, match="encodable") as caught:
            await granted(client, served, f"{SECRET_MARKER}\udcff")

    error = caught.value
    assert not served.received
    assert (error.__cause__, error.__context__) == (None, None)
    assert SECRET_MARKER not in str(error) + repr(error) + repr(error.args)


def capture_every_logger(caplog: pytest.LogCaptureFixture) -> None:
    """Captures at DEBUG, also where a configured process capped the HTTP library's loggers."""
    for logger in (None, "agents", "httpx2", "httpcore2"):
        caplog.set_level(logging.DEBUG, logger=logger)


async def test_a_grant_and_a_renewal_write_no_line_of_the_library_and_name_no_secret_or_token(
    caplog: pytest.LogCaptureFixture,
) -> None:
    capture_every_logger(caplog)

    async with realm() as served, a_client() as client:
        await granted(client, served)
        kept = KeptToken(lambda: granted(client, served), clock=lambda: 0.0)
        await kept.renewed()

    assert kept.bearer().get_secret_value() == TOKEN_MARKER
    records = caplog.records
    shown = "\n".join(map(caplog.handler.format, records))
    assert any(record.name.startswith("httpcore2") for record in records)
    assert not [record for record in records if record.name.split(".")[0] == "agents"]
    assert SECRET_MARKER not in shown
    assert TOKEN_MARKER not in shown


async def test_a_cancellation_while_the_realm_holds_its_answer_leaves_the_grant() -> None:
    async with realm() as served, a_client() as client:
        served.release = asyncio.Event()
        asking = asyncio.create_task(granted(client, served))
        await until(lambda: served.requests == 1)
        asking.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asking
