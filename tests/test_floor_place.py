"""One rule over the floors of a place: a `speak` is refused `taken` while another member keeps the
place, and a held member that does not keep it gives way to the one that speaks. A member's window
states `place_floor` `taken` while another member keeps the place, else `free`. Every case brings
its floors into their states through `agents.floor`'s public methods."""

from collections.abc import Callable

import pytest

from agents.floor import Begun, Drop, Floor, HoldEnding, Wait, begin_sentence, place_floor
from agents.member_speaking import (
    ContinueSpeakingRefusal,
    PlaceFloor,
    SpeakRefusal,
    StopSpeakingRefusal,
    hold_place,
)
from tests.support.floor_support import (
    FIRST,
    HOLD,
    SECOND,
    a_sentence_renders,
    a_sentence_waits,
    held,
    held_at_once,
    held_while_rendering,
    held_while_speaking,
    lasts,
    new_floor,
    place_in,
    playing,
    rendered,
    stopping,
)


def held_with_a_waiting_choice() -> Floor[str]:
    """The person of the talk-over has just ended their turn and the choice has not played yet."""
    member = held_while_speaking()
    assert member.end_hold(HoldEnding.CONTINUED) == (Wait(),)
    member.utterance_ended("ann")
    return member


def held_with_a_render_in_flight() -> Floor[str]:
    member, _ticket = held_while_rendering()
    member.utterance_ended("ann")
    return member


def held_after_its_sentence_played_out() -> Floor[str]:
    member = playing(new_floor())
    assert lasts(member, "ann", "Moment")
    member.sentence_ended()
    member.sound_stopped_at(hold_place(FIRST, len(FIRST)), HOLD)
    member.utterance_ended("ann")
    return member


def held_while_only_a_bystander_speaks() -> Floor[str]:
    """``bo`` began before the sentence, so is no person of the talk-over."""
    member = new_floor()
    member.utterance_began("bo")
    playing(member, FIRST, SECOND)
    assert lasts(member, "ann", "Moment")
    member.sound_stopped_at(place_in(), HOLD)
    member.utterance_ended("ann")
    return member


KEEPING = [
    pytest.param(a_sentence_renders, id="a-sentence-renders"),
    pytest.param(a_sentence_waits, id="a-sentence-waits"),
    pytest.param(lambda: playing(new_floor()), id="a-sentence-plays"),
    pytest.param(stopping, id="stopping"),
    pytest.param(held_while_speaking, id="held-while-a-person-of-the-talk-over-speaks"),
    pytest.param(lambda: held_at_once(FIRST, text=""), id="held-wordless"),
    pytest.param(held_with_a_waiting_choice, id="held-while-a-choice-waits"),
    pytest.param(held_with_a_render_in_flight, id="held-while-a-sentence-renders"),
]

GIVING_WAY = [
    pytest.param(
        lambda: held(FIRST, SECOND), Drop(FIRST, (SECOND,), "Eins"), id="held-in-a-sentence"
    ),
    pytest.param(
        lambda: held(FIRST, SECOND, heard_to=0),
        Drop(FIRST, (SECOND,), None),
        id="held-before-a-word-was-heard",
    ),
    pytest.param(
        lambda: held_at_once(FIRST, SECOND),
        Drop(None, (FIRST, SECOND), None),
        id="held-between-sentences",
    ),
    pytest.param(
        held_after_its_sentence_played_out, Drop(None, (), None), id="held-with-nothing-left"
    ),
    pytest.param(
        held_while_only_a_bystander_speaks,
        Drop(FIRST, (SECOND,), "Eins"),
        id="held-while-only-a-bystander-speaks",
    ),
]


@pytest.mark.parametrize(
    ("state", "stated"),
    [
        pytest.param(new_floor, PlaceFloor.FREE, id="silent"),
        *(pytest.param(case.values[0], PlaceFloor.TAKEN, id=case.id) for case in KEEPING),
        *(pytest.param(case.values[0], PlaceFloor.FREE, id=case.id) for case in GIVING_WAY),
    ],
)
def test_the_place_is_stated_taken_to_others_only_while_a_member_keeps_it_and_free_to_that_member(
    state: Callable[[], Floor[str]], stated: PlaceFloor
) -> None:
    member = state()
    floors = {"a": member}
    before = record(member)

    assert place_floor("b", floors) is stated
    assert place_floor("b", floors | {"b": new_floor()}) is stated
    assert place_floor("a", floors) is PlaceFloor.FREE
    assert place_floor("a", floors | {"b": new_floor()}) is PlaceFloor.FREE

    assert record(member) == before


def record(member: Floor[str]) -> tuple[object, ...]:
    return (
        member.playing,
        member.waiting,
        member.renders,
        member.hold_id,
        member.holding,
        member.choice_waits,
        member.wordless,
    )


def taken_by(member: str, floors: dict[str, Floor[str]]) -> Begun[str, str]:
    """``member`` takes the place, and the app carries out what a hold that gave way drops, as
    after that member's own stop."""
    begun = begin_sentence(member, floors)
    assert isinstance(begun, Begun)
    for other, drop in begun.dropped.items():
        if drop.sentence is not None:
            floors[other].sentence_ended()
    return begun


@pytest.mark.parametrize("keeping", KEEPING)
def test_a_speak_is_refused_taken_while_another_member_keeps_the_place(
    keeping: Callable[[], Floor[str]],
) -> None:
    floors = {"a": keeping(), "b": new_floor()}
    before = record(floors["a"])

    assert begin_sentence("b", floors) is SpeakRefusal.TAKEN

    assert record(floors["a"]) == before
    assert floors["b"].renders == 0


def test_a_refused_speak_leaves_a_hold_that_would_give_way() -> None:
    floors = {"a": held(FIRST, SECOND), "b": new_floor(), "c": playing(new_floor())}
    before = record(floors["a"])

    assert begin_sentence("b", floors) is SpeakRefusal.TAKEN

    assert record(floors["a"]) == before
    assert [place_floor(member, floors) for member in floors] == [
        PlaceFloor.TAKEN,
        PlaceFloor.TAKEN,
        PlaceFloor.FREE,
    ]


def test_of_two_speaks_the_one_the_app_handles_first_takes_the_place() -> None:
    floors = {"a": new_floor(), "b": new_floor()}

    begun = taken_by("a", floors)

    assert begin_sentence("b", floors) is SpeakRefusal.TAKEN
    assert begun.dropped == {}
    assert floors["a"].render_ended(begun.ticket) is None


@pytest.mark.parametrize(
    "state",
    [
        pytest.param(new_floor, id="silent"),
        *KEEPING,
        pytest.param(lambda: held(FIRST, SECOND), id="held-and-giving-way"),
    ],
)
def test_a_member_alone_at_a_place_is_never_refused_taken(
    state: Callable[[], Floor[str]],
) -> None:
    alone = state()
    hold = alone.hold_id

    begun = taken_by("a", {"a": alone})

    assert begun.dropped == {}
    assert alone.hold_id == hold


def test_a_person_talking_over_the_speaker_after_a_refusal_holds_it_as_before() -> None:
    floors = {"a": playing(new_floor(), FIRST, SECOND), "b": new_floor()}
    assert begin_sentence("b", floors) is SpeakRefusal.TAKEN
    speaker = floors["a"]

    assert lasts(speaker, "ann", "Moment")
    speaker.sound_stopped_at(place_in(), HOLD)

    assert (speaker.hold_id, speaker.playing, speaker.waiting) == (HOLD, FIRST, (SECOND,))
    assert begin_sentence("b", floors) is SpeakRefusal.TAKEN
    assert not floors["b"].holding


@pytest.mark.parametrize(("held_member", "dropped"), GIVING_WAY)
def test_a_held_member_that_does_not_keep_the_place_gives_way_and_its_rest_is_dropped(
    held_member: Callable[[], Floor[str]], dropped: Drop[str]
) -> None:
    floors = {"a": held_member(), "b": new_floor(), "c": new_floor()}

    begun = begin_sentence("b", floors)

    assert isinstance(begun, Begun)
    assert begun.dropped == {"a": dropped}
    assert (floors["a"].holding, floors["a"].hold_id, floors["a"].waiting) == (False, None, ())
    assert floors["b"].render_ended(begun.ticket) is None


@pytest.mark.parametrize(
    ("call", "answer"),
    [
        pytest.param(
            lambda floors: floors["a"].continue_speaking(HOLD),
            ContinueSpeakingRefusal.NOT_INTERRUPTED,
            id="continue-naming-the-hold",
        ),
        pytest.param(
            lambda floors: floors["a"].stop(HOLD, place_in()),
            StopSpeakingRefusal.NOT_INTERRUPTED,
            id="stop-naming-the-hold",
        ),
        pytest.param(
            lambda floors: floors["a"].speak_refusal(HOLD),
            SpeakRefusal.NOT_INTERRUPTED,
            id="speak-naming-the-hold",
        ),
        pytest.param(
            lambda floors: floors["a"].stop(None, place_in()),
            StopSpeakingRefusal.NOTHING_PLAYING,
            id="stop-naming-no-hold",
        ),
        pytest.param(
            lambda floors: begin_sentence("a", floors),
            SpeakRefusal.TAKEN,
            id="speak-naming-no-hold",
        ),
    ],
)
def test_a_member_that_gave_way_is_answered_as_one_without_a_hold(
    call: Callable[[dict[str, Floor[str]]], object], answer: object
) -> None:
    floors = {"a": held(FIRST, SECOND), "b": new_floor()}
    taken_by("b", floors)

    assert call(floors) is answer


type Change = tuple[Floor[str], Callable[[], object]]


def its_last_sentence_ends() -> Change:
    speaker = playing(new_floor())
    return speaker, speaker.sentence_ended


def its_voice_fails_with_nothing_waiting() -> Change:
    speaker = new_floor()
    ticket = speaker.render_begins()
    return speaker, lambda: speaker.render_ended(ticket)


def its_stopped_sentence_ends() -> Change:
    speaker = playing(new_floor())
    speaker.stop(None, speaker.place)
    return speaker, speaker.sentence_ended


def the_sentence_its_gone_hold_dropped_ends() -> Change:
    speaker = held(FIRST)
    assert isinstance(begin_sentence("c", {"a": speaker, "c": new_floor()}), Begun)
    return speaker, speaker.sentence_ended


@pytest.mark.parametrize(
    "arranged",
    [
        pytest.param(its_last_sentence_ends, id="its-last-sentence-ends"),
        pytest.param(its_voice_fails_with_nothing_waiting, id="its-voice-fails-nothing-waiting"),
        pytest.param(its_stopped_sentence_ends, id="its-stopped-sentence-ends"),
        pytest.param(
            the_sentence_its_gone_hold_dropped_ends, id="the-sentence-its-gone-hold-dropped-ends"
        ),
    ],
)
def test_the_place_is_free_in_the_change_that_leaves_its_speaker_silent(
    arranged: Callable[[], Change],
) -> None:
    speaker, change = arranged()
    floors = {"a": speaker, "b": new_floor()}
    assert begin_sentence("b", floors) is SpeakRefusal.TAKEN
    assert place_floor("b", floors) is PlaceFloor.TAKEN

    change()

    assert place_floor("b", floors) is PlaceFloor.FREE
    assert taken_by("b", floors).dropped == {}


def test_the_taker_reads_taken_until_the_dropped_sentence_of_the_hold_it_ended_has_ended() -> None:
    floors = {"a": held(FIRST), "b": new_floor()}

    assert isinstance(begin_sentence("b", floors), Begun)
    assert place_floor("b", floors) is PlaceFloor.TAKEN

    floors["a"].sentence_ended()

    assert place_floor("b", floors) is PlaceFloor.FREE


def test_the_taker_reads_free_at_once_after_ending_a_hold_between_sentences() -> None:
    floors = {"a": held_at_once(FIRST, SECOND), "b": new_floor()}

    assert isinstance(begin_sentence("b", floors), Begun)

    assert place_floor("b", floors) is PlaceFloor.FREE


@pytest.mark.parametrize("keeping", KEEPING)
def test_a_stop_an_end_or_a_pause_of_the_member_frees_the_place(
    keeping: Callable[[], Floor[str]],
) -> None:
    floors = {"a": keeping(), "b": new_floor()}
    leaving = floors["a"]

    leaving.stop(None, leaving.place)
    leaving.sentence_ended()

    assert place_floor("b", floors) is PlaceFloor.FREE
    assert taken_by("b", floors).dropped == {}


def style_refused(member: Floor[str], begun: Begun[str, str]) -> None:
    assert member.render_ended(begun.ticket) is None


def no_sound_comes(member: Floor[str], begun: Begun[str, str]) -> None:
    assert member.render_ended(begun.ticket) is None
    member.enter(SECOND, reply=False)
    member.next_start()
    member.sentence_ended()


@pytest.mark.parametrize(
    "comes_to_nothing",
    [
        pytest.param(style_refused, id="its-style-is-refused"),
        pytest.param(no_sound_comes, id="no-sound-comes"),
    ],
)
def test_a_sentence_that_took_the_place_and_came_to_nothing_frees_it_and_revives_no_ended_hold(
    comes_to_nothing: Callable[[Floor[str], Begun[str, str]], None],
) -> None:
    floors = {"a": held(FIRST, SECOND), "b": new_floor()}
    begun = taken_by("b", floors)

    comes_to_nothing(floors["b"], begun)

    assert place_floor("a", floors) is PlaceFloor.FREE
    assert (floors["a"].holding, floors["a"].waiting) == (False, ())
    assert taken_by("a", floors).dropped == {}


def the_next_waits(speaker: Floor[str]) -> None:
    rendered(speaker, SECOND)


def the_next_renders(speaker: Floor[str]) -> None:
    speaker.render_begins()


@pytest.mark.parametrize(
    "prepare_the_next",
    [
        pytest.param(the_next_waits, id="the-next-waits"),
        pytest.param(the_next_renders, id="the-next-renders"),
    ],
)
def test_the_place_stays_taken_between_two_sentences_while_the_next_one_is_on_its_way(
    prepare_the_next: Callable[[Floor[str]], None],
) -> None:
    floors = {"a": playing(new_floor()), "b": new_floor()}
    prepare_the_next(floors["a"])

    floors["a"].sentence_ended()

    assert place_floor("b", floors) is PlaceFloor.TAKEN
    assert begin_sentence("b", floors) is SpeakRefusal.TAKEN


def test_another_member_may_take_the_place_between_two_sentences_of_an_answer() -> None:
    floors = {"a": playing(new_floor()), "b": new_floor()}
    floors["a"].sentence_ended()

    assert place_floor("b", floors) is PlaceFloor.FREE
    begun = taken_by("b", floors)

    assert begin_sentence("a", floors) is SpeakRefusal.TAKEN
    assert floors["b"].render_ended(begun.ticket) is None
    assert taken_by("a", floors).dropped == {}
