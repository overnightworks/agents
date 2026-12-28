"""An act line through the voice loop: told to the model, never asked, never a wake."""

import pytest

from agents.voice import Held, HoldEnded, HoldEnding
from tests.support.backend_fake import ScriptedBackend, completion
from tests.support.voice_lines import a_line, speaking
from tests.support.voice_support import (
    RETURNED,
    THE_FIRST_ANSWER,
    RecordingVoice,
    a_look_up_round,
    conversation_of,
    interjection_while_playing,
    messages_of,
    rows_of,
)


@pytest.mark.parametrize("own", [False, True], ids=["an act of another", "an own act"])
def test_an_act_line_the_rule_would_wake_is_never_asked_and_reaches_the_model_marked(place, own):
    backend = ScriptedBackend(completion("Gern."))

    async def hearing(trace):
        yield a_line(
            1, "listener legt ab.", name="Ben", kind="move", spoken=False, act=True, own=own
        )
        await trace.settled()
        assert backend.requests == []
        yield a_line(2, "Danke.")
        await trace.settled()

    assert place.run(hearing, backend) == RETURNED

    assert place.trace.asked == [("Danke.", False)]
    [message] = messages_of(backend.requests[0])[1:]
    assert [(row["text"], row.get("act")) for row in rows_of(message)] == [
        ("listener legt ab.", True),
        ("Danke.", None),
    ]


def test_an_act_line_after_an_answer_leaves_the_following_short_reply_the_first_line_after(place):
    backend = ScriptedBackend(completion("Eins."), completion("Gern."))

    async def hearing(trace):
        yield a_line(1, "Frage?")
        await trace.settled()
        yield a_line(2, "Ben legt ab.", name="Ben", kind="move", spoken=False, act=True)
        yield a_line(3, "Ja.", name="Ben")
        await trace.settled()

    def wakes(line, *, first_after_answer):
        return first_after_answer or line.text == "Frage?"

    assert place.run(hearing, backend, wakes=wakes) == RETURNED

    assert place.trace.asked == [("Frage?", False), ("Ja.", True)]
    assert conversation_of(backend.requests[1])[-1] == ("user", ["Ben legt ab.", "Ja."])


def test_an_act_line_under_a_talkers_name_counts_no_words_of_the_talk_over(place):
    trace = place.trace
    voice = RecordingVoice(trace, held={"Eins."})
    backend = ScriptedBackend(
        THE_FIRST_ANSWER,
        [
            *a_look_up_round(trace, waits_for=lambda: ("entered",) in trace.entries),
            *completion("[continue]"),
        ],
    )

    async def hearing(trace):
        async for event in interjection_while_playing(trace):
            yield event
        yield speaking()
        await trace.until(lambda: ("tool", "look_up") in trace.entries)
        yield a_line(2, "Ben blättert weiter.", name="Ben", kind="move", spoken=False, act=True)
        trace.record(("entered",))
        await trace.until(lambda: HoldEnded(HoldEnding.CONTINUED) in trace.entries)
        voice.release("Eins.")
        await trace.settled()

    assert place.run(hearing, backend, voice=voice) == RETURNED

    assert len(backend.requests) == 2
    assert trace.count(("tool", "look_up")) == 1


def test_an_act_line_under_a_persons_name_ends_no_utterance_of_theirs(place):
    trace = place.trace
    voice = RecordingVoice(trace, held={"Eins."})
    backend = ScriptedBackend(THE_FIRST_ANSWER)

    async def hearing(trace):
        yield speaking(("Ada", "Ich glaube"))
        yield a_line(1, "Erzähl.", name="Ben")
        await trace.until(lambda: ("play", "Eins.") in trace.entries)
        yield a_line(2, "Ada legt ab.", name="Ada", kind="move", spoken=False, act=True)
        yield speaking(("Ada", "Ich glaube nicht"))
        await trace.settled()
        voice.release("Eins.")
        await trace.settled()

    assert place.run(hearing, backend, voice=voice) == RETURNED

    assert Held() not in trace.events
