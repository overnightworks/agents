"""The party fields of the member records: who said, received and witnessed, and their rules."""

from __future__ import annotations

import json
from typing import Any

import pytest

from agents.member import PlaceEntry, PlaceView, PlaceWindow
from agents.member_party import AnswerParties, CallMeta, Party, PartyKind
from agents.member_speaking import PartialSpeech
from tests.support.member_wire import (
    ADA,
    BOB,
    PARTY_KEYS,
    THE_MEMBER,
    answer_parties_wire,
    call_meta_wire,
    entry,
    is_refused,
    party_stamp,
    party_wire,
    principal_wire,
    stamped_view_wire,
    stamped_window_wire,
)

OTHER_ISSUER = party_wire("ada", iss="https://elsewhere.test")
ADA_AS_AGENT = party_wire("ada", "agent")
SPEECH = {"name": "ada", "text": "wait"}


def stamped_entry(**fields: Any) -> dict[str, Any]:
    return entry(1, **(party_stamp() | fields))


def within_entry(**fields: Any) -> tuple[type[Any], dict[str, Any]]:
    return PlaceEntry, stamped_entry(**fields)


def within_partial(**fields: Any) -> tuple[type[Any], dict[str, Any]]:
    return PartialSpeech, SPEECH | party_stamp(**fields)


def within_window(**fields: Any) -> tuple[type[Any], dict[str, Any]]:
    return PlaceWindow, stamped_window_wire(**fields)


def within_view(**fields: Any) -> tuple[type[Any], dict[str, Any]]:
    return PlaceView, stamped_view_wire(**fields)


def refusing(case: tuple[type[Any], dict[str, Any]], id: str) -> Any:
    return pytest.param(*case, id=id)


UNSOUND = [
    refusing(within_entry(by=BOB), "by outside the audience, in a line"),
    refusing(
        within_entry(audience=[ADA, THE_MEMBER, party_wire("eve")]), "audience outside present"
    ),
    refusing(within_entry(audience=[ADA, ADA]), "a party twice in the audience of a line"),
    refusing(
        within_entry(present=[ADA, ADA, THE_MEMBER, BOB]), "a party twice in present of a line"
    ),
    refusing(within_entry(origin=OTHER_ISSUER), "two issuers in a line"),
    refusing(within_entry(origin_reference="built-1"), "a reference without an origin"),
    refusing(within_entry(present=[ADA, THE_MEMBER, OTHER_ISSUER]), "an issuer apart in present"),
    refusing(within_partial(by=BOB), "by outside the audience, in a partial"),
    refusing(
        within_partial(audience=[ADA, THE_MEMBER, BOB, party_wire("eve")]),
        "audience outside present, in a partial",
    ),
    refusing(within_partial(audience=[ADA, ADA]), "a party twice in a partial"),
    refusing(
        within_partial(present=[ADA, THE_MEMBER, BOB, OTHER_ISSUER]), "an issuer apart in a partial"
    ),
    refusing(within_window(present=[ADA, ADA]), "a party twice in the present of a window"),
    refusing(within_window(present=[ADA, OTHER_ISSUER]), "two issuers in the present of a window"),
    refusing(within_view(audience=[ADA, ADA]), "a party twice in the audience of a view"),
    refusing(within_view(audience=[ADA, OTHER_ISSUER]), "two issuers in the audience of a view"),
]


@pytest.mark.parametrize(("record", "wire"), UNSOUND)
def test_parties_that_break_a_record_rule_are_refused(
    record: type[Any], wire: dict[str, Any]
) -> None:
    assert is_refused(record, wire)


@pytest.mark.parametrize("missing", ["by", "audience", "present"])
def test_a_partial_speech_carries_its_three_party_fields_all_or_none(missing: str) -> None:
    wire = SPEECH | {key: value for key, value in party_stamp().items() if key != missing}

    assert is_refused(PartialSpeech, wire)


SOUND = [
    pytest.param(PlaceEntry, entry(1), id="a line without a party"),
    pytest.param(PlaceEntry, stamped_entry(), id="a stamped line"),
    pytest.param(PlaceEntry, entry(1, present=[ADA]), id="a line with present alone"),
    pytest.param(PlaceEntry, entry(1, by=ADA), id="a line with by alone"),
    pytest.param(PlaceEntry, entry(1, origin=THE_MEMBER), id="a line with an origin alone"),
    pytest.param(
        PlaceEntry,
        entry(1, origin=THE_MEMBER, origin_reference="built-1"),
        id="a line with an origin and its reference",
    ),
    pytest.param(
        PlaceEntry,
        stamped_entry(audience=[ADA, ADA_AS_AGENT], present=[ADA, ADA_AS_AGENT]),
        id="a person and her own agent are two parties with one principal",
    ),
    pytest.param(PartialSpeech, SPEECH, id="a partial without a party"),
    pytest.param(PartialSpeech, SPEECH | party_stamp(), id="a stamped partial"),
    pytest.param(PlaceWindow, stamped_window_wire(), id="a window stamped throughout"),
    pytest.param(PlaceView, stamped_view_wire(), id="a stamped view"),
]


@pytest.mark.parametrize(("record", "wire"), SOUND)
def test_sound_parties_read_back_from_their_json_unchanged(
    record: type[Any], wire: dict[str, Any]
) -> None:
    read = record.model_validate_json(json.dumps(wire))

    dumped = json.loads(read.model_dump_json())
    assert all(dumped[key] == value for key, value in wire.items() if key in PARTY_KEYS)
    assert record.model_validate_json(read.model_dump_json()) == read


def test_a_party_names_a_principal_and_whether_it_is_a_person_or_an_agent() -> None:
    read = PlaceEntry.model_validate_json(json.dumps(stamped_entry()))

    assert read.present is not None
    assert {party.kind for party in read.present} == {PartyKind.PERSON, PartyKind.AGENT}
    assert Party.model_validate_json(json.dumps(ADA)) in read.present


def test_a_party_of_another_kind_is_refused() -> None:
    assert is_refused(Party, ADA | {"kind": "robot"})


ADA_ID = principal_wire("ada")
BOB_ID = principal_wire("bob")
ELSEWHERE_ID = principal_wire("ada", iss="https://elsewhere.test")


@pytest.mark.parametrize(
    "wire",
    [
        pytest.param(call_meta_wire(listeners=[ADA_ID, ADA_ID]), id="a listener twice"),
        pytest.param(call_meta_wire(concerned=[BOB_ID, BOB_ID]), id="a concerned person twice"),
        pytest.param(
            call_meta_wire(concerned=[ADA_ID]), id="a person who listens and is concerned"
        ),
        pytest.param(call_meta_wire(told_present=[ADA, ADA]), id="a party told twice"),
        pytest.param(
            call_meta_wire(told_present=[ADA, party_wire("eve", iss="https://elsewhere.test")]),
            id="two issuers among the parties told",
        ),
        pytest.param(call_meta_wire(listeners=[ELSEWHERE_ID]), id="a listener of another issuer"),
        pytest.param(
            call_meta_wire(concerned=[principal_wire("bob", iss="https://elsewhere.test")]),
            id="a concerned person of another issuer",
        ),
        pytest.param(
            {key: value for key, value in call_meta_wire().items() if key != "told_present"},
            id="no party told",
        ),
        pytest.param(call_meta_wire(origin=ADA), id="an origin the server knows"),
    ],
)
def test_a_call_meta_that_breaks_its_rules_is_refused_keep_1(wire: dict[str, Any]) -> None:
    """KEEP-1: the sets of a relayed call are disjoint, hold no one twice and name one issuer."""
    assert is_refused(CallMeta, wire)


@pytest.mark.parametrize(
    "wire",
    [
        pytest.param(call_meta_wire(), id="every set given"),
        pytest.param(call_meta_wire(listeners=[], concerned=[]), id="both sets empty"),
        pytest.param(call_meta_wire(reference="a"), id="a reference of one character"),
        pytest.param(
            call_meta_wire(reference="A-z_0123456789" + "f" * 50),
            id="a reference of 64 characters of every kind",
        ),
        pytest.param(
            {key: value for key, value in call_meta_wire().items() if key != "listeners"},
            id="no listeners given",
        ),
        pytest.param(
            {key: value for key, value in call_meta_wire().items() if key != "concerned"},
            id="no concerned given",
        ),
        pytest.param(
            call_meta_wire(told_present=[ADA, party_wire("ada", "agent")]),
            id="a person and her agent told",
        ),
    ],
)
def test_a_call_meta_that_keeps_its_rules_reads_back_unchanged_keep_1(wire: dict[str, Any]) -> None:
    """KEEP-1: an empty set is a set; only an absent one is missing."""
    read = CallMeta.model_validate_json(json.dumps(wire))

    assert json.loads(read.model_dump_json()) == wire


@pytest.mark.parametrize(
    "wire",
    [
        pytest.param(
            answer_parties_wire(audience=[ADA, BOB], present=[ADA]), id="audience outside present"
        ),
        pytest.param(answer_parties_wire(present=[ADA, ADA]), id="a party twice in present"),
        pytest.param(answer_parties_wire(audience=[ADA, ADA]), id="a party twice in audience"),
        pytest.param(
            answer_parties_wire(present=[ADA, OTHER_ISSUER]), id="two issuers among the parties"
        ),
        pytest.param({"audience": [ADA]}, id="no present"),
        pytest.param({"present": [ADA]}, id="no audience"),
    ],
)
def test_answer_parties_that_break_the_party_rules_are_refused(wire: dict[str, Any]) -> None:
    assert is_refused(AnswerParties, wire)


@pytest.mark.parametrize(
    "wire",
    [
        pytest.param(answer_parties_wire(), id="a narrow set within a wide one"),
        pytest.param(answer_parties_wire(audience=[], present=[]), id="both sets empty"),
        pytest.param(answer_parties_wire(audience=[ADA], present=[ADA]), id="the sets equal"),
        pytest.param(
            answer_parties_wire(audience=[ADA_AS_AGENT], present=[ADA, ADA_AS_AGENT, THE_MEMBER]),
            id="a place's sets hold agents",
        ),
    ],
)
def test_answer_parties_that_keep_the_party_rules_read_back_unchanged(
    wire: dict[str, Any],
) -> None:
    read = AnswerParties.model_validate_json(json.dumps(wire))

    assert json.loads(read.model_dump_json()) == wire
