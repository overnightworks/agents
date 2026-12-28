"""The tools of a hold decision: each handler starts only once nobody of the talk-over speaks and
the decision was told every word, or follows the decision's choice."""

import pytest

from agents.voice import Held, HoldEnded, HoldEnding
from tests.support.backend_fake import ScriptedBackend, completion, finish, piece
from tests.support.voice_lines import a_line, speaking
from tests.support.voice_support import (
    RETURNED,
    THE_FIRST_ANSWER,
    RecordingVoice,
    a_look_up_round,
    after,
    interjection_while_playing,
)

THE_TOOL = ("tool", "look_up")
CONTINUED = HoldEnded(HoldEnding.CONTINUED)


def a_voice_holding(trace) -> RecordingVoice:
    return RecordingVoice(trace, held={"Eins."})


@pytest.mark.parametrize(
    "keeps_it_waiting",
    ["the talker, saying nothing new", "a second voice without words"],
)
def test_a_tool_before_the_choice_runs_once_nobody_speaks_in_the_same_decision(
    place, keeps_it_waiting
):
    trace = place.trace
    voice = a_voice_holding(trace)
    backend = ScriptedBackend(
        THE_FIRST_ANSWER, [*a_look_up_round(trace), piece("[continue]"), finish()]
    )

    async def hearing(trace):
        async for event in interjection_while_playing(trace):
            yield event
        if keeps_it_waiting == "a second voice without words":
            yield speaking(("Ben", "Moment"), ("Cy", ""))
            yield speaking(("Cy", ""))
        else:
            yield a_line(2, "Moment.", name="Ben")
            yield speaking(("Ben", "Moment"))
        await trace.settled()
        assert THE_TOOL not in trace.entries
        yield speaking()
        await trace.until(lambda: CONTINUED in trace.entries)
        voice.release("Eins.")
        await trace.settled()

    assert place.run(hearing, backend, voice=voice, waking={"Erzähl."}) == RETURNED

    assert trace.count(THE_TOOL) == 1
    assert len(backend.requests) == 2


@pytest.mark.parametrize("meanwhile", ["nothing", "a line with new words"])
@pytest.mark.parametrize("reply", ["[continue]", "[finish]", "Gern."])
def test_a_tool_beside_a_waiting_choice_runs_once_the_choice_plays(place, reply, meanwhile):
    trace = place.trace
    voice = a_voice_holding(trace)
    backend = ScriptedBackend(THE_FIRST_ANSWER, [*a_look_up_round(trace, reply), *completion()])

    async def hearing(trace):
        async for event in interjection_while_playing(trace):
            yield event
        await trace.settled()
        if meanwhile == "a line with new words":
            yield a_line(2, "Moment, anders.", name="Ben")
        await trace.settled()
        assert THE_TOOL not in trace.entries
        yield speaking()
        await trace.until(lambda: THE_TOOL in trace.entries)
        await trace.settled()
        voice.release("Eins.")
        await trace.settled()

    assert place.run(hearing, backend, voice=voice, waking={"Erzähl."}) == RETURNED

    assert trace.count(THE_TOOL) == 1
    assert len(backend.requests) == 2


@pytest.mark.parametrize("discarded_by", ["a voice that goes on", "a choice over new words"])
def test_a_tool_beside_a_discarded_choice_never_runs(place, discarded_by):
    trace = place.trace
    voice = a_voice_holding(trace)
    round_of_the_tool = [*a_look_up_round(trace, "[silent]"), *completion()]
    first_decision = {
        "a voice that goes on": [*a_look_up_round(trace, "[continue]"), *completion()],
        "a choice over new words": [after(trace, ("new words",)), *round_of_the_tool],
    }[discarded_by]
    backend = ScriptedBackend(THE_FIRST_ANSWER, first_decision, completion("[continue]"))

    async def hearing(trace):
        async for event in interjection_while_playing(trace):
            yield event
        await trace.settled()
        yield speaking(("Ben", "Moment mal"))
        trace.record(("new words",))
        await trace.settled()
        yield speaking()
        await trace.until(lambda: CONTINUED in trace.entries)
        voice.release("Eins.")
        await trace.settled()

    assert place.run(hearing, backend, voice=voice, waking={"Erzähl."}) == RETURNED

    assert THE_TOOL not in trace.entries
    assert len(backend.requests) == 3


def test_a_tool_of_a_stopping_choice_runs_while_the_talk_over_goes_on(place):
    trace = place.trace
    voice = a_voice_holding(trace)
    backend = ScriptedBackend(
        THE_FIRST_ANSWER, [*a_look_up_round(trace, "[silent]"), *completion()]
    )

    async def hearing(trace):
        async for event in interjection_while_playing(trace):
            yield event
        await trace.until(lambda: THE_TOOL in trace.entries)
        await trace.settled()

    assert place.run(hearing, backend, voice=voice) == RETURNED

    assert HoldEnded(HoldEnding.STOPPED) in trace.events
    assert trace.count(THE_TOOL) == 1


def test_a_tool_of_a_carried_out_choice_runs_under_a_newer_talk_over(place):
    trace = place.trace
    voice = a_voice_holding(trace)
    backend = ScriptedBackend(
        THE_FIRST_ANSWER,
        [
            *a_look_up_round(trace, "[continue]"),
            after(trace, ("newer",)),
            *a_look_up_round(trace, call_id="call-2"),
            *completion(),
        ],
        completion("[continue]"),
    )

    async def hearing(trace):
        async for event in interjection_while_playing(trace):
            yield event
        yield speaking()
        await trace.until(lambda: CONTINUED in trace.entries)
        yield speaking(("Cy", "Eine Frage"))
        await trace.until(lambda: trace.count(Held()) == 2)
        trace.record(("newer",))
        await trace.until(lambda: trace.count(THE_TOOL) == 2)
        yield speaking()
        await trace.until(lambda: trace.count(CONTINUED) == 2)
        voice.release("Eins.")
        await trace.settled()

    assert place.run(hearing, backend, voice=voice, waking={"Erzähl."}) == RETURNED

    assert trace.count(THE_TOOL) == 2


def test_new_words_between_two_tools_of_a_round_close_the_decision_before_the_second(place):
    trace = place.trace
    voice = a_voice_holding(trace)
    backend = ScriptedBackend(
        THE_FIRST_ANSWER,
        [
            *a_look_up_round(trace, waits_for=lambda: ("new words",) in trace.entries),
            *a_look_up_round(trace, call_id="call-2"),
            *completion(),
        ],
        completion("[continue]"),
    )

    async def hearing(trace):
        async for event in interjection_while_playing(trace):
            yield event
        yield speaking()
        await trace.until(lambda: THE_TOOL in trace.entries)
        yield a_line(2, "Warte.", name="Ben")
        trace.record(("new words",))
        await trace.until(lambda: CONTINUED in trace.entries)
        voice.release("Eins.")
        await trace.settled()

    assert place.run(hearing, backend, voice=voice, waking={"Erzähl."}) == RETURNED

    assert trace.count(THE_TOOL) == 1
    assert len(backend.requests) == 3
