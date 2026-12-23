"""Builders of the wire dicts an app and an agent exchange about a member."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from logline import current_traceparent, unit_trace
from logline.trace import current_trace_id
from pydantic import BaseModel, ValidationError

from agents.figure_vocabulary import FigureFraming, FigureGesture
from agents.member import AnswerParties, Interrupted, PlaceWindow


@dataclass(frozen=True)
class WakingTrace:
    traceparent: str
    trace_id: str


def a_waking_trace() -> WakingTrace:
    with unit_trace(None):
        traceparent, trace_id = current_traceparent(), current_trace_id()
    assert traceparent is not None
    assert trace_id is not None
    return WakingTrace(traceparent, trace_id)


def window_from(wire: dict[str, Any]) -> PlaceWindow:
    return PlaceWindow.model_validate_json(json.dumps(wire))


def entry(seq: int, **fields: Any) -> dict[str, Any]:
    return {"seq": seq, "kind": "said", "name": "ada", "text": "hello", "own": False} | fields


def talked_over_wire(**fields: Any) -> dict[str, Any]:
    return {
        "id": "t-1",
        "playing": True,
        "speech": [{"name": "ada", "text": "wait"}],
    } | fields


PARTY_KEYS = frozenset({"by", "audience", "present", "origin", "origin_reference"})


def principal_wire(sub: str, iss: str = "https://realm.test") -> dict[str, Any]:
    return {"iss": iss, "sub": sub}


def party_wire(sub: str, kind: str = "person", iss: str = "https://realm.test") -> dict[str, Any]:
    return {"principal": principal_wire(sub, iss), "kind": kind}


ADA = party_wire("ada")
BOB = party_wire("bob")
THE_MEMBER = party_wire("member-1", "agent")


def call_meta_wire(**fields: Any) -> dict[str, Any]:
    """The meta of a relayed call as a runner sends it: ada and the member were told the place's
    people, ada listens and bob is the one other person the call concerns."""
    return {
        "told_present": [ADA, THE_MEMBER],
        "listeners": [principal_wire("ada")],
        "concerned": [principal_wire("bob")],
    } | fields


def answer_parties_wire(**fields: Any) -> dict[str, Any]:
    """The parties an app tells of an answer: ada received it, and bob was there with her."""
    return {"audience": [ADA], "present": [ADA, BOB]} | fields


def answer_parties() -> AnswerParties:
    """``answer_parties_wire()`` read as the record."""
    return AnswerParties.model_validate_json(json.dumps(answer_parties_wire()))


def party_stamp(**fields: Any) -> dict[str, Any]:
    """The party fields of a line or a partial: ada said it to the member, bob only was there."""
    return {"by": ADA, "audience": [ADA, THE_MEMBER], "present": [ADA, THE_MEMBER, BOB]} | fields


def stamped_window_wire(**fields: Any) -> dict[str, Any]:
    """A window that carries every party field and origin in every record that has one."""
    speech = {"name": "ada", "text": "wait"} | party_stamp()
    return {
        "generation": "g",
        "starts_at": 1,
        "entries": [entry(1, origin=THE_MEMBER, origin_reference="built-1", **party_stamp())],
        "present": [ADA, THE_MEMBER, BOB],
        "talked_over": talked_over_wire(speech=[speech]),
    } | fields


def stamped_view_wire(**fields: Any) -> dict[str, Any]:
    return {
        "revision": 1,
        "awaits_you": False,
        "state": {},
        "audience": [ADA, THE_MEMBER],
    } | fields


def without_keys(node: Any, keys: frozenset[str]) -> Any:
    """A JSON value with every object key in ``keys`` removed at any depth."""
    if isinstance(node, list):
        return [without_keys(item, keys) for item in node]
    if not isinstance(node, dict):
        return node
    return {key: without_keys(value, keys) for key, value in node.items() if key not in keys}


def talked_window_wire(**fields: Any) -> dict[str, Any]:
    return {
        "generation": "g",
        "starts_at": 1,
        "entries": [entry(1)],
        "talked_over": talked_over_wire(),
    } | fields


def spoken_wire(**fields: Any) -> dict[str, Any]:
    return {"spoken": True} | fields


def written_wire(**fields: Any) -> dict[str, Any]:
    return {"written": True} | fields


def accept_wire(**fields: Any) -> dict[str, Any]:
    return {"place": {"kind": "room", "id": "r-1"}, "invitation": "i-1", "epoch": 3} | fields


def decline_wire(**fields: Any) -> dict[str, Any]:
    return accept_wire(reason="busy") | fields


def speak_wire(**fields: Any) -> dict[str, Any]:
    return {"place": {"kind": "room", "id": "r-1"}, "text": "Shall we start?"} | fields


def interrupted_wire(**fields: Any) -> dict[str, Any]:
    return {"id": "h-1", "place": {"at": "between_sentences"}} | fields


def a_hold(**fields: Any) -> Interrupted:
    return Interrupted.model_validate(interrupted_wire(**fields))


def stop_wire(**fields: Any) -> dict[str, Any]:
    return {"place": {"kind": "room", "id": "r-1"}} | fields


def continue_wire(**fields: Any) -> dict[str, Any]:
    return {"place": {"kind": "room", "id": "r-1"}, "interrupted": "h-1"} | fields


def turn_state_wire(**fields: object) -> dict[str, object]:
    return {"place": {"kind": "room", "id": "r-1"}} | fields


def gesture_wire(**fields: object) -> dict[str, object]:
    first_gesture = next(iter(FigureGesture)).value
    return {"place": {"kind": "room", "id": "r-1"}, "gesture": first_gesture} | fields


def framing_wire(**fields: object) -> dict[str, object]:
    first_framing = next(iter(FigureFraming)).value
    return {"place": {"kind": "room", "id": "r-1"}, "framing": first_framing} | fields


def is_refused(record: type[BaseModel], wire: dict[str, Any]) -> bool:
    """Whether the record refuses the wire as JSON."""
    try:
        record.model_validate_json(json.dumps(wire))
    except ValidationError:
        return True
    return False


def keys_at_any_depth(node: Any) -> set[str]:
    """Every object key found at any depth of a JSON value."""
    if isinstance(node, list):
        return {key for item in node for key in keys_at_any_depth(item)}
    if not isinstance(node, dict):
        return set()
    return set(node) | {key for value in node.values() for key in keys_at_any_depth(value)}
