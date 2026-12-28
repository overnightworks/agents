"""The records of speaking and of being held, written once.

An app and an agent's runner say these to each other about a member: the arguments of speaking,
stopping and continuing in a place, what speaking and stopping answer (a sentence voiced, or
written as a line when the voice failed) and what each refuses, and what the window says when
people talk over the member (``TalkedOver``), when the member is held by it (``Interrupted``),
whether the member's voice at the place has failed (``VoiceState``) and whether another member
keeps the place (``PlaceFloor``); a hold says where it stopped the member in a ``HoldPlace``, and a
hold the app ended by itself is a ``WentOn``.
``speak`` also refuses ``not_active`` when the member left, was removed or is paused, which a
queued ``speak`` that an end or a pause drops answers too, ``too_long`` when the sentence is
longer than the app speaks at once, and ``taken`` while another member keeps the place.
``words_of`` is the one notion of a word, and ``has_words`` its test. An app that plays the
member's sound asks ``stop_times`` when a hold arises where the held sentence stops and from when it
plays to its end, and ``code_points_heard`` how far a sentence that stopped was heard, both over a
``SentenceTiming``. ``agents.member`` re-exports the records and these functions. This module is
base, so a runner parses all of it without the ``mcp-server`` extra.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from itertools import groupby
from typing import Annotated, Self

from pydantic import Field, StringConstraints, model_validator

from agents.figure_vocabulary import FigureMood
from agents.member_party import Parties, Party, refuse_unsound_parties
from agents.member_place import PlaceRef
from agents.turn import MarkerTrue, NonEmptyUnicodeText, StrictModel, UnicodeText, is_false, is_none

__all__ = [
    "ChangeCount",
    "ContinueSpeakingArguments",
    "ContinueSpeakingRefusal",
    "ContinueSpeakingRefused",
    "ContinuedSpeaking",
    "DroppedSpeaking",
    "HoldPlace",
    "HoldPoint",
    "Interrupted",
    "PartialSpeech",
    "PlaceFloor",
    "SentenceTiming",
    "SpeakAnswer",
    "SpeakArguments",
    "SpeakRefusal",
    "SpeakRefused",
    "Spoken",
    "SpokenLanguage",
    "StopSpeakingArguments",
    "StopSpeakingRefusal",
    "StopSpeakingRefused",
    "StopTimes",
    "StoppedSpeaking",
    "TalkedOver",
    "VoiceState",
    "VoiceStyle",
    "WentOn",
    "WordEnd",
    "Written",
    "code_points_heard",
    "has_words",
    "hold_place",
    "require_the_hold_the_sentence_answers",
    "stop_times",
    "words_of",
]


def words_of(text: str) -> tuple[str, ...]:
    """The words of the text in lower case: its runs of characters that are a letter or a digit
    (``str.isalpha`` or ``str.isdigit``).

    A digit is what ``str.isdigit`` accepts, so a superscript such as "²" counts too, which errs
    toward a decision. Punctuation, an emoji, a fraction such as "½" and a Roman numeral sign such
    as "Ⅷ" (number characters, neither letter nor digit) hold no word.
    """
    runs = groupby(text, lambda character: character.isalpha() or character.isdigit())
    return tuple("".join(run).casefold() for is_word, run in runs if is_word)


def has_words(text: str) -> bool:
    """Whether the text holds a word (``words_of``). It is the one test of whether a talk-over
    held a word, for the wire and the voice loop alike."""
    return bool(words_of(text))


VoiceStyle = NonEmptyUnicodeText
"""How a sentence should sound: free text, such as ``louder and angrier``. The text is passed
through unchanged; the app neither bounds nor checks it, and its speech service owns the bound
and the check."""

SpokenLanguage = Annotated[str, StringConstraints(pattern=r"^[a-z]{2}$")]
"""The language of a spoken sentence: a lowercase ISO 639-1 code of two letters, such as ``de`` or
``en``. The record checks the form only; whether the app's voice speaks the language is the app's
decision."""


ChangeCount = Annotated[int, Field(ge=1)]
"""A count of worded changes: how many of the hold's ``worded_changes`` a decision was told."""


def require_the_hold_the_sentence_answers(
    *, interrupted: str | None, keeps_queue: bool, told_changes: int | None
) -> None:
    """Raises ``ValueError`` when ``keeps_queue`` or ``told_changes`` is set without the hold the
    sentence answers."""
    if interrupted is None:
        if keeps_queue:
            raise ValueError("keeps_queue needs the hold the sentence answers")
        if told_changes is not None:
            raise ValueError("told_changes needs the hold the sentence answers")


class SpeakArguments(StrictModel):
    """The arguments of ``speak``: the place and one sentence, whose length the app bounds, and
    optionally the ``language`` of that sentence, the ``style`` it should sound in, which the app
    passes on unchanged, and the ``mood`` the agent's figure shows while it speaks; an absent one
    means the app's own default, and an app that draws no figure ignores the ``mood``.
    ``interrupted`` names the hold (the window's ``interrupted``) the sentence answers instead of
    the held rest; without it, a held member refuses the sentence. ``keeps_queue``, valid only with
    ``interrupted``, makes the sentence a short own line: it takes the head of the queue and the
    queued sentences stay behind it, none of them answering ``stopped``; absent while false, the
    sentence replaces the queue. An app that does not declare it leaves the queue to ``stopped``.
    ``told_changes``, valid only with ``interrupted``, is the hold's ``worded_changes`` the
    runner's decision was told; absent, the app does not check it."""

    place: PlaceRef
    text: NonEmptyUnicodeText
    language: SpokenLanguage | None = Field(default=None, exclude_if=is_none)
    style: VoiceStyle | None = Field(default=None, exclude_if=is_none)
    mood: Annotated[FigureMood, Field(strict=False)] | None = Field(
        default=None, exclude_if=is_none
    )
    interrupted: NonEmptyUnicodeText | None = Field(default=None, exclude_if=is_none)
    keeps_queue: bool = Field(default=False, exclude_if=is_false)
    told_changes: ChangeCount | None = Field(default=None, exclude_if=is_none)

    @model_validator(mode="after")
    def _keep_the_queue_and_the_count_only_of_a_named_hold(self) -> Self:
        require_the_hold_the_sentence_answers(
            interrupted=self.interrupted,
            keeps_queue=self.keeps_queue,
            told_changes=self.told_changes,
        )
        return self


class Spoken(StrictModel):
    """What ``speak`` answers, as JSON and without ``is_error``, when the sentence starts to play;
    the field is exactly the JSON ``true``. It carries no length: the sentence's end reaches the
    member as its own line in the window, or, when not every seat heard a word of it, through the
    hold's place or the stop's answer."""

    spoken: MarkerTrue


class Written(StrictModel):
    """What ``speak`` answers, as JSON and without ``is_error``, when the app could not voice the
    sentence for a failure of its voice and posted it at the place as the member's written line
    instead; the field is exactly the JSON ``true``."""

    written: MarkerTrue


SpeakAnswer = Spoken | Written
"""What a ``speak`` that is not refused answers: the sentence started to play, or it was written."""


class SpeakRefusal(StrEnum):
    """Why the app does not speak a sentence: ``language_unavailable`` when the app's voice does
    not speak the language the sentence names, ``style_unavailable`` for every refusal of the
    ``style`` by the voice (it takes none, it is too long or it is not supported), ``stopped``
    for a queued sentence that a ``stop_speaking``, a ``speak`` naming the hold or another member's
    ``speak`` that ended the hold dropped,
    ``held`` when the member is held and the sentence names no hold, ``not_interrupted`` when the
    sentence names a hold that does not stand or its waiting choice was voided or replaced,
    ``stale`` when the sentence's ``told_changes`` is below the ``worded_changes`` the app
    counted, ``taken`` while another member at the place speaks, is stopping or is held and keeps
    the place, and ``unavailable`` when the app neither voices nor writes the sentence now: a
    social reason, a limit of its own or a failed voice at a place without a chat. ``held``,
    ``stale`` and ``taken`` change nothing and answer at once, as does ``not_interrupted`` for a
    hold that does not stand; a named sentence can also be refused ``stale`` or
    ``not_interrupted`` when it plays.
    No refusal is ever turned into a written line."""

    NOT_ACTIVE = "not_active"
    TOO_LONG = "too_long"
    LANGUAGE_UNAVAILABLE = "language_unavailable"
    STYLE_UNAVAILABLE = "style_unavailable"
    STOPPED = "stopped"
    HELD = "held"
    NOT_INTERRUPTED = "not_interrupted"
    STALE = "stale"
    UNAVAILABLE = "unavailable"
    TAKEN = "taken"


class SpeakRefused(StrictModel):
    """What ``speak`` answers on a refusal, as JSON in an ``is_error`` result."""

    refused: Annotated[SpeakRefusal, Field(strict=False)]


class StopSpeakingArguments(StrictModel):
    """The arguments of ``stop_speaking``: the place whose sentence and queue of the member are
    cut, and optionally ``interrupted``, the hold (the window's ``interrupted``) the stop ends; one
    that does not stand is refused. ``told_changes`` is the hold's ``worded_changes`` the
    runner's decision was told; absent, the app does not check it."""

    place: PlaceRef
    interrupted: NonEmptyUnicodeText | None = Field(default=None, exclude_if=is_none)
    told_changes: ChangeCount | None = Field(default=None, exclude_if=is_none)


class StoppedSpeaking(StrictModel):
    """What ``stop_speaking`` answers when a cut line entered, as JSON: the text of the cut
    sentence's line, the heard part when the app knows it, else the whole sentence."""

    cut: NonEmptyUnicodeText


class DroppedSpeaking(StrictModel):
    """What ``stop_speaking`` answers, as JSON, when no cut line entered: it dropped a held
    sentence that had not started or that not every seat heard a word of, or a playing one cut
    before that, or the queue; the field is exactly the JSON ``true``."""

    dropped: MarkerTrue


class StopSpeakingRefusal(StrEnum):
    """Why the app does not stop: ``not_active`` when the member left, was removed or is paused;
    ``nothing_playing`` when the member is silent, so nothing was cut or dropped;
    ``not_interrupted`` when ``interrupted`` names a hold that does not stand; ``stale`` when
    ``told_changes`` is below the ``worded_changes`` the app counted."""

    NOT_ACTIVE = "not_active"
    NOTHING_PLAYING = "nothing_playing"
    NOT_INTERRUPTED = "not_interrupted"
    STALE = "stale"


class StopSpeakingRefused(StrictModel):
    """What ``stop_speaking`` answers on a refusal, as JSON in an ``is_error`` result."""

    refused: Annotated[StopSpeakingRefusal, Field(strict=False)]


class ContinueSpeakingArguments(StrictModel):
    """The arguments of ``continue_speaking``: the place and the hold (the window's ``interrupted``)
    whose held sentence goes on. With ``finish``, only the held sentence's rest plays and the queue
    is dropped, each dropped ``speak`` answering ``stopped``; absent while false, the queue plays
    too. ``told_changes`` is the hold's ``worded_changes`` the runner's decision was told;
    absent, the app does not check it."""

    place: PlaceRef
    interrupted: NonEmptyUnicodeText
    finish: bool = Field(default=False, exclude_if=is_false)
    told_changes: ChangeCount | None = Field(default=None, exclude_if=is_none)


class ContinuedSpeaking(StrictModel):
    """What ``continue_speaking`` answers on success, as JSON, when the held sentence's rest plays
    on, faded back in, then the queue unless the call finished: the answer comes when it plays,
    which waits until no person of the hold's talk-over speaks; the field is exactly the JSON
    ``true``."""

    continued: MarkerTrue


class ContinueSpeakingRefusal(StrEnum):
    """Why the app does not continue: ``not_active`` when the member left, was removed or is
    paused; ``not_interrupted`` when ``interrupted`` names a hold that does not stand, or a
    waiting call that a later choice, a stop or a voice that went on voided; ``stale`` when
    ``told_changes`` is below the ``worded_changes`` the app counted."""

    NOT_ACTIVE = "not_active"
    NOT_INTERRUPTED = "not_interrupted"
    STALE = "stale"


class ContinueSpeakingRefused(StrictModel):
    """What ``continue_speaking`` answers on a refusal, as JSON in an ``is_error`` result."""

    refused: Annotated[ContinueSpeakingRefusal, Field(strict=False)]


class PartialSpeech(StrictModel):
    """What one person has said so far in an utterance that is not finished; provisional, never a
    line. ``text`` is empty while the person has started and said no words yet. ``by``, ``audience``
    and ``present`` are the party fields of a line, given all three or none; ``present`` is the
    one its line would carry if it entered now, so a party that comes while the turn stands is
    never added."""

    name: NonEmptyUnicodeText
    text: UnicodeText
    by: Party | None = Field(default=None, exclude_if=is_none)
    audience: Parties | None = Field(default=None, exclude_if=is_none)
    present: Parties | None = Field(default=None, exclude_if=is_none)

    @model_validator(mode="after")
    def _its_parties_come_all_three_or_none(self) -> Self:
        stamp = (self.by, self.audience, self.present)
        if any(part is None for part in stamp) and any(part is not None for part in stamp):
            raise ValueError("by, audience and present come all three or none")
        refuse_unsound_parties(by=self.by, audience=self.audience, present=self.present)
        return self


class TalkedOver(StrictModel):
    """People talk over the member. ``id`` is the app's, never repeats within the window's
    ``generation`` and stays fixed from the record's appearance to its removal, so a runner takes
    one decision per ``id``; a second person who starts speaking adds a ``PartialSpeech`` under
    the same ``id``. ``playing`` says some sentence of the member plays at the place now. ``speech``
    lists the people in the order they started speaking.

    The record arises once a person's voice has lasted the bound the app sets (about 0.4 s) while
    the member is speaking, stopping or held; a shorter voice creates none and reaches the member
    only as its line, and while the member is silent none arises. A person's partial goes with that
    person's turn, with or without a finished line after it, and the record goes with its last
    partial; the window dumps without the key when nobody talks over the member. ``playing`` stays
    true while the member is stopping and is false while it is held."""

    id: NonEmptyUnicodeText
    playing: bool
    speech: tuple[PartialSpeech, ...] = Field(min_length=1)


class HoldPoint(StrEnum):
    """Where a hold stopped the member: ``in_sentence``, before the end of a sentence that answered
    ``Spoken``, or ``between_sentences``, when no such sentence was playing or the playing one
    played to its end. A sentence still rendering counts as waiting."""

    IN_SENTENCE = "in_sentence"
    BETWEEN_SENTENCES = "between_sentences"


class HoldPlace(StrictModel):
    """Where a hold stopped the member.

    ``in_sentence`` requires the ``sentence`` the hold stopped before its end, and says with
    ``heard_to`` how far every seat heard it: ``0 <= heard_to < len(sentence)`` in code points,
    where 0 means not every seat heard a word; absent, the app cannot tell. ``between_sentences``
    carries neither field. That ``heard_to`` falls on a word's end is the app's duty."""

    at: Annotated[HoldPoint, Field(strict=False)]
    sentence: NonEmptyUnicodeText | None = Field(default=None, exclude_if=is_none)
    heard_to: Annotated[int, Field(ge=0)] | None = Field(default=None, exclude_if=is_none)

    @model_validator(mode="after")
    def _keep_the_invariants_of_the_point(self) -> Self:
        if self.at is HoldPoint.BETWEEN_SENTENCES:
            if self.sentence is not None or self.heard_to is not None:
                raise ValueError("between_sentences carries no sentence and no heard_to")
        elif self.sentence is None:
            raise ValueError("in_sentence needs the sentence the hold stopped")
        elif self.heard_to is not None and self.heard_to >= len(self.sentence):
            raise ValueError("heard_to must stay below the sentence's length in code points")
        return self


def hold_place(sentence: str | None, heard_to: int | None) -> HoldPlace:
    """The place of a hold that found ``sentence`` playing, ``None`` when none was, and of which
    every seat heard ``heard_to`` code points, ``None`` when the app cannot tell.

    No sentence, or one heard to its end, gives ``between_sentences``; any other gives
    ``in_sentence``. A ``heard_to`` outside the sentence, or any ``heard_to`` without one, raises
    ``ValueError``.
    """
    if sentence is None:
        return HoldPlace(at=HoldPoint.BETWEEN_SENTENCES, heard_to=heard_to)
    if heard_to == len(sentence):
        return HoldPlace(at=HoldPoint.BETWEEN_SENTENCES)
    return HoldPlace(at=HoldPoint.IN_SENTENCE, sentence=sentence, heard_to=heard_to)


@dataclass(frozen=True)
class WordEnd:
    """Where one word of a sentence ends: after ``end_char`` code points of its text and ``end_ms``
    milliseconds from the sound's first sample."""

    end_char: int
    end_ms: int


@dataclass(frozen=True)
class SentenceTiming:
    """What an app knows by now about the sound of one sentence.

    ``word_ends`` are those that arrived, in order (two may share a millisecond), empty without
    word marks. ``words_proven`` says that marks arrived and every voice sentence so far had its
    words proven. ``length_ms`` is the finished sound's length, ``None`` while it streams or after
    it broke off.
    """

    sentence: str
    word_ends: tuple[WordEnd, ...]
    words_proven: bool
    length_ms: int | None

    @property
    def last_word_end_known(self) -> bool:
        """Whether no word end can still come: the sound has finished and every voice sentence's
        words were proven. A sentence that holds no word then has no end at all."""
        return self.length_ms is not None and self.words_proven


@dataclass(frozen=True)
class StopTimes:
    """Where a held sentence may stop, in milliseconds from the sound's first sample.

    ``stops_ms`` holds every known word end, the last one included. From ``plays_out_from_ms`` on
    the sentence plays to its end; ``None`` means it always stops. An app plays it out when
    ``played >= plays_out_from_ms``, else stops it at the first stop after ``played``, else at
    once.
    """

    stops_ms: tuple[int, ...]
    plays_out_from_ms: int | None


def stop_times(timing: SentenceTiming, *, bound_ms: int) -> StopTimes:
    """Where the held sentence of ``timing`` stops, when at most ``bound_ms`` of it may remain.

    The remainder runs to the end of the last word when that is known, else to the end of the
    finished sound, and exactly the bound left still stops. A sentence whose next word end is its
    last word's plays to its end. A sound that has not finished always stops.
    """
    stops_ms = tuple(word_end.end_ms for word_end in timing.word_ends)
    if timing.length_ms is None:
        return StopTimes(stops_ms, plays_out_from_ms=None)
    if timing.last_word_end_known and stops_ms:
        last_ms = stops_ms[-1]
        before_last_ms = max((end_ms for end_ms in stops_ms if end_ms < last_ms), default=0)
        plays_out_from_ms = min(before_last_ms, last_ms - bound_ms + 1)
    else:
        plays_out_from_ms = timing.length_ms - bound_ms + 1
    return StopTimes(stops_ms, max(plays_out_from_ms, 0))


def code_points_heard(timing: SentenceTiming, stopped_at_ms: int) -> int | None:
    """How many code points of the sentence were heard when its sound stopped at
    ``stopped_at_ms``, cut back to a word's end, as ``hold_place`` and ``VoiceOut.pause`` take it;
    ``None`` when that cannot be told.

    A word that ends exactly at the place counts as heard, and at place 0 nothing was heard. A place
    past the known ends cannot be told while a word end can still come. It is never the sentence's
    full length: when the last heard word ends the text, it is the end of the word before it. An
    app whose sound ended says so itself.
    """
    if stopped_at_ms == 0:
        return 0
    past_the_known_ends = all(word_end.end_ms < stopped_at_ms for word_end in timing.word_ends)
    if past_the_known_ends and not timing.last_word_end_known:
        return None
    heard = [word_end.end_char for word_end in timing.word_ends if word_end.end_ms <= stopped_at_ms]
    if not heard:
        return 0
    if heard[-1] < len(timing.sentence):
        return heard[-1]
    return heard[-2] if len(heard) > 1 else None


class Interrupted(StrictModel):
    """The member is held: a person talked over it, and nothing of the member plays until its
    decision. ``id`` is the app's, never repeats within the window's ``generation`` and stays
    fixed while the hold stands; ``continue_speaking``, ``stop_speaking`` and ``speak`` name it.
    The hold ends at one of them, at the member's or the place's end, or, when the member gives way,
    at another member's ``speak`` that takes the place. ``place`` says where
    the hold stopped the member and stays as it was while the hold stands; every hold states it,
    and an app that cannot tell how far its sentence played states that (``hold_place``).
    ``wordless`` is true from the change that adds the hold while no word (``has_words``) of its
    talk-over has been heard; the app then owns the hold's end and ends it by itself
    (``PlaceWindow.went_on``), and a runner starts no decision for it. It leaves in the change in
    which the first word is heard, and never returns for this ``id``; it is absent while false.
    ``worded_changes`` counts the partials and lines of the talk-over's people
    whose words (``words_of``) differ from what that person was last heard to say; it states the
    count from the change in which the first word is heard, only rises, and is absent while the
    app states none. A choice names the count its decision was told as ``told_changes``."""

    id: NonEmptyUnicodeText
    place: HoldPlace
    wordless: bool = Field(default=False, exclude_if=is_false)
    worded_changes: ChangeCount | None = Field(default=None, exclude_if=is_none)


class WentOn(StrictModel):
    """A hold through whose talk-over no word was heard ended by itself and the member went on:
    ``id`` is that hold's ``Interrupted.id``."""

    id: NonEmptyUnicodeText


class VoiceState(StrEnum):
    """Whether the member's voice at the place has failed for that member there: ``available``
    while the app's voice works, ``unavailable`` while it has failed, so a ``speak`` would not be
    voiced for that reason. A social reason or a limit of the app never changes it."""

    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


class PlaceFloor(StrEnum):
    """Whether another member keeps the place: ``taken`` while one does, which is when a ``speak``
    of this member is refused ``taken``, else ``free``. After a take that dropped another member's
    started sentence, the taker reads ``taken`` until the app has reported that sentence
    ended."""

    FREE = "free"
    TAKEN = "taken"
