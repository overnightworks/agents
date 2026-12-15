"""Who may share a place with a realm agent, and what may be public, on platform's served list."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from agents.sharing import (
    SHARING_LIST_MARGIN,
    Admission,
    SharingList,
    SharingListError,
    SharingListRefusal,
    is_public,
    shares_with_agents,
    sharing_list_from_json,
    valid_sharing_list,
)
from agents.turn import Principal
from tests.support.served_sharing_list import ISSUER, sharing_body


def now() -> datetime:
    return datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


def sharing_list(**changes: object) -> SharingList:
    fields: dict[str, object] = {
        "version": 1,
        "issuer": ISSUER,
        "valid_until": now() + timedelta(seconds=60),
        "agents": frozenset({"ada", "bob"}),
        "public": frozenset({"ada", "bob"}),
        "agent_accounts": frozenset({"agent-1", "agent-2"}),
    }
    return SharingList.model_validate(fields | changes)


def parsed(data: bytes, *, fetched_at: datetime | None = None) -> SharingList:
    return sharing_list_from_json(data, fetched_at=fetched_at or fetched())


def fetched() -> datetime:
    return datetime(2026, 11, 29, 12, 0, 30, tzinfo=UTC)


def refusal_of(data: bytes) -> SharingListRefusal:
    with pytest.raises(SharingListError) as refused:
        parsed(data)
    return refused.value.reason


def principal(sub: str, iss: str = ISSUER) -> Principal:
    return Principal(iss=iss, sub=sub)


@pytest.mark.parametrize(
    "subs",
    [
        pytest.param(["agent-1", "agent-2"], id="two realm agents do not refuse each other"),
        pytest.param(["agent-1", "ada"], id="a realm agent with a person who said yes"),
        pytest.param(["ada", "bob"], id="people who all said yes"),
        pytest.param(["ada", "ada"], id="a person's own assistant counts as its person"),
        pytest.param([], id="an empty set"),
    ],
)
def test_a_place_is_admitted_when_everyone_there_is_known_yes_calling_54(
    subs: list[str],
) -> None:
    admission = shares_with_agents(
        sharing_list(), [principal(sub) for sub in subs], now(), unidentified=0
    )

    assert admission is Admission.ADMITTED


@pytest.mark.parametrize(
    ("principals", "unidentified"),
    [
        pytest.param([principal("eve")], 0, id="a person who never chose"),
        pytest.param([principal("ada"), principal("eve")], 0, id="one unset person among yes"),
        pytest.param(
            [principal("agent-1"), principal("eve")], 0, id="an unset person beside an agent"
        ),
        pytest.param([principal("eve"), principal("eve")], 0, id="her own assistant is her no"),
        pytest.param([principal("ada", "https://elsewhere.test")], 0, id="a foreign issuer"),
        pytest.param(
            [principal("agent-1", "https://elsewhere.test")], 0, id="a foreign issuer's agent"
        ),
        pytest.param([principal("ada")], 1, id="one participant the app cannot name"),
        pytest.param([principal("ada")], 3, id="several participants the app cannot name"),
        pytest.param([], 1, id="an empty set with one participant the app cannot name"),
    ],
)
def test_a_place_is_not_known_yes_when_anyone_there_is_not_calling_54(
    principals: list[Principal], unidentified: int
) -> None:
    admission = shares_with_agents(sharing_list(), principals, now(), unidentified=unidentified)

    assert admission is Admission.NOT_KNOWN_YES


@pytest.mark.parametrize("unidentified", [0, 2], ids=["nobody unnamed", "an unnamed participant"])
@pytest.mark.parametrize(
    "list_in_hand",
    [
        pytest.param(None, id="no list"),
        pytest.param(sharing_list(valid_until=now() - timedelta(seconds=1)), id="an expired list"),
        pytest.param(sharing_list(valid_until=now()), id="a list valid until exactly now"),
    ],
)
def test_no_valid_list_is_unknown_whoever_is_there_calling_56(
    list_in_hand: SharingList | None, unidentified: int
) -> None:
    admission = shares_with_agents(
        list_in_hand, [principal("ada")], now(), unidentified=unidentified
    )

    assert admission is Admission.NO_LIST


def test_a_negative_count_of_unnamed_participants_is_refused() -> None:
    list_in_hand = sharing_list()
    moment = now()

    with pytest.raises(ValueError, match="unidentified"):
        shares_with_agents(list_in_hand, [], moment, unidentified=-1)


@pytest.mark.parametrize(
    ("people", "public"),
    [
        pytest.param([], True, id="an empty wide set"),
        pytest.param(["ada"], True, id="a person who said yes and public"),
        pytest.param(["ada", "bob"], True, id="every person said yes and public"),
        pytest.param(["ada", "eve"], False, id="one person never chose"),
        pytest.param(["dan"], False, id="a person public but not yes"),
        pytest.param(["cat"], False, id="a person yes but not public"),
        pytest.param(["agent-1"], False, id="an agent account public but not yes"),
    ],
)
def test_an_item_is_public_only_when_every_person_is_yes_and_public_calling_59(
    people: list[str], public: bool
) -> None:
    listed = sharing_list(
        agents=frozenset({"ada", "bob", "cat"}),
        public=frozenset({"ada", "bob", "dan", "agent-1"}),
    )

    assert is_public(listed, [principal(sub) for sub in people], now()) is public


@pytest.mark.parametrize(
    "list_in_hand",
    [
        pytest.param(None, id="no list"),
        pytest.param(sharing_list(valid_until=now()), id="a list valid until exactly now"),
        pytest.param(sharing_list(valid_until=now() - timedelta(seconds=1)), id="an expired list"),
    ],
)
def test_no_valid_list_makes_nothing_public_calling_59(list_in_hand: SharingList | None) -> None:
    assert is_public(list_in_hand, [principal("ada")], now()) is False


def test_an_item_with_unknown_people_is_not_public_on_a_valid_list_calling_59() -> None:
    assert is_public(sharing_list(), None, now()) is False


def test_an_item_of_a_foreign_issuers_person_is_not_public_calling_59() -> None:
    assert is_public(sharing_list(), [principal("ada", "https://elsewhere.test")], now()) is False


def test_the_served_list_is_read_as_it_stands() -> None:
    assert parsed(sharing_body()) == SharingList(
        version=1,
        issuer=ISSUER,
        valid_until=datetime(2026, 11, 29, 12, 1, tzinfo=UTC),
        agents=frozenset({"ada"}),
        public=frozenset({"ada"}),
        agent_accounts=frozenset({"agent-1"}),
    )


def test_a_served_list_ignores_a_key_it_does_not_know() -> None:
    assert parsed(sharing_body(extra="later")) == parsed(sharing_body())


@pytest.mark.parametrize(
    "key", ["version", "issuer", "valid_until", "agents", "public", "agent_accounts"]
)
def test_a_served_list_without_a_key_is_malformed(key: str) -> None:
    body = json.loads(sharing_body())
    del body[key]

    assert refusal_of(json.dumps(body).encode()) is SharingListRefusal.MALFORMED


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(sharing_body(version="1"), id="a version that is not a number"),
        pytest.param(sharing_body(version=True), id="a version that is a boolean"),
        pytest.param(sharing_body(version=1.0), id="a version that is a float"),
        pytest.param(b"not json", id="a body that is not json"),
        pytest.param(b"", id="an empty body"),
        pytest.param(b"[]", id="a body that is not an object"),
        pytest.param(b"\xff\xfe", id="a body that is not text"),
        pytest.param(sharing_body(agents="ada"), id="a set that is not an array"),
        pytest.param(sharing_body(agents=[1]), id="a sub that is not text"),
        pytest.param(sharing_body(valid_until="soon"), id="an end that is no time"),
        pytest.param(sharing_body(valid_until="2026-11-29T12:01:00"), id="an end with no zone"),
    ],
)
def test_a_malformed_served_list_is_refused_as_malformed_calling_70(data: bytes) -> None:
    assert refusal_of(data) is SharingListRefusal.MALFORMED


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(sharing_body(version=2), id="version 2"),
        pytest.param(sharing_body(version=0), id="version 0"),
        pytest.param(sharing_body(version=-3), id="a negative version"),
        pytest.param(
            sharing_body(version=2, agents={"ada": True}), id="version 2 with another key set"
        ),
        pytest.param(b'{"version": 2}', id="version 2 with nothing else"),
    ],
)
def test_a_version_that_is_an_integer_other_than_1_is_refused_as_unknown_calling_70(
    data: bytes,
) -> None:
    assert refusal_of(data) is SharingListRefusal.UNKNOWN_VERSION


def test_a_list_valid_for_exactly_the_margin_past_its_fetch_is_taken_calling_70() -> None:
    at_the_margin = fetched() + SHARING_LIST_MARGIN

    taken = parsed(sharing_body(valid_until=at_the_margin.isoformat()))

    assert taken.valid_until == at_the_margin


def test_a_list_valid_for_longer_than_the_margin_past_its_fetch_is_beyond_it_calling_70() -> None:
    past_the_margin = fetched() + SHARING_LIST_MARGIN + timedelta(microseconds=1)

    data = sharing_body(valid_until=past_the_margin.isoformat())

    assert refusal_of(data) is SharingListRefusal.BEYOND_MARGIN


def test_a_list_already_past_its_end_parses_because_expiry_is_judged_at_use_calling_56() -> None:
    gone = fetched() - timedelta(seconds=1)

    assert parsed(sharing_body(valid_until=gone.isoformat())).valid_until == gone


def test_a_fetch_time_without_a_zone_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        parsed(sharing_body(), fetched_at=datetime(2026, 11, 29, 12, 0, 30))


def test_no_list_and_an_expired_one_are_no_valid_list_while_an_unexpired_one_stands() -> None:
    list_in_hand = sharing_list()
    expiry = list_in_hand.valid_until

    assert [
        valid_sharing_list(None, now()),
        valid_sharing_list(list_in_hand, expiry),
        valid_sharing_list(list_in_hand, expiry - timedelta(microseconds=1)),
    ] == [None, None, list_in_hand]


def test_an_admission_is_never_read_as_a_truth_value() -> None:
    with pytest.raises(TypeError, match="is Admission.ADMITTED"):
        bool(Admission.ADMITTED)
