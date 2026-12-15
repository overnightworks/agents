"""What an agent says to an app to accept or decline an invitation: the argument records."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from agents.figure_vocabulary import FigureGesture
from agents.member import (
    LARGEST_KEEP_DAYS,
    AcceptInvitationArguments,
    DeclineInvitationArguments,
    DeclineInvitationReason,
    Invitation,
    Looks,
    PlaceRef,
    Standing,
    StandingState,
    Voices,
)

PLACE = PlaceRef(kind="room", id="r-1")
INVITATION = Invitation(id="i-1", epoch=3, expires_at=datetime(2026, 11, 8, 12, tzinfo=UTC))


def test_accept_invitation_arguments_take_the_place_straight_from_the_standing() -> None:
    standing = Standing(place=PLACE, state=StandingState.INVITED, invitation=INVITATION)
    assert standing.invitation is not None

    arguments = AcceptInvitationArguments(
        place=standing.place, invitation=standing.invitation.id, epoch=standing.invitation.epoch
    )

    assert json.loads(arguments.model_dump_json()) == {
        "place": {"kind": "room", "id": "r-1"},
        "invitation": "i-1",
        "epoch": 3,
    }
    assert AcceptInvitationArguments.model_validate_json(arguments.model_dump_json()) == arguments


def test_accept_invitation_arguments_carry_the_keep_period_in_days_only_when_given() -> None:
    """CALLING-69."""
    standing = Standing(place=PLACE, state=StandingState.INVITED, invitation=INVITATION)
    assert standing.invitation is not None
    given = AcceptInvitationArguments(
        place=standing.place,
        invitation=standing.invitation.id,
        epoch=standing.invitation.epoch,
        keep_days=30,
    )

    assert json.loads(given.model_dump_json())["keep_days"] == 30
    assert AcceptInvitationArguments.model_validate_json(given.model_dump_json()) == given
    assert "keep_days" not in json.loads(
        AcceptInvitationArguments(place=PLACE, invitation="i-1", epoch=3).model_dump_json()
    )


def test_accept_invitation_arguments_bound_the_keep_period_at_the_largest_keep_days() -> None:
    """CALLING-69."""
    largest = AcceptInvitationArguments(
        place=PLACE, invitation="i-1", epoch=3, keep_days=LARGEST_KEEP_DAYS
    )
    assert largest.keep_days == LARGEST_KEEP_DAYS
    with pytest.raises(ValidationError):
        AcceptInvitationArguments(
            place=PLACE, invitation="i-1", epoch=3, keep_days=LARGEST_KEEP_DAYS + 1
        )


ACCEPT_WIRE = {"place": {"kind": "room", "id": "r-1"}, "invitation": "i-1", "epoch": 3}
DECLINE_WIRE = ACCEPT_WIRE | {"reason": "busy"}


@pytest.mark.parametrize(
    "fields",
    [
        {"epoch": -1},
        {"epoch": 1.0},
        {"invitation": ""},
        {"extra": 1},
        {"keep_days": 0},
        {"keep_days": 1.5},
    ],
    ids=[
        "negative-epoch",
        "fractional-epoch",
        "empty-invitation",
        "unknown-member",
        "zero-keep-days",
        "fractional-keep-days",
    ],
)
def test_accept_invitation_arguments_with_a_malformed_field_are_refused(
    fields: dict[str, Any],
) -> None:
    """REL-13: an unknown key in the arguments is refused."""
    wire = ACCEPT_WIRE | fields

    wire_text = json.dumps(wire)

    with pytest.raises(ValidationError):
        AcceptInvitationArguments.model_validate_json(wire_text)


def test_decline_invitation_arguments_take_the_place_from_the_standing_with_reason_busy() -> None:
    """CALLING-29."""
    standing = Standing(place=PLACE, state=StandingState.INVITED, invitation=INVITATION)
    assert standing.invitation is not None

    arguments = DeclineInvitationArguments(
        place=standing.place,
        invitation=standing.invitation.id,
        epoch=standing.invitation.epoch,
        reason=DeclineInvitationReason.BUSY,
    )

    assert json.loads(arguments.model_dump_json()) == DECLINE_WIRE
    assert DeclineInvitationArguments.model_validate_json(arguments.model_dump_json()) == arguments


@pytest.mark.parametrize(
    "wire",
    [
        {key: value for key, value in DECLINE_WIRE.items() if key != "reason"},
        DECLINE_WIRE | {"reason": "full"},
        DECLINE_WIRE | {"reason": "BUSY"},
        DECLINE_WIRE | {"reason": None},
        DECLINE_WIRE | {"epoch": -1},
        DECLINE_WIRE | {"invitation": ""},
        DECLINE_WIRE | {"extra": 1},
    ],
    ids=[
        "no-reason",
        "other-reason",
        "upper-case-reason",
        "null-reason",
        "negative-epoch",
        "empty-invitation",
        "unknown-member",
    ],
)
def test_decline_invitation_arguments_with_a_malformed_field_are_refused(
    wire: dict[str, Any],
) -> None:
    wire_text = json.dumps(wire)

    with pytest.raises(ValidationError):
        DeclineInvitationArguments.model_validate_json(wire_text)


FIGURE_WIRE = {"url": "https://figures.example/a.glb", "sha256": "ab12" * 16}
CLIP_WIRE = {"url": "https://figures.example/wave.vrma", "sha256": "cd34" * 16}
ROOM_WIRE = {"url": "https://figures.example/room.glb", "sha256": "ef56" * 16}
FIGURE_LOOK_WIRE = {"kind": "figure"} | FIGURE_WIRE
VIDEO_LOOK_WIRE = {"kind": "video", "name": "studio-1"}


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"figure": FIGURE_WIRE},
        {"voices": ["nova-2.hd_x"]},
        {"voices": ["en_US-example-medium"]},
        {"voices": ["nova", "alloy", "echo"]},
        {"voices": ["b", "a", "c"]},
        {"voices": ["Nova", "nova"]},
        {"voices": [f"v{number}" for number in range(8)]},
        {"voices": ["a" * 64]},
        {"figure": FIGURE_WIRE, "voices": ["nova"]},
    ],
    ids=[
        "neither",
        "figure-only",
        "one-voice",
        "voice-with-capitals",
        "voices-in-order",
        "order-not-sorted",
        "names-differing-in-case-only",
        "eight-voices",
        "voice-of-64-characters",
        "both",
    ],
)
def test_accept_invitation_arguments_take_a_figure_and_voices_in_order_or_neither(
    fields: dict[str, Any],
) -> None:
    arguments = AcceptInvitationArguments.model_validate_json(json.dumps(ACCEPT_WIRE | fields))

    dumped = json.loads(arguments.model_dump_json())
    assert dumped.get("voices") == fields.get("voices")
    assert ("voices" in dumped) == ("voices" in fields)
    assert dumped.get("figure") == fields.get("figure")
    assert ("figure" in dumped) == ("figure" in fields)
    assert AcceptInvitationArguments.model_validate_json(arguments.model_dump_json()) == arguments


def figure_with(**fields: Any) -> dict[str, Any]:
    return {"figure": FIGURE_WIRE | fields}


def clip_with(**fields: Any) -> dict[str, Any]:
    clips = {gesture.value: CLIP_WIRE | fields for gesture in FigureGesture}
    return {"figure": FIGURE_WIRE | {"gestures": clips}}


def look_with(**fields: Any) -> dict[str, Any]:
    return {"looks": [FIGURE_LOOK_WIRE | fields]}


def look_clip_with(**fields: Any) -> dict[str, Any]:
    clips = {gesture.value: CLIP_WIRE | fields for gesture in FigureGesture}
    return {"looks": [FIGURE_LOOK_WIRE | {"gestures": clips}]}


def look_room_with(**fields: Any) -> dict[str, Any]:
    return {"looks": [FIGURE_LOOK_WIRE | {"room": ROOM_WIRE | fields}]}


@pytest.fixture(
    params=[figure_with, clip_with, look_with, look_clip_with, look_room_with],
    ids=["figure", "clip", "look", "look-clip", "look-room"],
)
def ref_with(request: pytest.FixtureRequest) -> Callable[..., dict[str, Any]]:
    return request.param


@pytest.mark.parametrize(
    "url",
    [
        "http://figures.example/a.glb",
        "https://user@figures.example/a.glb",
        "https://user:secret@figures.example/a.glb",
        "https://figures.example/a.glb?v=1",
        "https://figures.example/a.glb#top",
        "/figures/a.glb",
        "figures.example/a.glb",
        "https:///a.glb",
        "https://ho st/a.glb",
        "https://ho\x00st/a.glb",
        "https://ho\tst/a.glb",
        "https://host/a\nb.glb",
        " https://host/a.glb",
        "https://%/a.glb",
        "https://evil.example\\.good.example/a.glb",
        "https://host/a\\b.glb",
        "https://host:abc/a.glb",
        "https://host:99999/a.glb",
        'https://ho"st/a.glb',
        "https://ho<st/a.glb",
        "https://ho>st/a.glb",
        "https://ho^st/a.glb",
        "https://ho`st/a.glb",
        "https://ho{st/a.glb",
        "https://ho|st/a.glb",
        "https://ho}st/a.glb",
    ],
    ids=[
        "http",
        "user",
        "user-password",
        "query",
        "fragment",
        "relative",
        "no-scheme",
        "no-host",
        "space-in-host",
        "nul-in-host",
        "tab",
        "newline",
        "leading-space",
        "percent-host",
        "backslash-in-host",
        "backslash-in-path",
        "non-numeric-port",
        "port-over-65535",
        "double-quote-in-host",
        "less-than-in-host",
        "greater-than-in-host",
        "caret-in-host",
        "backtick-in-host",
        "open-brace-in-host",
        "pipe-in-host",
        "close-brace-in-host",
    ],
)
def test_accept_invitation_arguments_refuse_a_url_that_is_not_a_plain_https_address(
    url: str, ref_with: Callable[..., dict[str, Any]]
) -> None:
    wire_text = json.dumps(ACCEPT_WIRE | ref_with(url=url))

    with pytest.raises(ValidationError):
        AcceptInvitationArguments.model_validate_json(wire_text)


@pytest.mark.parametrize(
    "digest",
    ["a" * 63, "a" * 65, "A" * 64, "g" * 64, "", " " + "a" * 63],
    ids=["short", "long", "uppercase", "non-hex", "empty", "space"],
)
def test_accept_invitation_arguments_refuse_a_digest_that_is_not_64_lowercase_hex(
    digest: str, ref_with: Callable[..., dict[str, Any]]
) -> None:
    wire_text = json.dumps(ACCEPT_WIRE | ref_with(sha256=digest))

    with pytest.raises(ValidationError):
        AcceptInvitationArguments.model_validate_json(wire_text)


@pytest.mark.parametrize(
    "fields",
    [
        {"voices": []},
        {"voices": [f"v{number}" for number in range(9)]},
        {"voices": ["nova", "nova"]},
        {"voices": ["nova", "alloy", "nova"]},
        {"voices": "nova"},
        {"voices": ["no va"]},
        {"voices": ["no/va"]},
        {"voices": [""]},
        {"voices": ["a" * 65]},
        {"voices": ["n\u00f6va"]},
        {"voices": ["nova\n"]},
        {"voices": ["nova", 1]},
        {"voice": "nova"},
        {"voice": "nova", "voices": ["nova"]},
    ],
    ids=[
        "empty-list",
        "nine-voices",
        "duplicate-voice",
        "duplicate-voice-apart",
        "bare-name",
        "space",
        "slash",
        "empty-name",
        "65-characters",
        "non-ascii-letter",
        "trailing-newline",
        "non-string-name",
        "old-voice-key",
        "old-voice-key-beside-voices",
    ],
)
def test_accept_invitation_arguments_refuse_voices_outside_the_form(
    fields: dict[str, Any],
) -> None:
    wire_text = json.dumps(ACCEPT_WIRE | fields)

    with pytest.raises(ValidationError):
        AcceptInvitationArguments.model_validate_json(wire_text)


@pytest.mark.parametrize(
    "voices",
    [[f"v{number}" for number in range(9)], ["nova", "alloy", "nova"]],
    ids=["nine-voices", "duplicate-voice"],
)
def test_a_host_side_voices_type_refuses_what_the_accept_arguments_refuse(
    voices: list[str],
) -> None:
    wire_text = json.dumps(ACCEPT_WIRE | {"voices": voices})
    voices_adapter = TypeAdapter(Voices)

    with pytest.raises(ValidationError):
        voices_adapter.validate_python(voices)
    with pytest.raises(ValidationError):
        AcceptInvitationArguments.model_validate_json(wire_text)


def test_a_figure_takes_a_clip_for_each_base_gesture_and_reads_them_back() -> None:
    """CALLING-39."""
    wire = ACCEPT_WIRE | clip_with()

    arguments = AcceptInvitationArguments.model_validate_json(json.dumps(wire))

    assert arguments.figure is not None
    assert set(arguments.figure.gestures) == set(FigureGesture)
    assert json.loads(arguments.model_dump_json()) == wire


@pytest.mark.parametrize("gestures", [{}, None], ids=["empty", "absent"])
def test_a_figure_without_clips_dumps_without_the_key(gestures: dict[str, Any] | None) -> None:
    figure = FIGURE_WIRE if gestures is None else FIGURE_WIRE | {"gestures": gestures}

    arguments = AcceptInvitationArguments.model_validate_json(
        json.dumps(ACCEPT_WIRE | {"figure": figure})
    )

    assert json.loads(arguments.model_dump_json())["figure"] == FIGURE_WIRE


@pytest.mark.parametrize(
    "gestures",
    [
        {"somersault": CLIP_WIRE},
        {"Wave": CLIP_WIRE},
        [CLIP_WIRE],
        {"wave": "https://figures.example/wave.vrma"},
        {"wave": CLIP_WIRE | {"extra": 1}},
        {"wave": {"url": CLIP_WIRE["url"]}},
    ],
    ids=["unknown-gesture", "other-case", "list", "bare-url", "unknown-member", "no-digest"],
)
def test_a_figure_refuses_clips_that_name_no_base_gesture_or_are_no_file_reference(
    gestures: object,
) -> None:
    wire_text = json.dumps(ACCEPT_WIRE | {"figure": FIGURE_WIRE | {"gestures": gestures}})

    with pytest.raises(ValidationError):
        AcceptInvitationArguments.model_validate_json(wire_text)


@pytest.mark.parametrize(
    ("fields", "failing_path"),
    [
        ({"gestures": {"wave": CLIP_WIRE}}, ("gestures",)),
        ({"room": ROOM_WIRE}, ("room",)),
    ],
    ids=["clips", "room"],
)
def test_clips_or_a_room_cannot_be_given_without_a_figure(
    fields: dict[str, Any], failing_path: tuple[str, ...]
) -> None:
    """CALLING-39, CALLING-52."""
    wire_text = json.dumps(ACCEPT_WIRE | fields)

    with pytest.raises(ValidationError) as failed:
        AcceptInvitationArguments.model_validate_json(wire_text)

    assert [(error["loc"], error["type"]) for error in failed.value.errors()] == [
        (failing_path, "extra_forbidden")
    ]


def test_the_old_figure_carries_no_room() -> None:
    """CALLING-52."""
    wire_text = json.dumps(ACCEPT_WIRE | {"figure": FIGURE_WIRE | {"room": ROOM_WIRE}})

    with pytest.raises(ValidationError):
        AcceptInvitationArguments.model_validate_json(wire_text)


@pytest.mark.parametrize(
    "looks",
    [
        [FIGURE_LOOK_WIRE],
        [VIDEO_LOOK_WIRE],
        [VIDEO_LOOK_WIRE, FIGURE_LOOK_WIRE],
        [FIGURE_LOOK_WIRE, VIDEO_LOOK_WIRE | {"name": "a" * 64}],
        [VIDEO_LOOK_WIRE, VIDEO_LOOK_WIRE | {"name": "Studio-1"}, FIGURE_LOOK_WIRE],
        [FIGURE_LOOK_WIRE | {"gestures": {"wave": CLIP_WIRE}}],
        [FIGURE_LOOK_WIRE | {"room": ROOM_WIRE}],
    ],
    ids=[
        "figure",
        "video",
        "video-before-figure",
        "name-of-64-characters",
        "names-differing-in-case-only",
        "figure-with-a-clip",
        "figure-with-a-room",
    ],
)
def test_accept_invitation_arguments_keep_the_looks_in_order_and_read_them_back(
    looks: list[dict[str, Any]],
) -> None:
    """CALLING-41."""
    wire = ACCEPT_WIRE | {"looks": looks}

    arguments = AcceptInvitationArguments.model_validate_json(json.dumps(wire))

    assert json.loads(arguments.model_dump_json()) == wire


def test_an_accept_without_looks_dumps_without_the_key_and_the_figure_stays_beside_them() -> None:
    without = AcceptInvitationArguments.model_validate_json(json.dumps(ACCEPT_WIRE))
    both = ACCEPT_WIRE | {"looks": [VIDEO_LOOK_WIRE], "figure": FIGURE_WIRE}

    assert "looks" not in json.loads(without.model_dump_json())
    assert (
        json.loads(
            AcceptInvitationArguments.model_validate_json(json.dumps(both)).model_dump_json()
        )
        == both
    )


@pytest.mark.parametrize(
    "looks",
    [
        [],
        [FIGURE_LOOK_WIRE, FIGURE_LOOK_WIRE],
        [
            FIGURE_LOOK_WIRE,
            VIDEO_LOOK_WIRE,
            FIGURE_LOOK_WIRE | {"url": "https://figures.example/b"},
        ],
        [VIDEO_LOOK_WIRE, VIDEO_LOOK_WIRE],
        [VIDEO_LOOK_WIRE, FIGURE_LOOK_WIRE, VIDEO_LOOK_WIRE],
        [{"name": "studio-1"}],
        [FIGURE_WIRE],
        [{"kind": "hologram", "name": "studio-1"}],
        [VIDEO_LOOK_WIRE | {"url": "https://figures.example/a.glb"}],
        [VIDEO_LOOK_WIRE | {"gestures": {}}],
        [VIDEO_LOOK_WIRE | {"room": ROOM_WIRE}],
        [FIGURE_LOOK_WIRE | {"name": "studio-1"}],
        [{"kind": "video"}],
        [VIDEO_LOOK_WIRE | {"name": ""}],
        [VIDEO_LOOK_WIRE | {"name": "a" * 65}],
        [VIDEO_LOOK_WIRE | {"name": "studio 1"}],
        [VIDEO_LOOK_WIRE | {"name": "studi\u00f6"}],
        [VIDEO_LOOK_WIRE | {"name": "studio-1\n"}],
        [VIDEO_LOOK_WIRE | {"name": 1}],
        "studio-1",
        [{"kind": "figure", "look": "studio-1"}],
    ],
    ids=[
        "empty-list",
        "two-figures-equal",
        "two-figures-apart",
        "video-name-twice",
        "video-name-twice-apart",
        "no-kind",
        "figure-ref-without-kind",
        "unknown-kind",
        "video-with-a-url",
        "video-with-gestures",
        "video-with-a-room",
        "figure-with-a-name",
        "video-without-a-name",
        "empty-name",
        "65-characters",
        "space",
        "non-ascii-letter",
        "trailing-newline",
        "non-string-name",
        "bare-name",
        "figure-with-an-unknown-key",
    ],
)
def test_accept_invitation_arguments_refuse_looks_outside_the_form(looks: Any) -> None:
    """CALLING-41."""
    wire_text = json.dumps(ACCEPT_WIRE | {"looks": looks})

    with pytest.raises(ValidationError):
        AcceptInvitationArguments.model_validate_json(wire_text)


@pytest.mark.parametrize(
    "looks",
    [
        [FIGURE_LOOK_WIRE, FIGURE_LOOK_WIRE],
        [VIDEO_LOOK_WIRE, VIDEO_LOOK_WIRE],
    ],
    ids=["two-figures", "video-name-twice"],
)
def test_a_host_side_looks_type_refuses_what_the_accept_arguments_refuse(
    looks: list[dict[str, Any]],
) -> None:
    wire_text = json.dumps(ACCEPT_WIRE | {"looks": looks})
    looks_text = json.dumps(looks)
    looks_adapter = TypeAdapter(Looks)

    with pytest.raises(ValidationError):
        looks_adapter.validate_json(looks_text)
    with pytest.raises(ValidationError):
        AcceptInvitationArguments.model_validate_json(wire_text)
