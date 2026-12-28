"""A discarded hold decision: the next one waits until nobody of the talk-over speaks, is told
the words of a partial that went without a line, and one decision that no choice reached closes
early."""

import asyncio
from functools import partial

import pytest

from agents.voice import DecisionEnded, Held, HoldEnded, HoldEnding, Woke
from tests.support.backend_fake import ScriptedBackend, completion, finish, piece
from tests.support.voice_lines import a_line, speaking
from tests.support.voice_support import (
    HELD_AT_ONE,
    RETURNED,
    THE_FIRST_ANSWER,
    RecordingVoice,
    a_look_up_round,
    after,
    an_answer_of_two_that_is_playing,
    hang,
    held_row_telling,
    interjection_while_playing,
    last_user_message,
    the_sound_goes_on,
)

CONTINUED = HoldEnded(HoldEnding.CONTINUED)


def decisions_opened(trace, count: int):
    """Wait until the waking decision and the hold decisions make ``count``."""
    return trace.until(lambda: trace.count(Woke()) == count)


@pytest.mark.parametrize("cause", ["stale choice", "voided choice", "closed at its tool"])
def test_after_a_discarded_decision_the_next_opens_only_once_nobody_of_the_talk_over_speaks(
    place, cause
):
    trace = place.trace
    first_decision = {
        "stale choice": [after(trace, ("new words",)), piece("[continue]"), finish()],
        "voided choice": completion("[continue]"),
        "closed at its tool": [*a_look_up_round(trace), *completion()],
    }[cause]
    voice, backend = an_answer_of_two_that_is_playing(
        place, first_decision, completion("[continue]")
    )

    async def hearing(trace):
        async for event in interjection_while_playing(trace, words="Moment"):
            yield event
        await decisions_opened(trace, 2)
        await trace.settled()
        yield speaking(("Ben", "Moment mal"))
        trace.record(("new words",))
        await trace.settled()
        yield speaking(("Ben", "Moment mal, warte"))
        await trace.settled()
        assert trace.count(Woke()) == 2
        assert ("tool", "look_up") not in trace.entries
        yield a_line(2, "Moment mal, warte.", name="Ben")
        yield speaking()
        await the_sound_goes_on(trace, voice, ending=HoldEnding.CONTINUED)

    assert place.run(hearing, backend, voice=voice, waking={"Erzähl."}) == RETURNED

    assert len(backend.requests) == 3
    assert last_user_message(backend, 2) == ["Moment mal, warte.", HELD_AT_ONE]
    assert ("tool", "look_up") not in trace.entries


@pytest.mark.parametrize(
    ("said", "decisions"),
    [
        pytest.param(["Halt"], 2, id="shorter than the decision: one hold decision"),
        pytest.param(
            [f"Halt {count * 'mal '}" for count in range(12)],
            3,
            id="longer than the decision: two hold decisions",
        ),
    ],
)
def test_one_unbroken_talk_over_costs_at_most_two_hold_decisions(place, said, decisions):
    trace = place.trace
    slow = [partial(asyncio.sleep, 1.0), piece("[continue]"), finish()]
    voice, backend = an_answer_of_two_that_is_playing(place, slow)

    async def hearing(trace):
        async for event in interjection_while_playing(trace, words=said[0]):
            yield event
        for words in said[1:]:
            await asyncio.sleep(0.3)
            yield speaking(("Ben", words))
        yield a_line(2, f"{said[-1]}.", name="Ben")
        yield speaking()
        await the_sound_goes_on(trace, voice, ending=HoldEnding.CONTINUED)

    assert place.run(hearing, backend, voice=voice, waking={"Erzähl."}) == RETURNED

    assert trace.count(Woke()) == decisions


def test_while_one_of_two_talkers_never_stops_a_discarded_decision_is_followed_by_none(place):
    trace = place.trace
    voice, backend = an_answer_of_two_that_is_playing(
        place,
        [after(trace, ("new words",)), piece("[continue]"), finish()],
        completion("[continue]"),
    )

    async def hearing(trace):
        yield a_line(1, "Erzähl.")
        await trace.until(lambda: ("play", "Eins.") in trace.entries)
        yield speaking(("Ben", "Stopp"), ("Cy", "Also"))
        await decisions_opened(trace, 2)
        yield a_line(2, "Stopp jetzt.", name="Ben")
        yield speaking(("Cy", "Also"))
        trace.record(("new words",))
        await trace.settled()
        yield speaking(("Cy", "Also gut"))
        await trace.settled()

    assert place.run(hearing, backend, voice=voice, waking={"Erzähl."}) == RETURNED

    assert trace.count(Woke()) == 2
    assert not [event for event in trace.events if isinstance(event, HoldEnded)]


@pytest.mark.parametrize(
    "new_words_come",
    ["as the line of the talk-over's partial", "as a voice too short to show a partial"],
)
def test_a_decision_told_too_few_words_is_closed_before_its_choice_once_nobody_speaks(
    place, new_words_come
):
    voice, backend = an_answer_of_two_that_is_playing(
        place, [hang], [hang], completion("[continue]")
    )
    lines = ["Moment, wie meinst du das?", "Warte."]

    async def hearing(trace):
        async for event in interjection_while_playing(trace):
            yield event
        await decisions_opened(trace, 2)
        if new_words_come == "as the line of the talk-over's partial":
            yield a_line(2, lines[0], name="Ben")
            yield speaking()
        else:
            yield speaking()
            yield a_line(2, lines[0], name="Ben")
        await decisions_opened(trace, 3)
        await trace.settled()
        yield a_line(3, lines[1], name="Ben")
        await the_sound_goes_on(trace, voice, ending=HoldEnding.CONTINUED)

    assert place.run(hearing, backend, voice=voice, waking={"Erzähl."}) == RETURNED

    assert len(backend.requests) == 4
    assert last_user_message(backend, 3) == [*lines, HELD_AT_ONE]


def test_a_decision_whose_tool_started_is_not_closed_when_nobody_speaks_any_more(place):
    trace = place.trace
    voice, backend = an_answer_of_two_that_is_playing(
        place,
        [
            *a_look_up_round(
                trace,
                takes_a_moment=True,
                waits_for=lambda: ("new words",) in trace.entries,
            ),
            piece("[continue]"),
            finish(),
        ],
        completion("[continue]"),
    )

    async def hearing(trace):
        async for event in interjection_while_playing(trace):
            yield event
        yield speaking()
        await trace.until(lambda: ("tool", "look_up") in trace.entries)
        yield a_line(2, "Warte.", name="Ben")
        await trace.settled()
        trace.record(("new words",))
        await the_sound_goes_on(trace, voice, ending=HoldEnding.CONTINUED)

    assert place.run(hearing, backend, voice=voice, waking={"Erzähl."}) == RETURNED

    assert trace.count(("tool", "answered")) == 1
    assert len(backend.requests) == 3


@pytest.mark.parametrize(
    "before_it_went",
    [
        pytest.param([], id="as its words"),
        pytest.param([speaking(("Ben", ""))], id="revised to no word first"),
    ],
)
def test_a_stale_choice_leaves_the_next_decision_the_words_of_a_partial_that_went_without_a_line(
    place, before_it_went
):
    trace = place.trace
    voice, backend = an_answer_of_two_that_is_playing(
        place,
        [after(trace, ("new words",)), piece("[continue]"), finish()],
        completion("[continue]"),
    )

    async def hearing(trace):
        async for event in interjection_while_playing(trace, words="hör"):
            yield event
        await decisions_opened(trace, 2)
        yield speaking(("Ben", "hör auf"))
        trace.record(("new words",))
        await trace.settled()
        for event in before_it_went:
            yield event
        yield speaking()
        await the_sound_goes_on(trace, voice, ending=HoldEnding.CONTINUED)

    assert place.run(hearing, backend, voice=voice, waking={"Erzähl."}) == RETURNED

    assert last_user_message(backend, 2) == [held_row_telling(("Ben", "hör auf"))]


def test_the_words_of_a_gone_partial_are_kept_through_a_voided_choice(place):
    voice, backend = an_answer_of_two_that_is_playing(
        place, completion("[continue]"), completion("[continue]")
    )

    async def hearing(trace):
        yield a_line(1, "Erzähl.")
        await trace.until(lambda: ("play", "Eins.") in trace.entries)
        yield speaking(("Ben", "hör auf"), ("Cy", ""))
        await decisions_opened(trace, 2)
        await trace.settled()
        yield speaking(("Cy", ""))
        await trace.settled()
        yield speaking(("Cy", "Moment"))
        await trace.until(lambda: trace.count(Held()) == 2)
        yield speaking()
        await the_sound_goes_on(trace, voice, ending=HoldEnding.CONTINUED)

    assert place.run(hearing, backend, voice=voice, waking={"Erzähl."}) == RETURNED

    assert last_user_message(backend, 2) == [held_row_telling(("Ben", "hör auf"), ("Cy", "Moment"))]


@pytest.mark.parametrize(
    ("then", "told"),
    [
        pytest.param(
            [a_line(2, "Hör auf damit.", name="Ben")],
            [("Cy", "Also so")],
            id="their next line takes them",
        ),
        pytest.param(
            [speaking(("Ben", "doch nicht"), ("Cy", "Also so"))],
            [("Ben", "doch nicht"), ("Cy", "Also so")],
            id="their next partial with a word takes them",
        ),
        pytest.param(
            [speaking(("Ben", ""), ("Cy", "Also so"))],
            [("Ben", "hör auf"), ("Cy", "Also so")],
            id="their next partial without a word keeps them",
        ),
    ],
)
def test_the_words_of_a_gone_partial_go_with_that_persons_next_words(place, then, told):
    trace = place.trace
    voice, backend = an_answer_of_two_that_is_playing(
        place,
        [after(trace, ("new words",)), piece("[continue]"), finish()],
        completion("[continue]"),
    )

    async def hearing(trace):
        yield a_line(1, "Erzähl.")
        await trace.until(lambda: ("play", "Eins.") in trace.entries)
        yield speaking(("Ben", "hör auf"), ("Cy", "Also"))
        await decisions_opened(trace, 2)
        yield speaking(("Ben", "hör auf"), ("Cy", "Also so"))
        trace.record(("new words",))
        await trace.settled()
        yield speaking(("Cy", "Also so"))
        for event in then:
            yield event
        yield speaking()
        await the_sound_goes_on(trace, voice, ending=HoldEnding.CONTINUED)

    assert place.run(hearing, backend, voice=voice, waking={"Erzähl."}) == RETURNED

    assert last_user_message(backend, 2)[-1] == held_row_telling(*told)


def test_the_words_of_a_gone_partial_end_with_the_hold_and_silence_no_later_line(place):
    trace = place.trace
    voice = RecordingVoice(trace, held={"Eins.", "Zwei."})
    backend = ScriptedBackend(
        THE_FIRST_ANSWER,
        [after(trace, ("gone",)), piece("[continue]"), finish()],
        completion("[continue]"),
        completion("Gern."),
    )

    async def hearing(trace):
        async for event in interjection_while_playing(trace, words="hör auf"):
            yield event
        await decisions_opened(trace, 2)
        yield speaking()
        trace.record(("gone",))
        await trace.until(lambda: CONTINUED in trace.entries)
        voice.release("Eins.")
        await trace.until(lambda: ("play", "Zwei.") in trace.entries)
        yield speaking(("Cy", "Eine Frage"))
        await decisions_opened(trace, 3)
        yield speaking()
        await trace.until(lambda: trace.count(CONTINUED) == 2)
        voice.release("Zwei.")
        await trace.settled()
        yield a_line(2, "Hör auf.", name="Ben")
        await trace.settled()

    assert place.run(hearing, backend, voice=voice, waking={"Erzähl.", "Hör auf."}) == RETURNED

    held = last_user_message(backend, 2)[-1]["held"]
    assert held["talked_over"] == [{"name": "Cy", "text": "Eine Frage"}]
    assert trace.played[-1] == "Gern."


def test_the_words_of_a_gone_partial_end_with_a_hold_that_stops_the_answer(place):
    trace = place.trace
    voice = RecordingVoice(trace, held={"Eins.", "Neu."})
    backend = ScriptedBackend(
        THE_FIRST_ANSWER,
        [trace.settled, *completion("[silent]")],
        completion("Neu."),
        completion("[continue]"),
    )

    async def hearing(trace):
        async for event in interjection_while_playing(trace, words="hör auf"):
            yield event
        await decisions_opened(trace, 2)
        yield speaking()
        await trace.until(lambda: DecisionEnded() in trace.entries)
        yield a_line(2, "Neue Frage.")
        await trace.until(lambda: ("play", "Neu.") in trace.entries)
        yield speaking(("Cy", "Moment"))
        await decisions_opened(trace, 4)
        yield speaking()
        await trace.until(lambda: CONTINUED in trace.entries)
        voice.release("Neu.")
        await trace.settled()

    assert place.run(hearing, backend, voice=voice, waking={"Erzähl.", "Neue Frage."}) == RETURNED

    held = last_user_message(backend, 3)[-1]["held"]
    assert held["talked_over"] == [{"name": "Cy", "text": "Moment"}]
