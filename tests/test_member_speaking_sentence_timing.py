"""Where a held sentence stops, from when it plays to its end, and how far it was heard."""

from __future__ import annotations

import pytest

from agents.member import SentenceTiming, StopTimes, WordEnd, code_points_heard, stop_times

SENTENCE = "Good morning everyone."
WITHOUT_FULL_STOP = "Good morning everyone"
BOUND_MS = 1000

TWO_ENDS = (WordEnd(4, 400), WordEnd(12, 800))
ALL_ENDS = (*TWO_ENDS, WordEnd(21, 2400))


def timing(
    word_ends: tuple[WordEnd, ...] = (),
    *,
    proven: bool = False,
    length_ms: int | None = None,
    sentence: str = SENTENCE,
) -> SentenceTiming:
    return SentenceTiming(sentence, word_ends, proven, length_ms)


@pytest.mark.parametrize(
    ("sentence_timing", "stops_ms", "plays_out_from_ms"),
    [
        pytest.param(timing(), (), None, id="no-marks-stream-runs"),
        pytest.param(timing(length_ms=2600), (), 1601, id="no-marks-finished"),
        pytest.param(timing(length_ms=900), (), 0, id="no-marks-sound-shorter-than-the-bound"),
        pytest.param(
            timing(TWO_ENDS, proven=True), (400, 800), None, id="incomplete-ends-stream-runs"
        ),
        pytest.param(
            timing(ALL_ENDS, proven=True),
            (400, 800, 2400),
            None,
            id="every-end-there-stream-not-finished",
        ),
        pytest.param(
            timing(TWO_ENDS, length_ms=2600),
            (400, 800),
            1601,
            id="finished-some-words-unproven",
        ),
        pytest.param(
            timing(ALL_ENDS, proven=True, length_ms=2600),
            (400, 800, 2400),
            800,
            id="complete-last-word-longer-than-the-bound",
        ),
        pytest.param(
            timing((*TWO_ENDS, WordEnd(21, 1200)), proven=True, length_ms=2600),
            (400, 800, 1200),
            201,
            id="complete-last-word-shorter",
        ),
        pytest.param(
            timing((WordEnd(7, 1500),), proven=True, length_ms=1600, sentence="Welcome"),
            (1500,),
            0,
            id="one-word",
        ),
        pytest.param(
            timing(proven=True, length_ms=1500, sentence="..."),
            (),
            501,
            id="finished-the-sentence-holds-no-word",
        ),
        pytest.param(
            timing(
                (WordEnd(4, 400), WordEnd(12, 2400), WordEnd(21, 2400)),
                proven=True,
                length_ms=2500,
            ),
            (400, 2400, 2400),
            400,
            id="last-two-ends-share-a-millisecond",
        ),
    ],
)
def test_a_held_sentence_stops_at_a_word_end_until_it_plays_to_its_end(
    sentence_timing: SentenceTiming,
    stops_ms: tuple[int, ...],
    plays_out_from_ms: int | None,
) -> None:
    """HEARING-196, HEARING-197, HEARING-198, HEARING-200: the stops and the play-out."""
    assert stop_times(sentence_timing, bound_ms=BOUND_MS) == StopTimes(stops_ms, plays_out_from_ms)


@pytest.mark.parametrize(
    ("sentence_timing", "heard_by_place"),
    [
        pytest.param(
            timing(ALL_ENDS, proven=True, length_ms=2600),
            {0: 0, 399: 0, 400: 4, 799: 4, 800: 12, 2400: 21, 2600: 21, 9000: 21},
            id="complete-a-full-stop-after-the-last-word",
        ),
        pytest.param(
            timing(TWO_ENDS, proven=True),
            {0: 0, 400: 4, 800: 12, 801: None},
            id="stream-runs",
        ),
        pytest.param(
            timing(TWO_ENDS, length_ms=2600),
            {800: 12, 801: None},
            id="finished-words-unproven",
        ),
        pytest.param(
            timing(ALL_ENDS, proven=True, length_ms=2600, sentence=WITHOUT_FULL_STOP),
            {2399: 12, 2400: 12, 9000: 12},
            id="last-word-ends-the-text",
        ),
        pytest.param(
            timing((WordEnd(7, 1500),), proven=True, length_ms=1600, sentence="Welcome"),
            {0: 0, 1499: 0, 1500: None, 9000: None},
            id="one-word-that-ends-the-text",
        ),
        pytest.param(
            timing(length_ms=2600),
            {0: 0, 1: None, 2600: None},
            id="no-marks",
        ),
        pytest.param(
            timing(proven=True, length_ms=1500, sentence="..."),
            {0: 0, 900: 0},
            id="finished-the-sentence-holds-no-word",
        ),
        pytest.param(
            timing(
                (WordEnd(4, 400), WordEnd(12, 2400), WordEnd(21, 2400)),
                proven=True,
                length_ms=2500,
                sentence=WITHOUT_FULL_STOP,
            ),
            {2400: 12},
            id="last-two-ends-share-a-millisecond",
        ),
    ],
)
def test_a_held_sentence_was_heard_to_a_word_end_or_the_app_cannot_tell(
    sentence_timing: SentenceTiming, heard_by_place: dict[int, int | None]
) -> None:
    """HEARING-196, HEARING-199, HEARING-201, HEARING-202: how far a stopped sound was heard."""
    heard = {place: code_points_heard(sentence_timing, place) for place in heard_by_place}

    assert heard == heard_by_place
