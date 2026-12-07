"""A reply is read round by round: its opening marker first, then its sentences as they complete."""

import json
import random
from typing import get_args

import pytest

from agents.member import hold_place
from agents.turn_events import (
    AssistantTextEvent,
    FinalEvent,
)
from agents.voice import ReplyUnreadable, StayedSilent
from agents.voice.conversation import Conversation, told_went_on
from agents.voice.reply import (
    PROTOCOL_TEXT,
    REPLY_RULES,
    SILENT_REPLY,
    ContinueSaying,
    HoldMarker,
    Marker,
    Reading,
    ReplyReader,
    SentenceRelease,
)
from agents.voice.sentences import split_sentences
from tests.support.backend_fake import completion, pieces, tool_call, tool_round
from tests.support.member_wire import keys_at_any_depth
from tests.support.voice_lines import STREAMED_ANSWERS, a_line, random_pieces

SILENT = (StayedSilent(),)
UNREADABLE = (ReplyUnreadable(),)


def read_turn(events: list, *, holding: bool = False) -> tuple[tuple, list[str]]:
    """The openings the reader reported and the sentences it released, over a whole turn."""
    reader = ReplyReader(holding=holding)
    openings, released = [], []
    for event in events:
        reading = reader.read(event)
        released += reading.sentences
        if reading.opening is not None:
            openings.append(reading.opening)
    return tuple(openings), released


def released_by(release: SentenceRelease, *texts: str) -> list[str]:
    return [sentence for text in texts for sentence in release.feed(text)] + [*release.flush()]


@pytest.mark.parametrize(
    ("events", "openings", "spoken"),
    [
        pytest.param(
            completion("  [ Silent ] Nichts zu sagen."),
            SILENT,
            [],
            id="silent-marker-with-spaces-and-case-drops-rest",
        ),
        pytest.param(completion("[SILENT]"), SILENT, [], id="uppercase-silent-marker"),
        pytest.param(
            completion("\n[sil", "ent]", " Auch das nicht."),
            SILENT,
            [],
            id="silent-marker-after-newline-split-across-pieces",
        ),
        pytest.param(
            completion("[", " " * 5 + "silent" + " " * 4 + "]"),
            SILENT,
            [],
            id="silent-marker-at-maximum-padded-width",
        ),
        pytest.param(
            completion("[shout] Hallo."), UNREADABLE, [], id="unknown-opening-marker-is-unreadable"
        ),
        pytest.param(
            completion("[", " " * 5 + "silent" + " " * 5 + "] Hallo."),
            UNREADABLE,
            [],
            id="silent-marker-past-maximum-padded-width-is-unreadable",
        ),
        pytest.param(
            completion("[" + " " * 5 + "silent" + " " * 4, "]"),
            SILENT,
            [],
            id="silent-marker-closing-bracket-in-next-piece",
        ),
        pytest.param(
            completion("[\tsilent] Hallo."), UNREADABLE, [], id="tab-inside-marker-is-unreadable"
        ),
        pytest.param(
            completion("[" + "x" * 16, "] Hallo."),
            UNREADABLE,
            [],
            id="overlong-opening-marker-is-unreadable",
        ),
        pytest.param(
            completion("[sile"), UNREADABLE, [], id="unclosed-opening-marker-is-unreadable"
        ),
        pytest.param(
            completion("Ja [silent] gut."), (), ["Ja [silent] gut."], id="inline-silent-marker"
        ),
        pytest.param(
            completion("Gut. ", "[silent]"), (), ["Gut."], id="trailing-silent-marker-is-dropped"
        ),
        pytest.param(
            completion("Gut. Danke. ", "[ SILENT ]"),
            (),
            ["Gut.", "Danke."],
            id="trailing-padded-silent-marker-is-dropped",
        ),
        pytest.param(
            completion("Gut. ", "[silent] Danke."),
            (),
            ["Gut.", "[silent] Danke."],
            id="silent-marker-followed-by-sentence-is-spoken",
        ),
        pytest.param(
            completion("Gut. ", "[shout]"), (), ["Gut.", "[shout]"], id="trailing-unknown-marker"
        ),
        pytest.param(
            completion("Gut. [sil", "ent]"),
            (),
            ["Gut."],
            id="trailing-silent-marker-split-across-pieces-is-dropped",
        ),
        pytest.param(
            completion("Gut.\n\n[silent]\n\nDanke."),
            (),
            ["Gut.", "Danke."],
            id="standalone-silent-paragraph-is-dropped",
        ),
        pytest.param(
            completion("Gut.\n\n[sil", "ent]\n\nDanke."),
            (),
            ["Gut.", "Danke."],
            id="standalone-silent-paragraph-split-across-pieces-is-dropped",
        ),
        pytest.param(
            completion("Gut. [silent]. Danke."),
            (),
            ["Gut.", "[silent]. Danke."],
            id="silent-marker-with-period-is-spoken",
        ),
        pytest.param(
            completion("  ", " Gut. Danke."),
            (),
            ["Gut.", "Danke."],
            id="leading-whitespace-before-speech-is-trimmed",
        ),
        pytest.param(
            completion("Das habe ich vergessen."),
            (),
            ["Das habe ich vergessen."],
            id="plain-sentence-is-spoken",
        ),
        pytest.param(
            [
                *pieces("Einen Moment. Ich schaue"),
                *tool_round(tool_call()),
                *completion("[silent]"),
            ],
            SILENT,
            ["Einen Moment.", "Ich schaue"],
            id="speech-then-tool-call-then-silent-round",
        ),
        pytest.param(
            [*pieces("[silent]"), *tool_round(tool_call()), *completion("Gefunden.")],
            SILENT,
            ["Gefunden."],
            id="silent-round-then-tool-call-then-speech",
        ),
        pytest.param(
            [*pieces("[sil"), *tool_round(tool_call()), *completion("ent] Gefunden.")],
            UNREADABLE,
            ["ent] Gefunden."],
            id="unclosed-marker-ended-by-tool-call-then-fresh-speech-round",
        ),
        pytest.param(
            [*tool_round(tool_call()), *completion("Gefunden.")],
            (),
            ["Gefunden."],
            id="tool-call-first-then-speech-round",
        ),
    ],
)
def test_each_rounds_opening_marker_decides_whether_it_is_spoken_and_tool_calls_start_a_new_round(
    events, openings, spoken
):
    assert read_turn(events) == (openings, spoken)


def test_the_protocol_text_names_the_marker_the_reader_takes_as_silence():
    assert SILENT_REPLY in PROTOCOL_TEXT
    assert read_turn(completion(SILENT_REPLY)) == (SILENT, [])


def test_the_protocol_text_ends_with_the_reply_rules_and_holds_each_of_their_lines_once():
    assert PROTOCOL_TEXT.endswith(REPLY_RULES)
    assert {line: PROTOCOL_TEXT.count(line) for line in REPLY_RULES.splitlines()} == dict.fromkeys(
        REPLY_RULES.splitlines(), 1
    )


def test_the_reply_rules_name_the_marker_the_reader_takes_as_silence():
    assert SILENT_REPLY in REPLY_RULES


def test_the_protocol_text_names_every_key_a_written_line_carries():
    conversation = Conversation(window_bytes=4096)
    conversation.hear(a_line(1, "Eins."))
    conversation.hear(a_line(3, "Drei.", language="de"))
    conversation.hear(a_line(5, "Ada legt ab.", kind="move", spoken=False, act=True))

    written = conversation.open_decision()[-1].text.splitlines()

    keys = {key for line in written for key in json.loads(line)}
    assert {key for key in keys if f'"{key}"' not in PROTOCOL_TEXT} == set()


@pytest.mark.parametrize(
    ("sentence", "heard_to", "went_on"),
    [
        ("Eins.", 4, False),
        ("Eins.", 0, False),
        ("Eins.", None, False),
        (None, None, False),
        ("Eins.", 4, True),
    ],
    ids=["part heard", "none heard", "cannot tell", "between sentences", "went on before"],
)
def test_the_protocol_text_names_every_key_and_word_the_hold_lines_tell(
    sentence, heard_to, went_on
):
    conversation = Conversation(window_bytes=4096)
    if went_on:
        conversation.note_went_on()
    conversation.note_hold(hold_place(sentence, heard_to), ["Zwei."])

    lines = [json.loads(line) for line in conversation.open_decision()[-1].text.splitlines()]

    told = set[str]()
    for line in lines:
        told |= keys_at_any_depth(line) | set(line.get("held", {}).get("heard", "").split())
    assert {word for word in told if f'"{word}"' not in PROTOCOL_TEXT} == set()
    assert (told_went_on() in lines) is went_on


@pytest.mark.parametrize("marker", get_args(HoldMarker.__value__))
def test_the_protocol_text_names_each_hold_marker_the_holding_reader_takes(marker):
    assert f"[{marker}]" in PROTOCOL_TEXT


@pytest.mark.parametrize(
    ("marker", "readings"),
    [
        pytest.param(
            Marker.CONTINUE,
            [(ContinueSaying(), ()), (None, ("Weiter.",))],
            id="continue-followed-by-words-says-them",
        ),
        pytest.param(
            Marker.FINISH, [(Marker.FINISH, ()), (None, ())], id="finish-says-nothing-after-it"
        ),
    ],
)
def test_the_holding_reader_reads_hold_markers_and_the_default_reader_reads_them_unreadable(
    marker, readings
):
    events = completion(f"[{marker}] Weiter.")
    holding = ReplyReader(holding=True)

    assert [(read.opening, read.sentences) for read in map(holding.read, events)] == readings
    assert read_turn(events) == (UNREADABLE, [])


@pytest.mark.parametrize(
    ("events", "openings", "spoken"),
    [
        pytest.param(completion("[continue]"), (Marker.CONTINUE,), [], id="a-bare-continue"),
        pytest.param(
            completion("[ Continue ]", "  "),
            (Marker.CONTINUE,),
            [],
            id="a-continue-then-only-space",
        ),
        pytest.param(
            completion("[continue] Also, wie gesagt."),
            (ContinueSaying(),),
            ["Also, wie gesagt."],
            id="continue-then-words-say-them",
        ),
        pytest.param(
            completion("[continue]", " Also.", " Gut. Danke"),
            (ContinueSaying(),),
            ["Also.", "Gut.", "Danke"],
            id="continue-then-words-in-a-later-piece",
        ),
        pytest.param(
            completion("[continue]\n\nAlso."), (ContinueSaying(),), ["Also."], id="newline-between"
        ),
        pytest.param(
            completion("[finish] Danke."), (Marker.FINISH,), [], id="finish-says-nothing-after-it"
        ),
        pytest.param(completion("[silent] Danke."), SILENT, [], id="silent-says-nothing-after-it"),
        pytest.param(
            [*pieces("[continue]"), *tool_round(tool_call()), *completion("Gefunden.")],
            (Marker.CONTINUE,),
            [],
            id="a-round-after-a-bare-continue-says-nothing",
        ),
        pytest.param(
            [*pieces("[continue] Also."), *tool_round(tool_call()), *completion("Gefunden.")],
            (ContinueSaying(),),
            ["Also."],
            id="a-round-after-continue-with-words-says-nothing",
        ),
        pytest.param(
            [*pieces("[finish]"), *tool_round(tool_call()), *completion("Gefunden.")],
            (Marker.FINISH,),
            [],
            id="a-round-after-finish-says-nothing",
        ),
        pytest.param(
            [*pieces("[silent]"), *tool_round(tool_call()), *completion("Gefunden.")],
            SILENT,
            [],
            id="a-round-after-silent-says-nothing",
        ),
        pytest.param(
            [*pieces("[shout] Hallo."), *tool_round(tool_call()), *completion("Gefunden.")],
            UNREADABLE,
            [],
            id="a-round-after-an-unreadable-opening-says-nothing",
        ),
        pytest.param(
            [*pieces("Einen Moment."), *tool_round(tool_call()), *completion("Gefunden.")],
            (),
            ["Einen Moment.", "Gefunden."],
            id="speech-then-a-tool-round-then-speech-says-both",
        ),
    ],
)
def test_a_holding_reader_says_what_follows_continue_and_nothing_after_any_other_opening(
    events, openings, spoken
):
    assert read_turn(events, holding=True) == (openings, spoken)


@pytest.mark.parametrize(
    ("events", "decides_at"),
    [
        pytest.param(completion("[continue]"), 1, id="a-bare-continue-at-the-final"),
        pytest.param(
            [*pieces("[continue]"), *tool_round(tool_call())],
            1,
            id="a-bare-continue-at-the-tool-call",
        ),
        pytest.param(
            completion("[continue] Also."), 0, id="continue-with-words-at-its-piece-with-the-words"
        ),
        pytest.param(
            completion("[continue]", " Also."), 1, id="continue-with-words-at-the-first-later-word"
        ),
        pytest.param(
            completion("[continue]", "  ", " Also."), 2, id="whitespace-after-continue-is-no-word"
        ),
    ],
)
def test_a_bare_continue_decides_at_its_round_end_and_continue_with_words_at_its_first_word(
    events, decides_at
):
    reader = ReplyReader(holding=True)
    decided = [reader.read(event).opening is not None for event in events]

    assert decided.index(True) == decides_at
    assert decided.count(True) == 1


def test_a_turn_that_ends_before_the_round_of_a_bare_continue_ends_still_reads_continue():
    reader = ReplyReader(holding=True)
    assert [reader.read(event).opening for event in pieces("[continue]")] == [None]

    assert reader.ended() == Reading(opening=Marker.CONTINUE)


@pytest.mark.parametrize(
    "events",
    [
        pytest.param(completion("[continue] Also."), id="continue-with-words"),
        pytest.param(completion("[continue]"), id="continue-whose-round-ended"),
        pytest.param(completion("Gut."), id="speech"),
        pytest.param(pieces("[sil"), id="a-marker-still-open"),
    ],
)
def test_a_turn_end_releases_nothing_when_no_bare_continue_still_waits(events):
    reader = ReplyReader(holding=True)
    for event in events:
        reader.read(event)

    assert reader.ended() == Reading()


def test_the_protocol_text_names_the_note_that_opens_a_window_with_earlier_parts_dropped():
    conversation = Conversation(window_bytes=1)
    conversation.hear(a_line(1, "Eins."))
    conversation.open_decision()
    conversation.close_decision("Gut.")
    conversation.hear(a_line(2, "Zwei."))

    opening = conversation.open_decision()[0].text.splitlines()[0]

    assert opening in PROTOCOL_TEXT


@pytest.mark.parametrize(
    "steps",
    [
        [("Hallo Welt.", ()), (" Wie", ("Hallo Welt.",))],
        [("Am 3. M", ()), ("ai kommt er. Ja", ("Am 3. Mai kommt er.",))],
        [("Das ist Dr.", ()), (" Müller. Er", ("Das ist Dr. Müller.",))],
        [("Am 3.\nMai kommt er. Ja", ("Am 3.\nMai kommt er.",))],
        [("Am 3.  Mai kommt er. Ja", ("Am 3.  Mai kommt er.",))],
        [("Am 3.\n\nMai kommt er. Ja", ("Am 3.\n\nMai kommt er.",))],
    ],
)
def test_a_sentence_is_released_only_once_content_follows_it(steps):
    release = SentenceRelease(split_sentences)
    assert [release.feed(text) for text, _ in steps] == [released for _, released in steps]


@pytest.mark.parametrize(
    ("texts", "sentences"),
    [
        (("Eins. ", "Zwei! ", "Drei?"), ["Eins.", "Zwei!", "Drei?"]),
        (("Eins. Zw", "ei. Drei"), ["Eins.", "Zwei.", "Drei"]),
        (("Ohne Ende",), ["Ohne Ende"]),
        ((), []),
        (("",), []),
        (("Eins. Zwei ", "  "), ["Eins.", "Zwei"]),
        (("  ",), []),
    ],
)
def test_pieces_release_whole_sentences_and_the_flush_releases_the_rest(texts, sentences):
    assert released_by(SentenceRelease(split_sentences), *texts) == sentences


def test_a_flush_empties_the_release():
    release = SentenceRelease(split_sentences)
    release.feed("Rest")
    release.flush()

    assert release.flush() == ()


@pytest.mark.parametrize("line", ["- Punkt eins ohne Ende\n", "am 3. ", "wort "])
def test_an_unterminated_stream_hands_the_splitter_linear_text(line):
    handed_over = 0

    def counting_split(text: str) -> tuple[str, ...]:
        nonlocal handed_over
        handed_over += len(text)
        return split_sentences(text)

    release = SentenceRelease(counting_split)
    text = (line * 1000)[:10_000]
    for character in text:
        release.feed(character)

    assert handed_over < 100 * len(text)


@pytest.mark.parametrize(("text", "sentences"), STREAMED_ANSWERS)
def test_an_answer_cut_anywhere_releases_each_sentence_once_whole_and_after_content(
    text, sentences
):
    chooser = random.Random(text)  # noqa: S311 - seeded cut points that repeat on every run
    for _ in range(40):
        reader = ReplyReader()
        released: list[str] = []
        written = ""
        position = 0
        for piece in random_pieces(text, chooser):
            written += piece
            for sentence in reader.read(AssistantTextEvent(text=piece)).sentences:
                position = written.index(sentence, position) + len(sentence)
                assert written[position:].strip(), (sentence, written)
                released.append(sentence)
        released += reader.read(FinalEvent(text=text)).sentences

        assert released == sentences
