"""Who may share a place with a realm agent, and what may be public, on platform's served list."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from agents.sharing import (
    Admission,
    SharingList,
    SharingListError,
    is_public,
    shares_with_agents,
    sharing_list_from_json,
)
from agents.turn import Principal

ISSUER = "https://id.test"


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


def principal(sub: str, iss: str = ISSUER) -> Principal:
    return Principal(iss=iss, sub=sub)


def served(**changes: object) -> bytes:
    body: dict[str, object] = {
        "version": 1,
        "issuer": ISSUER,
        "valid_until": "2026-11-29T12:01:00Z",
        "agents": ["ada"],
        "public": ["ada"],
        "agent_accounts": ["agent-1"],
    }
    return json.dumps(body | changes).encode()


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


def test_an_item_with_an_empty_wide_set_is_public_on_a_valid_list_calling_59() -> None:
    assert is_public(sharing_list(), (), now()) is True


def test_an_item_of_a_foreign_issuers_person_is_not_public_calling_59() -> None:
    assert is_public(sharing_list(), [principal("ada", "https://elsewhere.test")], now()) is False


def test_the_served_list_is_read_as_it_stands() -> None:
    assert sharing_list_from_json(served()) == SharingList(
        version=1,
        issuer=ISSUER,
        valid_until=datetime(2026, 11, 29, 12, 1, tzinfo=UTC),
        agents=frozenset({"ada"}),
        public=frozenset({"ada"}),
        agent_accounts=frozenset({"agent-1"}),
    )


def test_a_served_list_ignores_a_key_it_does_not_know() -> None:
    assert sharing_list_from_json(served(extra="later")) == sharing_list_from_json(served())


@pytest.mark.parametrize(
    "key", ["version", "issuer", "valid_until", "agents", "public", "agent_accounts"]
)
def test_a_served_list_without_a_key_is_refused(key: str) -> None:
    body = json.loads(served())
    del body[key]
    data = json.dumps(body).encode()

    with pytest.raises(SharingListError):
        sharing_list_from_json(data)


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(served(version=2), id="an unknown version"),
        pytest.param(served(version="1"), id="a version that is not a number"),
        pytest.param(served(version=True), id="a version that is a boolean"),
        pytest.param(served(version=1.0), id="a version that is a float"),
        pytest.param(b"not json", id="a body that is not json"),
        pytest.param(b"", id="an empty body"),
        pytest.param(b"[]", id="a body that is not an object"),
        pytest.param(b"\xff\xfe", id="a body that is not text"),
        pytest.param(served(agents="ada"), id="a set that is not an array"),
        pytest.param(served(agents=[1]), id="a sub that is not text"),
        pytest.param(served(valid_until="soon"), id="an end that is no time"),
        pytest.param(served(valid_until="2026-11-29T12:01:00"), id="an end with no zone"),
    ],
)
def test_a_malformed_served_list_is_refused(data: bytes) -> None:
    with pytest.raises(SharingListError):
        sharing_list_from_json(data)


def test_an_admission_is_never_read_as_a_truth_value() -> None:
    with pytest.raises(TypeError, match="is Admission.ADMITTED"):
        bool(Admission.ADMITTED)
