"""Building segments from the words a Cloud model returns."""

import pytest
from support import load

from media_transcribe import cloud
from media_transcribe.cloud import Word


def words(*items):
    return [Word(start, end, text) for start, end, text in items]


def texts(segments):
    return [(s.start, s.end, s.text) for s in segments]


@pytest.mark.parametrize("end", [".", "?", "!", "…", '."', ".»", "?)"])
def test_a_segment_ends_after_a_sentence(end):
    built = cloud.segments(words((0.0, 0.5, f"Yes{end}"), (0.6, 1.0, "And"), (1.1, 1.5, "so")))
    assert texts(built) == [(0.0, 0.5, f"Yes{end}"), (0.6, 1.5, "And so")]


@pytest.mark.parametrize(("start", "count"), [(3.29, 1), (3.3, 2), (9.0, 2)])
def test_a_segment_ends_at_a_pause_of_a_second(start, count):
    built = cloud.segments(words((2.0, 2.3, "one"), (start, start + 0.2, "two")))
    assert len(built) == count


def test_a_segment_stays_within_fifteen_seconds():
    built = cloud.segments(words(*((n * 1.0, n + 1.0, f"w{n}") for n in range(40))))
    assert [(s.start, s.end) for s in built] == [(0.0, 15.0), (15.0, 30.0), (30.0, 40.0)]
    assert " ".join(s.text for s in built).split() == [f"w{n}" for n in range(40)]


def test_a_word_longer_than_a_segment_stands_alone():
    built = cloud.segments(words((0.0, 1.0, "a"), (1.0, 20.0, "hmm"), (20.0, 21.0, "b")))
    assert [s.text for s in built] == ["a", "hmm", "b"]


def test_no_words_give_no_segments():
    assert cloud.segments([]) == ()


@pytest.mark.parametrize(
    "name", ["mai-transcribe-2.5.json", "grok-stt-2.0.json", "parakeet-ultra.json"]
)
def test_no_word_of_a_real_answer_is_lost_or_repeated(name):
    answer = load(name)
    built = cloud.segments([Word(w["start"], w["end"], w["word"]) for w in answer["words"]])
    # Against the words, not `text`: Grok's two differ in punctuation.
    assert " ".join(s.text for s in built).split() == [w["word"] for w in answer["words"]]
    assert all(s.end - s.start <= 15 for s in built)


def test_a_real_answer_gets_the_punctuation_only_its_text_has():
    answer = load("qwen3-asr-1.7b.json")
    built = cloud.segments(cloud._words(answer, "openrouter/a/b"))
    assert " ".join(s.text for s in built) == answer["text"]
    assert built[0].text == "All right, so here we are, one of the elephants."
