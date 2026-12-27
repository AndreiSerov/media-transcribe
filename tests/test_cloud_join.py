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


def test_one_wrong_time_moves_no_other_word():
    first = [Word(10, 10.3, "a"), Word(899, 899.2, "wrong"), Word(20, 20.3, "b")]
    joined = join([*first, Word(800, 800.3, "c")], [Word(920, 920.3, "d")])
    assert text(joined) == "a wrong b c d"
    assert [w.start for w in joined if w.text != "wrong"] == [10, 20, 800, 920]
    assert_in_order(joined)


@pytest.mark.parametrize(
    "starts",
    [
        [10, 500, 20],  # too late
        [500, 10, 20],  # too late, at the start
        [100, 5, 101],  # too early
        [100, 101, 5],  # too early, at the end
        [10, 500, 501, 502, 20, 21, 30],  # several in a row
        [98, 99, 100, 1, 2, 3, 101],
        [10, 500, 20, 1, 30],
    ],
)
def test_words_timed_wrongly_go_between_their_neighbours(starts):
    right = {10, 20, 21, 30} if 10 in starts else {98, 99, 100, 101}
    joined = join([Word(start, start + 0.3, f"{start}") for start in starts])
    assert text(joined) == " ".join(map(str, starts))
    assert [w.start for w in joined if int(w.text) in right] == [s for s in starts if s in right]
    assert_in_order(joined)


def test_all_words_are_kept_where_only_one_chunk_heard_any():
    words = spoken("a b c d e f g h i", 891.0, spacing=1.0)
    assert text(join(words, [])) == "a b c d e f g h i"
    assert text(join([], words)) == "a b c d e f g h i"
    # The same with speech outside the overlap, and a dash, which is no word.
    before, after = spoken("before", 880.0), spoken("— after", 899.5, spacing=3.0)
    assert text(join([*before, *words], after)) == "before a b c d e f g h i — after"
    assert text(join(before, [*words, *spoken("after", 902.0)])) == "before a b c d e f g h i after"


def test_a_word_both_chunks_put_beyond_the_middle_stays_once():
    late, early = Word(895.05, 895.4, "cat"), Word(894.6, 894.95, "cut")
    assert text(join([late], [early])) in ("cat", "cut")
    around = [Word(893.0, 893.3, "x"), late, Word(897.0, 897.3, "y")]
    others = [Word(893.0, 893.3, "v"), early, Word(897.0, 897.3, "w")]
    assert text(join(around, others)) in ("x cat w", "x cut w")


def test_neighbours_at_the_middle_heard_by_both_are_not_doubled():
    first = [Word(894.7, 894.95, "p"), Word(895.1, 895.4, "q")]
    second = [Word(894.6, 894.9, "r"), Word(895.05, 895.4, "s")]
    assert text(join(first, second)) == "p s"


@pytest.mark.parametrize("shift", [-0.25, -0.2, 0.2, 0.25])
@pytest.mark.parametrize("count", [4, 16, 24])
def test_repeats_between_other_words_stay_whole_when_the_chunks_disagree(shift, count):
    whole = spoken(" ".join(["start", *["да"] * count, "end"]), 891.0, spacing=0.3, length=0.2)
    second = [Word(w.start + shift, w.end + shift, w.text) for w in whole]
    assert text(join(whole, second)) == text(whole)


@pytest.mark.parametrize(("one", "other"), [("की", "का"), ("กิน", "กัน")])
def test_words_that_differ_in_a_vowel_sign_are_different(one, other):
    # Taken for the same word, they would be the Seam and hide the real one.
    first = [Word(894.0, 894.2, "A"), Word(895.0, 895.2, one), Word(897.0, 897.2, "same")]
    second = [Word(895.0, 895.2, other), Word(896.0, 896.2, "B"), Word(897.0, 897.2, "same")]
    assert text(join(first, second)) == f"A {one} same"


def test_one_letter_written_in_two_ways_is_the_same():
    first = [Word(893.0, 893.2, "мо\u0439"), Word(894.0, 894.2, "A")]
    second = [Word(893.0, 893.2, "мо\u0438\u0306"), Word(894.0, 894.2, "B")]
    assert text(join(first, second)) == "мо\u0438\u0306 B"
