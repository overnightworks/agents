"""The voice loop: lines in, the host's wake rule, one decision at a time, sentences out.

A talk-over holds the answer; a decision on it ends the hold, unless the talk-over held no word,
when the hold ends by itself.

The host passes ``run_voice_loop`` its ``AgentDefinition`` with a voice section, its
``AgentBackend``, the one ``TurnPerson`` the loop runs for, never a speaker: every decision is
charged to that person's budget at the gateway, which bounds the loop, as it has no cap and no rate
limit of its own. The system text is the agent's prompt, ``voice.reply.PROTOCOL_TEXT`` and the
host's pinned ``context``; a runner whose reply a ``ReplyReader`` reads outside the loop keeps
``REPLY_RULES`` in the system text of every turn, so that the front stays fixed across spoken and
written turns, says in its own words which turns the rules hold for, marks each spoken turn in that
turn's message and never adds the rules to the end of a spoken turn's messages. ``VoiceOut`` is the
host's sound, ``WakeRule`` its wake rule and ``report`` receives each ``VoiceEvent``.

The hearing port yields finished lines (``PlaceEntry``) in increasing ``seq`` and
``PartialsChanged``; a host that yields only lines is never held. A new window ``generation`` is a
new loop. A host whose lines carry no language names its language in the prompt or ``context``; the
protocol text tells the model the same rule, so what it writes and what the host speaks agree.

Being talked over. The loop holds its answer itself, from the partial speech it is given, and reads
neither ``talked_over`` nor ``interrupted``, the member wire's hold for a runner outside the app
(HEARING-32, HEARING-200 to HEARING-210 and HEARING-215 are the rules). From ``Woke`` until the
answer has ended, a hold included, the first partial of a person's utterance that began during the
answer reports ``Held``, stops the sentence that plays (``pause``) and starts no other, also while
the reply is still written. A partial exists only for a lasting voice, so a shorter voice holds
nothing and reaches the agent as its line, and an utterance that began before the answer never
holds, however long it goes on. The partial arrives about the bound after the voice began, so a
voice that began up to the bound before ``Woke`` counts as a talk-over. A person who starts while
the talk-over stands joins it; a start after it ended is a newer talk-over. The agent's own voice is
the host's to keep out by echo cancellation: the loop does not test partials for echoes, so an echo
the host lets through holds the answer once per sentence that plays.

The talk-over ends once nobody of it speaks. A person's finished line ends their utterance and
their next partial begins a new one; they speak, and a choice that plays waits, until a change
without them. A talk-over none of whose people's partials and lines held a word (``has_words``,
also after a person's partial went) opens no decision: once the sound has stopped and the newest
``PartialsChanged`` is empty, the loop reports ``HoldEnded(went_on)`` and goes on with what the
hold holds, with no wait for the held turn's reading, and the next decision opens over the line
``told_went_on()``. A fresh utterance holds again. For a talk-over that held a word, once the sound
has stopped and the held turn has been read to its end, tool rounds included, a hold decision
opens over every line heard since, a finished line of the interjection among them, and the hold
line ``told_hold(place, unsaid, talked_over)``, which ``HOLD_RULES`` explains to the model. The
wait for the held turn is bounded by its ``maxDurationSeconds``; a person whose question the speech
service splits into two finals wakes the agent on the first and holds it on the second before
anything has played, so the first model call is spent for nothing and the decision waits for the
whole first reply. Both costs are among those the host's latency measurement reads. Only the first
opening read in the decision's reply decides:

======================================  ===============  =====================================
Reply opens with                        ``HoldEnded``    What the loop does
======================================  ===============  =====================================
``[continue]`` alone, at the round's    ``continued``    resumes the stopped sentence from where
end                                                      it stopped; the held queue plays on
``[continue]`` and words, at the first  ``said_then_     stops the sentence for good, says the
word                                    continued``      words, then the held queue plays on
``[finish]``                            ``finished``     resumes the stopped sentence; once it
                                                         has ended, drops the queue and the
                                                         sentences rendered ahead
``[silent]``                            ``stopped``      stops the sentence for good and drops
                                                         the queue
speech                                  ``answered``     stops the sentence for good, drops the
                                                         queue and plays this decision's
                                                         sentences
anything else, no opening, or a failed  ``dropped``      as ``stopped``; its lines stay
decision                                                 undecided
======================================  ===============  =====================================

A ``[continue]`` whose turn fails before its round ends goes on. After ``[finish]`` or
``[silent]``, and in every round after one whose opening was read, nothing is spoken. Once the
decision's choice is carried out, its tools run to their end, also once the sound has stopped and
under a newer talk-over; the next decision starts after them, unless the host refused the sound.
The decision's reply is recorded as the sentences that started after the ending, or, when none did,
the marker it wrote; a drop records nothing and leaves the interjection's lines to the next
decision. Only a reader made for a hold reads ``[continue]`` and ``[finish]``; in any other
decision they are unreadable. No timer ends a hold: a talk-over that never ends keeps it, and when
hearing ends while held the loop closes the turns, stops the sound and returns. A ``resume`` the
host refuses reports ``SentenceRefused`` for the paused sentence and ends the answer, as a refused
play does.

The events of a hold follow this order::

    Woke  [StayedSilent|ReplyUnreadable]*  SentenceStarted*      the answer
      Held                                                       a talk-over holds it
      Woke  [StayedSilent|ReplyUnreadable|DecisionFailed]?       the hold decision
      (Held?  Woke  [..]?)*                                      a discarded decision, decided
                                                                 again; a voided choice's Held,
                                                                 with no HoldEnded between
      HoldEnded(continued)  SentenceStarted*                     the queue
    | HoldEnded(finished)                                        the resumed sentence plays out
    | HoldEnded(said_then_continued)  SentenceStarted*           the short line, then the queue
    | HoldEnded(answered)   SentenceStarted*                     the new sentences
    | HoldEnded(stopped | dropped)
      [SentenceRefused]                                          a refused resume or play
      (Held ... HoldEnded)*                                      a newer talk-over
      DecisionEnded                                              the span is over

    Held  HoldEnded(went_on)  SentenceStarted*                   no word: no Woke, it goes on

``HoldEnded(went_on)`` follows ``Held`` with no ``Woke`` between, also after the ``Held`` of a
voided choice.

The first decision of a hold opens at the talk-over's first word, so it may still speak, and is
told what its people are saying or last said without a line of theirs yet. An ending that plays
something (``continued``, ``finished``, ``said_then_continued``, ``answered``) waits until no
person of the talk-over speaks. A person of the talk-over whose first partial, or whose changed
words, come while the ending waits voids it: ``Held`` follows with no ``HoldEnded``, nothing plays,
and the new hold at the same place goes on by itself when no word was said. A line that comes while
the ending waits voids nothing and reaches the next decision. ``HoldEnded(choice)`` reports when
the choice plays. An ending that plays nothing (``stopped``) applies at once. A talk-over that
starts after the ending, while its sentences play, holds them as any answer.

Discarded decisions. A decision is discarded, its turn closed and nothing of it played, when its
choice was told fewer words than were said, when its waiting choice is voided, or when it closes
before its choice: one told too few words closes once nobody of the talk-over speaks, unless a tool
of it has started, and at once when a call of it waits. The next one opens at the same place, with
no ``HoldEnded`` between, only once nobody of the talk-over speaks, and is told every line since.
So one unbroken talk-over costs at most two decisions, and a hold at most one, plus one for each
time all its talkers fell silent, plus one for each line with new words that came while none of
them spoke.

Tools. The handler of a hold decision's tool starts only once nobody of the talk-over speaks and
the decision was told every word of the talk-over's people; until then the call waits, and its
turn's ``maxDurationSeconds`` runs on. A call named beside a choice follows that choice alone: it
starts once the choice is carried out, also when a line came meanwhile, and never when the choice
is discarded. New words of the talk-over's people after a handler ran still discard a choice told
too few of them, and the next decision may call the tool again. A line of a person who never joined
the talk-over with a partial stops nothing and reaches the next decision as a line.

The order. At most one decision is in flight and one answer plays. A line that wakes meanwhile is
held, and once both are done exactly one decision follows. Without a talk-over the answer plays
uncut; with one, the next decision waits until the chosen ending has played, and the hold decision
opens over every undecided line and clears a pending wake. A decision that fails, opens unreadable
or opens nothing in a hold ends the hold as ``dropped``: the paused sound stops, the rest is
dropped and nothing more is said. ``DecisionFailed`` carries the stop's ``retry_after_s``; the turn
is read to its end in its own task while the answer plays, so ``maxDurationSeconds`` bounds the
writing, never the playing, and a spent budget never makes the loop retry on its own. The host
bounds its own ports.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from functools import partial
from typing import Final

from logline import unit_trace

from agents.agent_file import AgentDefinition, TurnRequest
from agents.backend import AgentBackend, TurnPerson, TurnStopped
from agents.floor import (
    Floor,
    HoldChoice,
    HoldStep,
    PlayOn,
    Stale,
    Start,
    ToldTalkOver,
    Wait,
    leaves_the_turn,
    replies,
)
from agents.member import HoldPlace, PartialSpeech, PlaceEntry, SpokenLanguage, hold_place
from agents.turn_events import ToolCallEvent
from agents.voice import (
    DecisionEnded,
    DecisionFailed,
    EchoDropped,
    HearingEvent,
    Held,
    HoldEnded,
    HoldEnding,
    PartialsChanged,
    ReplyUnreadable,
    SentenceRefused,
    SentenceStarted,
    StayedSilent,
    VoiceEvent,
    VoiceOut,
    VoiceRefused,
    WakeRule,
    Woke,
)
from agents.voice.conversation import Conversation
from agents.voice.echo import is_echo
from agents.voice.reply import (
    PROTOCOL_TEXT,
    SILENT_REPLY,
    ContinueSaying,
    HoldMarker,
    Marker,
    Reading,
    ReplyReader,
)

_RECORDED_ENDINGS: Final[dict[HoldEnding, str | None]] = {
    HoldEnding.CONTINUED: f"[{Marker.CONTINUE}]",
    HoldEnding.FINISHED: f"[{Marker.FINISH}]",
    HoldEnding.SAID_THEN_CONTINUED: None,
    HoldEnding.STOPPED: SILENT_REPLY,
    HoldEnding.ANSWERED: None,
    HoldEnding.DROPPED: None,
}
"""What a hold decision is recorded as when it started no sentence; a drop leaves its lines."""


async def run_voice_loop[Audio](
    agent: AgentDefinition,
    backend: AgentBackend,
    person: TurnPerson,
    hearing: AsyncIterator[HearingEvent],
    voice: VoiceOut[Audio],
    *,
    wakes: WakeRule,
    context: str,
    report: Callable[[VoiceEvent], None],
) -> None:
    """Hear a place's lines and partial speech and answer by voice until hearing ends.

    Every line enters one running conversation, but the agent's own spoken line and an echo: a
    spoken line that repeats the agent's latest answer (``voice.echo.is_echo``) is reported as
    ``EchoDropped`` and never asked of ``wakes``. An act line enters the conversation and is
    never asked of ``wakes`` either; it does not count for ``first_after_answer``. Any other
    line that is not the agent's own and that ``wakes`` accepts starts a decision; at most one
    is in flight and one answer plays, and a line that wakes meanwhile gets exactly one decision
    after it, over every line since the last one. A decision runs in the trace of the newest line
    that woke it (``PlaceEntry.traceparent``), a new trace when that line carries none. The system
    text is the agent's prompt, the protocol text and ``context``. A decision sends at most the
    agent's voice window of the conversation; only the newest line goes beyond it, alone and behind
    the window note once anything went. An agent without a voice section raises ``ValueError``
    before ``hearing`` is read. A sentence renders in the answered line's language.

    Each decision's turn is read to its end in its own task while its sentences play. They play
    in written order, and the next one renders while one plays, never more than one ahead. A
    ``VoiceRefused`` ends the answer: the turn is closed and the queued sentences dropped, a
    rendered one included; a render refused while the sentence before it plays is reported once
    that one has played. A ``TurnStopped`` is reported as ``DecisionFailed``, and the sentences
    already queued play out. A decision that played nothing and was not silent leaves its lines
    undecided until a line wakes the agent again.

    While an answer is written or plays, the first partial of one who started speaking during it
    holds the answer (``Held``) and pauses the sound. A choice then ends the hold (``HoldEnded``),
    else the rest drops; a talk-over with no word ends by itself (``WENT_ON``). A hold decision's
    tools start once nobody of the talk-over speaks and it was told every word of the talk-over's
    people, or once its choice is carried out. A line of one who never joined with a partial stops
    nothing and is told as a line. A tool may run again: make it safe to repeat, or enter it as an
    ``act`` line. Each decision a waking line started ends with one ``DecisionEnded``.

    When hearing ends, the loop closes the turn, stops the sound and returns. Any other error
    of a port or the backend, and a ``seq`` not above the last, closes the turn, stops the
    sound and is raised inside an ``ExceptionGroup``. On the host's cancel nothing more is
    reported, and none of these ends a decision with ``DecisionEnded``. A port that never returns,
    ``pause`` included, holds the answer while hearing goes on.
    """
    if agent.voice_window_bytes is None:
        raise ValueError(f"agent {agent.name}: the voice loop needs a voice section")
    conversation = Conversation(agent.voice_window_bytes)
    async with asyncio.TaskGroup() as group:
        loop = _VoiceLoop(
            agent, backend, person, conversation, voice, wakes, context, report, group
        )
        answering = group.create_task(loop.answer_when_woken())
        async for event in hearing:
            loop.hear(event)
        answering.cancel()


@dataclass
class _Answer:
    """What one decision played and how its reply read.

    A hold splits it into segments: the first is the waking decision's, each later one a hold
    decision's, which starts at ``mark`` sentences started and is recorded on its own.
    """

    floor: Floor[str]
    played: list[str] = field(default_factory=list[str])
    openings: list[StayedSilent | ReplyUnreadable] = field(
        default_factory=list[StayedSilent | ReplyUnreadable]
    )
    ended_short: bool = False
    sound_refused: bool = False
    mark: int = 0
    held: bool = False
    marker: str | None = None

    def started(self) -> list[str]:
        """Every sentence that started playing and was not refused, the one playing included."""
        playing = self.floor.playing
        return self.played if playing is None else [*self.played, playing]

    def segment(self) -> list[str]:
        """The sentences that started since the last hold decision opened."""
        return self.started()[self.mark :]

    def begin_hold_segment(self) -> None:
        self.mark = len(self.started())
        self.held = True
        self.marker = None

    def drop_cancelled_paused(self) -> None:
        """A cancelled paused sentence no longer counts as started, so ``mark`` moves down."""
        self.mark = min(self.mark, len(self.started()))

    def recorded_at_pause(self) -> str | None:
        """What the segment is recorded as when a hold closes it, or ``None`` for undecided."""
        if self.segment():
            return " ".join(self.segment())
        return self.marker if self.held else None

    def recorded(self) -> str | None:
        """What the conversation records, or ``None`` when the lines stay undecided."""
        if self.held:
            return self.recorded_at_pause()
        if self.played:
            return " ".join(self.played)
        silent = self.openings and all(isinstance(read, StayedSilent) for read in self.openings)
        return SILENT_REPLY if silent and not self.ended_short else None


@dataclass
class _Stage:
    """One turn being read: whether its reading has ended, and its choice.

    ``ending`` is the hold decision's choice, or ``None`` for a failed or unreadable one;
    ``carried_out`` is set once the floor took the choice. A hold decision was told ``told_changes``
    worded changes; ``tool_waits`` while a call of it has not started its handler and
    ``tool_started`` once one has.
    """

    holding: bool
    language: SpokenLanguage | None
    told_changes: int = 0
    reading_ended: bool = False
    carried_out: bool = False
    tool_waits: bool = False
    tool_started: bool = False
    ending: asyncio.Future[HoldChoice | None] = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )
    reading: asyncio.Task[None] = field(init=False)

    def decide(self, choice: HoldChoice | None) -> None:
        """A hold decision's first opening or sentence ends the hold; later ones change nothing."""
        if self.holding and not self.ending.done():
            self.ending.set_result(choice)


def _choice_of(
    opening: StayedSilent | ReplyUnreadable | HoldMarker | ContinueSaying,
) -> HoldChoice | None:
    """The choice a round's opening is, ``None`` for one that is unreadable."""
    if opening is Marker.CONTINUE:
        return HoldEnding.CONTINUED
    if opening is Marker.FINISH:
        return HoldEnding.FINISHED
    if isinstance(opening, ContinueSaying):
        return HoldEnding.SAID_THEN_CONTINUED
    return HoldEnding.STOPPED if isinstance(opening, StayedSilent) else None


def _endings_of(decided: HoldChoice | None) -> tuple[HoldEnding, HoldChoice]:
    """What the loop reports and what the floor takes for a decision's choice: a failed or
    unreadable decision is reported as dropped and stops the answer."""
    if decided is None:
        return HoldEnding.DROPPED, HoldEnding.STOPPED
    return decided, decided


type _Decided = tuple[_Stage, HoldEnding, HoldChoice, tuple[HoldStep[str], ...]]
"""A kept hold decision: its stage, what it is reported as, the floor's choice and the steps."""


class _VoiceLoop[Audio]:
    def __init__(
        self,
        agent: AgentDefinition,
        backend: AgentBackend,
        person: TurnPerson,
        conversation: Conversation,
        voice: VoiceOut[Audio],
        wakes: WakeRule,
        context: str,
        report: Callable[[VoiceEvent], None],
        group: asyncio.TaskGroup,
    ) -> None:
        self._agent = agent
        self._backend = backend
        self._person = person
        self._voice = voice
        self._wakes = wakes
        self._report = report
        self._group = group
        self._appended_system = "\n\n".join(part for part in (PROTOCOL_TEXT, context) if part)
        self._conversation = conversation
        self._woken = asyncio.Event()
        self._waking_traceparent: str | None = None
        self._first_after_answer = False
        self._floor = Floor[str]()
        self._answer = _Answer(self._floor)
        self._last_played: list[str] = []
        self._stopping: asyncio.Task[HoldPlace] | None = None
        self._go = asyncio.Event()
        self._go.set()
        self._moved = asyncio.Event()
        self._stages: list[_Stage] = []
        self._choice_decided: asyncio.Future[tuple[HoldStep[str], ...] | None] | None = None

    def hear(self, event: HearingEvent) -> None:
        if isinstance(event, PartialsChanged):
            self._hear_partials(event.speech)
        else:
            self._hear_line(event)
        self._signal()

    def _signal(self) -> None:
        moved, self._moved = self._moved, asyncio.Event()
        moved.set()

    async def _until(self, holds: Callable[[], bool]) -> None:
        while not holds():
            await self._moved.wait()

    def _settle_the_choice(self) -> None:
        """Give the decision that waits its choice's steps in the step of the event that let the
        choice play, or ``None`` once the event voided it: a later event of the same step, such as
        a fresh voice's first partial, then finds the floor with the choice taken."""
        if self._choice_decided is None:
            return
        if self._floor.choice_may_play:
            steps = self._floor.play_choice()
        elif not self._floor.choice_waits:
            steps = None
        else:
            return
        self._choice_decided.set_result(steps)
        self._choice_decided = None

    def _hear_partials(self, speech: tuple[PartialSpeech, ...]) -> None:
        voids_a_choice = self._floor.choice_waits
        arises = self._floor.hear_partials(speech)
        self._settle_the_choice()
        if not arises:
            return
        self._go.clear()
        if voids_a_choice:
            self._report(Held())  # the sound already stopped, so nothing is paused again
        else:
            self._held_now()

    def _held_now(self) -> None:
        """Report the hold and start stopping the sentence playing, if one is."""
        self._report(Held())
        if (sentence := self._floor.playing) is not None:
            # Eager, so `pause` is entered while this sentence's `play` has not returned.
            self._stopping = self._group.create_task(self._stop_sound(sentence), eager_start=True)

    async def _stop_sound(self, sentence: str) -> HoldPlace:
        """Stop the sound of ``sentence``; the place of the hold, from what every listener heard."""
        return hold_place(sentence, await self._voice.pause())

    async def _where_the_sound_stopped(self) -> HoldPlace:
        """The latest place the sound stopped at, once the pause in flight has returned."""
        if self._stopping is not None:
            self._floor.sound_stopped_at(await self._stopping)
            self._stopping = None
        return self._floor.place

    async def _stop_stopping(self) -> None:
        if self._stopping is not None:
            self._stopping.cancel()
            await asyncio.wait({self._stopping})
            self._stopping = None

    def _hear_line(self, line: PlaceEntry) -> None:
        # A line comes before the change that drops its utterance's partial: it ends the utterance.
        told_already = line.said_by_a_person and self._floor.hear_finished(
            line.name, line.text, ends_utterance=True
        )
        if is_echo(line, self._latest_answer()):
            self._conversation.skip(line)
            self._report(EchoDropped(line.text))
            return
        self._conversation.hear(line)
        if not line.said_by_a_person or told_already:
            return
        first_after_answer, self._first_after_answer = self._first_after_answer, False
        if self._wakes(line, first_after_answer=first_after_answer):
            self._waking_traceparent = line.traceparent
            self._woken.set()

    def _latest_answer(self) -> list[str]:
        """What the most recent decision that played at least one sentence has started.

        During a hold it is what the hold decision has started, and until it starts one, what the
        held answer started.
        """
        return self._answer.segment() or self._answer.started() or self._last_played

    async def answer_when_woken(self) -> None:
        while True:
            await self._woken.wait()
            self._woken.clear()
            self._first_after_answer = False
            with unit_trace(self._waking_traceparent):
                played = await self._decide()
            self._first_after_answer = played

    async def _decide(self) -> bool:
        """Run one decision to its end, its holds included; whether it played a sentence."""
        self._report(Woke())
        self._floor.answer_begins()
        answer = self._answer = _Answer(self._floor)
        self._stages = []
        try:
            await self._speak(self._start_stage())
            self._finish_answer()
            if not answer.sound_refused:  # a refused sound closes the turns, as a cancel does
                await asyncio.wait(self._readings())
        finally:
            self._finish_answer()
            await self._stop_stopping()
            readings = self._readings()
            for reading in readings:
                reading.cancel()
            await asyncio.wait(readings)
        self._conversation.close_decision(answer.recorded())
        if answer.played:
            self._last_played = answer.played
        self._report(DecisionEnded())
        return bool(answer.played)

    def _readings(self) -> list[asyncio.Task[None]]:
        """Every turn of the answer so far, a hold decision's still being written included."""
        return [stage.reading for stage in self._stages]

    def _finish_answer(self) -> None:
        self._go.set()
        self._floor.answer_ends()

    def _start_stage(self, *, holding: bool = False, told_changes: int = 0) -> _Stage:
        messages = self._conversation.open_decision()
        request = self._agent.request(messages, appended_system=self._appended_system)
        stage = _Stage(holding, self._conversation.answered_language(), told_changes)
        stage.reading = self._group.create_task(self._read(request, stage))
        self._stages.append(stage)
        return stage

    def _start_play(self, stage: _Stage) -> asyncio.Task[None]:
        play = self._group.create_task(self._play(stage))
        play.add_done_callback(lambda _: self._signal())
        return play

    async def _speak(self, stage: _Stage) -> None:
        """Play the stage's sentences; a talk-over holds them until a decision ends the hold."""
        play: asyncio.Task[None] | None = self._start_play(stage)
        try:
            while play is not None:
                await self._until(partial(self._held_or_done, play))
                if not self._floor.holding:
                    return await play
                held = await self._hold(stage, play)
                stage, play = held if held is not None else (stage, None)
        finally:
            if play is not None:
                await self._stop(play)

    def _held_or_done(self, play: asyncio.Task[None]) -> bool:
        return self._floor.holding or play.done()

    async def _stop(self, task: asyncio.Task[None]) -> None:
        """Cancel the task and wait until it has ended."""
        task.cancel()
        await asyncio.wait({task})

    async def _hold(
        self, stage: _Stage, play: asyncio.Task[None]
    ) -> tuple[_Stage, asyncio.Task[None]] | None:
        """Hold the answer until a decision, or the talk-over's end without a word, ends the hold;
        what goes on, or ``None`` if nothing.

        The first decision opens at the first word, while the talk-over may still speak. After a
        discarded one the next opens only once nobody of the talk-over speaks."""
        discarded = False
        while True:
            place = await self._where_the_sound_stopped()
            await self._until(lambda: not self._floor.wordless or self._floor.may_go_on)
            if self._floor.wordless:
                return await self._go_on(stage, play)
            await asyncio.wait(self._readings())
            if discarded:
                await self._until(lambda: not self._floor.talk_over_speaks)
            decided = await self._decide_the_hold(place)
            if decided is not None:
                return await self._end_with_the_choice(decided, stage, play)
            discarded = True

    async def _end_with_the_choice(
        self, decided: _Decided, stage: _Stage, play: asyncio.Task[None]
    ) -> tuple[_Stage, asyncio.Task[None]] | None:
        """End the hold as its decision chose; what goes on, or ``None`` if nothing."""
        decision, reported, choice, steps = decided
        self._report(HoldEnded(reported))
        self._answer.marker = _RECORDED_ENDINGS[reported]
        decision.carried_out = True
        self._signal()
        self._reply_over(decision)
        if not await self._carry_out(steps, play):
            return None
        if leaves_the_turn(choice):
            await self._stop(play)  # also when no sentence is held
            self._answer.drop_cancelled_paused()
        if choice is HoldEnding.STOPPED:
            self._finish_answer()
            return None
        if replies(choice):
            return self._carry_on(decision, None)
        return self._carry_on(stage, play)

    async def _decide_the_hold(self, place: HoldPlace) -> _Decided | None:
        """Open one decision on the hold and wait for its choice to play: the decision, what it
        is reported as, the floor's choice and the steps, or ``None`` when it is discarded, so its
        turn is closed and nothing played: it closes before its choice (``_closes_early``), its
        choice was told too few words or a voice that went on voided it."""
        told = self._floor.decision_opens()
        decision = self._open_hold(place, told)
        await self._until(lambda: decision.ending.done() or self._closes_early(decision))
        if decision.ending.done():
            decided = decision.ending.result()
            reported, choice = _endings_of(decided)
            steps = self._floor.end_hold(
                choice, told_changes=None if decided is None else decision.told_changes
            )
            if steps == (Wait(),):
                steps = await self._the_choice_plays()
            if steps is not None and not isinstance(steps, Stale):
                return decision, reported, choice, steps
        await self._stop(decision.reading)
        return None

    def _is_outdated(self, stage: _Stage) -> bool:
        """The talk-over said words the hold decision was not told."""
        return self._floor.worded_changes > stage.told_changes

    def _closes_early(self, stage: _Stage) -> bool:
        """A decision without a choice yet that was told too few words closes at a tool call that
        waits, and else once nobody of the talk-over speaks, unless a tool of it has started."""
        return self._is_outdated(stage) and (
            stage.tool_waits or not (stage.tool_started or self._floor.talk_over_speaks)
        )

    def _tool_may_start(self, stage: _Stage) -> bool:
        """A call beside a choice follows that choice; one before it waits until nobody of the
        talk-over speaks and the decision was told every word."""
        if stage.ending.done():
            return stage.carried_out
        return not (self._floor.talk_over_speaks or self._is_outdated(stage))

    async def _until_the_tool_may_start(self, stage: _Stage) -> None:
        """Hold back the pull that runs a hold decision's tool handler."""
        stage.tool_waits = True
        self._signal()
        await self._until(partial(self._tool_may_start, stage))
        stage.tool_waits = False
        stage.tool_started = True

    async def _the_choice_plays(self) -> tuple[HoldStep[str], ...] | None:
        """The steps of the waiting choice, taken when hearing let it play; ``None`` when a voice
        that went on voided it."""
        self._choice_decided = asyncio.get_running_loop().create_future()
        try:
            return await self._choice_decided
        finally:
            self._choice_decided = None

    def _open_hold(self, place: HoldPlace, told: ToldTalkOver) -> _Stage:
        """Open a decision on a talk-over over the held answer, the lines heard and what the
        talk-over's people are saying or last said without a line of theirs yet."""
        self._report(Woke())
        answer = self._answer
        self._conversation.close_decision(answer.recorded_at_pause())
        answer.begin_hold_segment()
        self._conversation.note_hold(place, self._floor.waiting, told.speech)
        self._woken.clear()
        return self._start_stage(holding=True, told_changes=told.changes)

    def _reply_over(self, stage: _Stage) -> None:
        """A decision's reply was read to its end and its choice is carried out: the sentences
        that waited, if the floor put them behind it, follow it."""
        if stage.carried_out and stage.reading_ended:
            self._floor.reply_ended()

    async def _carry_out(self, steps: tuple[HoldStep[str], ...], play: asyncio.Task[None]) -> bool:
        """Carry out an ending's steps in order; ``False`` once the host refused the resume and
        the answer is over. A ``Drop`` needs nothing here: the held turn is stopped once, after
        the steps."""
        for step in steps:
            if isinstance(step, PlayOn) and not await self._resumed(play, step.sentence):
                return False
        return True

    async def _go_on(
        self, stage: _Stage, play: asyncio.Task[None]
    ) -> tuple[_Stage, asyncio.Task[None]] | None:
        """End a hold whose talk-over held no word by itself, as ``[continue]`` would; no decision
        is open, so the next one is told the agent went on."""
        self._report(HoldEnded(HoldEnding.WENT_ON))
        self._conversation.note_went_on()
        if not await self._carry_out(self._floor.go_on(), play):
            return None
        return self._carry_on(stage, play)

    def _carry_on(
        self, stage: _Stage, play: asyncio.Task[None] | None
    ) -> tuple[_Stage, asyncio.Task[None]]:
        """Play the stage's sentences on, starting its play when none runs, and hold the answer
        again if a talk-over stands, else release it."""
        play = play or self._start_play(stage)
        if self._floor.answer_goes_on():
            self._held_now()
        else:
            self._go.set()
        return stage, play

    async def _resumed(self, play: asyncio.Task[None], sentence: str) -> bool:
        """Resume the paused sound; ``False`` once the host refused and the answer is over."""
        try:
            await self._voice.resume()
        except VoiceRefused:
            await self._stop(play)
            self._answer.ended_short = True
            self._answer.sound_refused = True
            self._report(SentenceRefused(sentence))
            self._finish_answer()
            return False
        return True

    async def _read(self, request: TurnRequest, stage: _Stage) -> None:
        reader = ReplyReader(holding=stage.holding)
        try:
            async with contextlib.aclosing(self._backend.run(request, self._person)) as events:
                async for event in events:
                    self._take(reader.read(event), stage)
                    if stage.holding and isinstance(event, ToolCallEvent):
                        await self._until_the_tool_may_start(stage)
        except TurnStopped as stopped:
            self._answer.ended_short = True
            self._report(
                DecisionFailed(
                    stopped.kind,
                    stopped.code,
                    stopped.detail,
                    retry_after_s=stopped.retry_after_s,
                )
            )
        self._take(reader.ended(), stage)
        stage.reading_ended = True
        self._reply_over(stage)
        stage.decide(None)
        self._signal()

    def _take(self, reading: Reading, stage: _Stage) -> None:
        opening = reading.opening
        if opening is not None:
            if isinstance(opening, StayedSilent | ReplyUnreadable):
                if not stage.holding:
                    self._answer.openings.append(opening)
                self._report(opening)
            stage.decide(_choice_of(opening))
            self._signal()
        if not reading.sentences:
            return
        stage.decide(HoldEnding.ANSWERED)
        for sentence in reading.sentences:
            self._floor.enter(sentence, reply=stage.holding)
        self._signal()

    async def _play(self, stage: _Stage) -> None:
        """Play the sentences in written order; the next one renders while one plays."""
        ahead = self._group.create_task(self._render_next(stage))
        try:
            while (self._floor.waiting or not stage.reading_ended) and (
                rendered := await ahead
            ) is not None:
                if (start := await self._started()) is None:
                    return
                if isinstance(rendered, SentenceRefused):
                    self._floor.sentence_ended()
                    refused = rendered
                else:
                    ahead = self._group.create_task(self._render_next(stage))
                    refused = await self._play_one(start, rendered[1])
                if refused is not None:
                    self._answer.ended_short = True
                    self._answer.sound_refused = True
                    self._report(refused)
                    return
        finally:
            ahead.cancel()
            await asyncio.wait({ahead})

    async def _started(self) -> Start[str] | None:
        """The sentence that starts once no hold stands, or ``None`` when none waits."""
        while isinstance(step := self._floor.next_start(), Wait):
            # A set event wakes its waiter even when it is cleared again before the waiter runs.
            await self._go.wait()
        return step

    async def _render_next(self, stage: _Stage) -> tuple[str, Audio] | SentenceRefused | None:
        """The head of the waiting sentences and its sound, the refusal of its render, or ``None``
        at the end."""
        await self._until(lambda: bool(self._floor.waiting) or stage.reading_ended)
        if not (waiting := self._floor.waiting):
            return None
        sentence = waiting[0]
        try:
            return sentence, await self._voice.render(sentence, language=stage.language)
        except VoiceRefused:
            return SentenceRefused(sentence)

    async def _play_one(self, start: Start[str], audio: Audio) -> SentenceRefused | None:
        """Play one rendered sentence; the refusal of its play, or ``None`` once it ended."""
        sentence = start.sentence
        self._report(SentenceStarted(sentence))
        try:
            await self._voice.play(audio)
        except VoiceRefused:
            return SentenceRefused(sentence)
        finally:
            self._floor.sentence_ended()
        self._answer.played.append(sentence)
        return None
