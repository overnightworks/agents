"""The voice loop reports one decision end per decision, once what the decision caused is done."""

import pytest

from agents.backend import TurnStopKind, TurnStopped
from agents.turn import RejectionCode
from agents.voice import (
    DecisionEnded,
    DecisionFailed,
    HoldEnded,
    HoldEnding,
    ReplyUnreadable,
    SentenceRefused,
    StayedSilent,
    VoiceRefused,
    Woke,
)
from tests.support import voice_support
from tests.support.backend_fake import Raises, ScriptedBackend, completion, finish, piece
from tests.support.voice_lines import a_line
from tests.support.voice_support import (
    A_REFUSED_TURN,
    A_REFUSING_TURN,
    RETURNED,
    RecordingVoice,
    a_look_up_round,
    an_answer_of_two_that_is_playing,
    hang,
    run_hold,
    the_first_line_settles,
)

place = voice_support.place


def test_a_decision_reports_its_end_once_its_last_sentence_has_played(place):
    trace = place.trace
    voice = RecordingVoice(trace, seconds_per_sentence=5)
    backend = ScriptedBackend([piece("Eins. Zwei."), finish()], [piece("Gern."), finish()])

    async def hearing(trace):
        yield a_line(1, "Erzähl.")
        await trace.until(lambda: ("play", "Eins.") in trace.entries)
        yield a_line(2, "Und?")
        await trace.until(lambda: trace.count(DecisionEnded()) == 2)

    assert place.run(hearing, backend, voice=voice) == RETURNED

    assert trace.order_of(Woke(), DecisionEnded(), ("played", "Zwei."), ("played", "Gern.")) == [
        Woke(),
        ("played", "Zwei."),
        DecisionEnded(),
        Woke(),
        ("played", "Gern."),
        DecisionEnded(),
    ]


@pytest.mark.parametrize(
    ("reply", "report"),
    [
        (completion("[silent]"), StayedSilent()),
        (completion("[shout] Hallo."), ReplyUnreadable()),
        (A_REFUSING_TURN, A_REFUSED_TURN),
    ],
)
def test_a_silent_unreadable_or_failed_decision_reports_its_end_once(place, reply, report):
    backend = ScriptedBackend(reply)

    assert place.run(the_first_line_settles, backend) == RETURNED

    assert place.trace.events == [Woke(), report, DecisionEnded()]


@pytest.mark.parametrize(
    "refusal", [{("play", "Eins."): VoiceRefused()}, {("render", "Zwei."): VoiceRefused()}]
)
def test_a_refused_sound_reports_the_end_after_the_turn_was_closed(place, refusal):
    trace = place.trace
    voice = RecordingVoice(trace, raises=refusal)
    backend = ScriptedBackend([piece("Eins. Zwei. Drei. Vier"), hang])

    assert place.run(the_first_line_settles, backend, voice=voice) == RETURNED

    refused = next(event for event in trace.events if isinstance(event, SentenceRefused))
    assert trace.order_of(refused, ("closed",), DecisionEnded()) == [
        refused,
        ("closed",),
        DecisionEnded(),
    ]


def test_a_decision_reports_its_end_only_after_its_tools_have_run(place):
    backend = ScriptedBackend(
        [*a_look_up_round(place.trace, "[silent]", takes_a_moment=True), *completion("[silent]")]
    )

    async def hearing(trace):
        yield a_line(1, "Erzähl.")
        for _ in range(3):
            await trace.settled()

    assert place.run(hearing, backend) == RETURNED

    assert place.trace.order_of(("tool", "answered"), DecisionEnded()) == [
        ("tool", "answered"),
        DecisionEnded(),
    ]


@pytest.mark.parametrize(
    "wait",
    [7, None],
)
def test_a_busy_refusal_reports_its_wait_on_the_failed_decision(place, wait):
    busy = Raises(lambda: TurnStopped(TurnStopKind.REFUSED, RejectionCode.BUSY, retry_after_s=wait))

    assert place.run(the_first_line_settles, ScriptedBackend([busy])) == RETURNED

    assert place.trace.events == [
        Woke(),
        DecisionFailed(TurnStopKind.REFUSED, RejectionCode.BUSY, None, retry_after_s=wait),
        DecisionEnded(),
    ]


@pytest.mark.parametrize(
    ("reply", "last_played"),
    [("[continue]", "Zwei."), ("[finish]", "Eins."), ("Gut.", "Gut.")],
)
def test_an_answer_with_a_hold_reports_two_woke_and_one_end_after_its_ending_has_played(
    place, reply, last_played
):
    voice, backend = an_answer_of_two_that_is_playing(place, completion(reply))

    assert run_hold(place, backend, voice) == RETURNED

    trace = place.trace
    assert trace.events.count(Woke()) == 2
    assert trace.events.count(DecisionEnded()) == 1
    assert trace.events[-1] == DecisionEnded()
    assert trace.entries.index(("played", last_played)) < trace.entries.index(DecisionEnded())


@pytest.mark.parametrize(
    ("reply", "ending"),
    [(completion("[silent]"), HoldEnding.STOPPED), (A_REFUSING_TURN, HoldEnding.DROPPED)],
)
def test_a_stopping_or_dropping_hold_reports_the_end_after_the_paused_sentence_was_stopped(
    place, reply, ending
):
    voice, backend = an_answer_of_two_that_is_playing(place, reply)

    assert run_hold(place, backend, voice) == RETURNED

    trace = place.trace
    assert trace.events.count(DecisionEnded()) == 1
    assert trace.order_of(HoldEnded(ending), ("stopped", "Eins."), DecisionEnded())[-1] == (
        DecisionEnded()
    )
