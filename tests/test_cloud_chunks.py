"""A Cloud Run of a recording longer than one Chunk, seen through the Pipeline and the CLI."""

import base64
import tempfile
from urllib.error import URLError

import pytest

from media_transcribe import cli, pipeline

MAI = "openrouter/microsoft/mai-transcribe-2.5"


@pytest.fixture
def audio(tmp_path):
    path = tmp_path / "talk.mp3"
    path.write_bytes(b"x")
    return path


@pytest.fixture
def temp(tmp_path, monkeypatch):
    """The folder for temporary files, on its own so a test can see what is left in it."""
    folder = tmp_path / "temp"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


def said(*words, language="en", cost=0.01):
    """An answer made of `(word, start, end)`, in the time of its Chunk."""
    return {
        "text": " ".join(word for word, _, _ in words),
        "language": language,
        "words": [{"word": word, "start": start, "end": end} for word, start, end in words],
        "usage": {"cost": cost},
    }


def spans(openrouter):
    """The first and last second of the recording that each request holds."""
    found = []
    for sent in openrouter.sent():
        data = base64.b64decode(sent["input_audio"]["data"])
        frames = [int.from_bytes(data[n : n + 4]) for n in range(0, len(data), 288)]
        assert frames == list(range(frames[0], frames[-1] + 1))
        found.append((frames[0] * 0.036, (frames[-1] + 1) * 0.036))
    return found


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (20, [(0, 20)]),
        (900, [(0, 900)]),
        (901, [(0, 900), (890, 901)]),
        (1790, [(0, 900), (890, 1790)]),
        (2000, [(0, 900), (890, 1790), (1780, 2000)]),
    ],
)
def test_a_recording_is_cut_into_chunks_of_15_minutes_that_overlap_by_10_seconds(
    openrouter, ffmpeg, audio, tmp_path, seconds, expected
):
    ffmpeg.seconds = seconds
    openrouter.answer = said()
    pipeline.run(str(audio), tmp_path / "out", model=MAI)
    found = spans(openrouter)
    assert len(found) == len(expected)
    for (start, end), (expected_start, expected_end) in zip(found, expected, strict=True):
        assert start == pytest.approx(expected_start, abs=0.05)
        assert end == pytest.approx(expected_end, abs=0.15)


def test_chunks_are_joined_into_one_text_with_the_times_of_the_recording(
    openrouter, ffmpeg, audio, tmp_path
):
    ffmpeg.seconds = 1000
    openrouter.answers = [
        said(("Begin.", 1, 2), ("over", 894, 894.4), ("the", 895, 895.4), ("se", 899.8, 900)),
        said(("over", 4, 4.4), ("the", 5, 5.4), ("seam.", 9.8, 10.2), ("End.", 100, 101)),
    ]
    path = pipeline.run(str(audio), tmp_path / "out", model=MAI)
    assert path.read_text(encoding="utf-8") == (
        "[00:00:01] Begin.\n[00:14:54] over the\n[00:14:59] seam.\n[00:16:30] End.\n"
    )


def test_a_silent_chunk_between_two_with_speech_gives_no_text_and_no_error(
    openrouter, ffmpeg, audio, tmp_path
):
    ffmpeg.seconds = 2000
    openrouter.answers = [said(("One.", 1, 2)), said(language="xx"), said(("Two.", 100, 101))]
    path = pipeline.run(str(audio), tmp_path / "out", model=MAI)
    assert path.read_text(encoding="utf-8") == "[00:00:01] One.\n[00:31:20] Two.\n"


def test_the_language_goes_with_every_chunk_and_is_stored(openrouter, ffmpeg, audio, tmp_path):
    ffmpeg.seconds = 2000
    openrouter.answer = said(("Hi.", 1, 2), language="en")
    pipeline.run(str(audio), tmp_path / "out", model=MAI, language="ru")
    assert [sent["language"] for sent in openrouter.sent()] == ["ru"] * 3
    assert pipeline.list_transcripts()[0].transcript.language == "ru"


@pytest.mark.parametrize(
    ("answers", "expected"),
    [
        # Two short stretches of one language outweigh a longer one of another.
        ([("en", 3), ("RU", 4), ("en", 2)], "en"),
        ([("en", 3), ("RU", 6), ("en", 2)], "ru"),
        # One language under several codes is counted together.
        ([("eng", 3), ("ru", 4), ("en", 2)], "en"),
        # What a model calls silence doesn't count, and neither does a missing language.
        ([("en", 0), ("ru", 1), ("en", 0)], "ru"),
        ([(None, 9), ("ru", 1), (None, 9)], "ru"),
        ([(None, 9), (None, 1), (None, 9)], "unknown"),
        ([("en", 0), ("en", 0), ("en", 0)], "en"),
    ],
)
def test_the_transcript_records_the_language_that_covers_the_most_time(
    openrouter, ffmpeg, audio, tmp_path, answers, expected
):
    ffmpeg.seconds = 2000
    openrouter.answers = [
        said(*([("word", 100, 100 + seconds)] if seconds else []), language=language)
        for language, seconds in answers
    ]
    pipeline.run(str(audio), tmp_path / "out", model=MAI)
    assert pipeline.list_transcripts()[0].transcript.language == expected


def test_progress_is_the_share_of_chunks_done(openrouter, ffmpeg, audio, tmp_path):
    ffmpeg.seconds = 2000
    openrouter.answer = said()
    events = []
    pipeline.run(
        str(audio), tmp_path / "out", model=MAI, progress=lambda *event: events.append(event)
    )
    assert events[0] == ("transcribe", None)
    assert [share for _, share in events[1:]] == [pytest.approx(1 / 3), pytest.approx(2 / 3), 1.0]


@pytest.mark.parametrize(
    ("costs", "shown"), [([0.1, 0.1, 0.02], "$0.2200"), ([0.1, None, 0.02], "unknown")]
)
def test_the_cost_is_the_sum_over_all_chunks(
    openrouter, ffmpeg, audio, tmp_path, capsys, costs, shown
):
    ffmpeg.seconds = 2000
    openrouter.answers = [said(cost=cost) for cost in costs]
    pipeline.run(str(audio), tmp_path / "out", model=MAI)
    assert f"Cost: {shown}\n" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("failure", "shown"),
    [
        (URLError("no route"), "$0.2000"),
        ({"error": {"message": "gave up"}}, "$0.2000"),
        ({"error": {"message": "gave up"}, "usage": {"cost": 0.05}}, "$0.2500"),
        ({"text": "Hello.", "words": [], "usage": {"cost": 0.05}}, "$0.2500"),
        ({"text": "Hello.", "words": []}, "unknown"),
    ],
)
def test_a_failure_in_a_later_chunk_says_what_the_run_had_cost(
    openrouter, ffmpeg, audio, temp, tmp_path, capsys, failure, shown
):
    ffmpeg.seconds = 2000
    # A dropped connection is tried four times in all before the Run gives up.
    openrouter.answers = [said(cost=0.1), said(cost=0.1), *[failure] * 4]
    assert cli.main([str(audio), "-o", str(tmp_path / "out"), "-m", MAI]) == 1
    assert f"Cost: {shown}\n" in capsys.readouterr().err
    assert pipeline.list_transcripts() == []
    assert list(temp.iterdir()) == []
    assert audio.read_bytes() == b"x"


def test_nothing_temporary_is_left_and_the_source_is_unchanged(
    openrouter, ffmpeg, audio, temp, tmp_path
):
    ffmpeg.seconds = 2000
    openrouter.answer = said()
    pipeline.run(str(audio), tmp_path / "out", model=MAI)
    (command,) = ffmpeg.commands
    assert command[-1].startswith(str(temp))
    assert list(temp.iterdir()) == []
    assert audio.read_bytes() == b"x"


def test_the_mp3_can_be_cut_at_any_frame(openrouter, ffmpeg, audio, tmp_path):
    pipeline.run(str(audio), tmp_path / "out", model=MAI)
    (command,) = ffmpeg.commands
    for option in ("-reservoir", "-write_xing", "-id3v2_version"):
        assert command[command.index(option) + 1] == "0"


def test_silence_before_and_inside_the_audio_track_is_kept(openrouter, ffmpeg, audio, tmp_path):
    pipeline.run(str(audio), tmp_path / "out", model=MAI)
    (command,) = ffmpeg.commands
    assert command[command.index("-af") + 1].endswith("aresample=async=1:first_pts=0")


def test_no_audio_is_lost_where_timestamps_jump_back(openrouter, ffmpeg, audio, tmp_path):
    pipeline.run(str(audio), tmp_path / "out", model=MAI)
    (command,) = ffmpeg.commands
    assert command[command.index("-af") + 1] == (
        "asetpts='st(1,max(PTS,ld(0)));st(0,ld(1)+NB_SAMPLES);ld(1)',aresample=async=1:first_pts=0"
    )
