"""Joining the words of Chunks into the words of one recording.

The Chunks here start 890 s apart, so the first overlap is 890-900 s and its middle is 895 s.
"""

import pytest

from media_transcribe import cloud
from media_transcribe.cloud import Word

STEP = 890.0


def spoken(text, start, spacing=0.5, length=0.3):
    """The words of text, one every `spacing` seconds from `start`."""
    return [
        Word(start + n * spacing, start + n * spacing + length, word)
        for n, word in enumerate(text.split())
    ]


def join(*chunks):
    """Join Chunks written in the recording's time; a model answers in its Chunk's own time."""
    return cloud.join(
        [
            (n * STEP, [Word(w.start - n * STEP, w.end - n * STEP, w.text) for w in words])
            for n, words in enumerate(chunks)
        ]
    )


def text(words):
    return " ".join(word.text for word in words)


def assert_in_order(words):
    times = [time for word in words for time in (word.start, word.end)]
    assert times == sorted(times)


def test_one_chunk_is_returned_as_it_is():
    words = spoken("a b c", 0.0)
    assert join(words) == words


def test_no_chunks_give_no_words():
    assert cloud.join([]) == []


def test_the_words_of_an_overlap_come_once_with_the_times_of_the_recording():
    whole = spoken(" ".join(f"w{n}" for n in range(40)), 885.0)
    joined = join([w for w in whole if w.start < 900], [w for w in whole if w.start >= 890])
    assert text(joined) == text(whole)
    assert [w.start for w in joined] == pytest.approx([w.start for w in whole])


def test_case_punctuation_and_yo_do_not_keep_words_apart():
    joined = join(spoken("старт «Ещё Раз» хвост", 894.0), spoken("помеха еще раз, дальше", 894.0))
    assert text(joined) == "старт «Ещё раз, дальше"


def test_a_word_cut_at_the_edge_of_either_chunk_comes_whole():
    first = [*spoken("alpha beta gamma delta", 893.0), Word(899.8, 900.0, "tomor")]
    second = [
        Word(890.0, 890.2, "terday"),
        *spoken("alpha beta gamma delta", 893.0),
        *spoken("tomorrow then", 899.8),
    ]
    first = [Word(889.7, 890.2, "yesterday"), *first]
    assert text(join(first, second)) == "yesterday alpha beta gamma delta tomorrow then"


def test_a_run_of_equal_words_is_preferred_to_a_nearer_single_one():
    # "one" stands alone at the middle; "two three" is a run further away.
    joined = join(
        spoken("A1 two three A2 A3 A4 one A5", 892.0), spoken("B1 two three B2 B3 B4 one B5", 892.0)
    )
    assert text(joined) == "A1 two three B2 B3 B4 one B5"


def test_of_several_runs_the_word_nearest_the_middle_is_the_seam():
    joined = join(
        spoken("a b A1 c d A2 e f A3", 891.5, spacing=1.0),
        spoken("a b B1 c d B2 e f B3", 891.5, spacing=1.0),
    )
    assert text(joined) == "a b A1 c d B2 e f B3"


@pytest.mark.parametrize(("shift", "expected"), [(0.7, "A1 same B2"), (0.71, "A1 same A2")])
def test_equal_words_more_than_0_7_seconds_apart_are_not_the_same_word(shift, expected):
    first = [Word(892.0, 892.2, "A1"), Word(893.0, 893.2, "same"), Word(894.4, 894.6, "A2")]
    second = [Word(893.0 + shift, 893.9, "same"), Word(894.5, 894.7, "B2")]
    assert text(join(first, second)) == expected


def test_different_wording_in_the_overlap_passes_over_at_the_middle():
    joined = join(spoken("a b c d e", 891.0, spacing=2.0), spoken("v w x y z", 891.0, spacing=2.0))
    assert text(joined) == "a b x y z"


def test_a_word_heard_differently_across_the_middle_comes_once():
    early, late = Word(894.9, 895.4, "cat"), Word(895.05, 895.4, "cut")
    after = Word(896.0, 896.3, "B")
    assert text(join([early], [late, after])) == "cat B"
    assert text(join([late], [early, after])) == "cat B"


def test_silence_in_the_overlap_keeps_the_words_around_it():
    assert text(join(spoken("before", 880.0), spoken("after", 905.0))) == "before after"


def test_a_silent_chunk_between_two_with_speech_adds_nothing():
    joined = join(spoken("one two", 100.0), [], spoken("three four", 1800.0))
    assert text(joined) == "one two three four"
    assert joined[2].start == pytest.approx(1800.0)


@pytest.mark.parametrize("jitter", [-0.1, 0.0, 0.1])
@pytest.mark.parametrize(("heard", "missed"), [(20, 0), (20, 1), (18, 2), (6, 1)])
def test_repeats_at_the_seam_are_neither_lost_nor_doubled(jitter, heard, missed):
    """The second Chunk misses the first repeats, the first one the last ones."""
    whole = spoken(" ".join(["да"] * heard), 893.0, spacing=0.3, length=0.2)
    second = [Word(w.start + jitter, w.end + jitter, w.text) for w in whole[missed:]]
    joined = join(whole[: heard - missed], second)
    assert text(joined) == text(whole)
    assert_in_order(joined)


def test_a_dash_between_words_neither_matches_nor_breaks_a_run():
    joined = join(
        spoken("A1 left — right A2 — A3", 892.0), spoken("B1 left right B2 B3 — B4", 892.0)
    )
    assert text(joined) == "A1 left — right B2 B3 — B4"


def test_three_chunks_have_two_seams():
    whole = spoken(" ".join(f"w{n}" for n in range(1000)), 880.0, spacing=1.0)
    joined = join(
        [w for w in whole if w.start < 900],
        [w for w in whole if 890 <= w.start < 1790],
        [w for w in whole if w.start >= 1780],
    )
    assert text(joined) == text(whole)
    assert_in_order(joined)


def test_times_never_go_backwards():
    first = [
        Word(894.0, 894.5, "a"),
        Word(893.9, 894.2, "b"),  # out of order
        Word(894.6, 895.6, "same"),
        Word(900.2, 900.9, "past"),  # past the end of the Chunk
    ]
    second = [Word(894.4, 894.7, "same"), Word(894.6, 895.0, "c"), Word(896.0, 895.0, "d")]
    joined = join(first, second)
    assert text(joined) == "a b same c d"
    assert_in_order(joined)


def test_a_segment_may_run_across_a_seam():
    whole = spoken("it goes on over the seam without a stop", 893.0)
    joined = join([w for w in whole if w.start < 896], [w for w in whole if w.start >= 894])
    (segment,) = cloud.segments(joined)
    assert segment.text == text(whole)
    assert (segment.start, segment.end) == pytest.approx((893.0, 897.3))
