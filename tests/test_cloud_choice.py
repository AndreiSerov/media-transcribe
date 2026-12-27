"""Bare `openrouter`: the model chosen by language, and the reuse of Cloud Transcripts."""

import contextlib
from pathlib import Path

import pytest
from support import RESULT, fake_whisper

from media_transcribe import cli, library, pipeline, sources
from media_transcribe.transcript import Segment, Transcript

MAI = "openrouter/microsoft/mai-transcribe-2.5"
SCRIBE = "openrouter/elevenlabs/scribe-v3"
ULTRA = "openrouter/moondream/parakeet-ultra"
GROK = "openrouter/x-ai/grok-stt-2.0"


def local(tmp_path):
    path = tmp_path / "call.mp3"
    path.write_bytes(b"x")
    return path


@pytest.mark.parametrize(
    ("language", "model"),
    [
        (None, ULTRA),
        ("ru", ULTRA),
        ("rus", ULTRA),
        ("pl", ULTRA),
        # Scribe lists Maltese too, but the default costs less.
        ("mt", ULTRA),
        # The default model writes nonsense for these.
        ("zh", MAI),
        ("zho", MAI),
        ("ja", MAI),
        ("tlh", MAI),
        # MAI lists Norwegian only as `nb`, but every code of it stays on it.
        ("no", MAI),
        ("nb", MAI),
        ("nn", MAI),
        ("ka", SCRIBE),
        ("kat", SCRIBE),
        ("KA", SCRIBE),
        ("ceb", SCRIBE),
        ("zu", SCRIBE),
        ("zul", SCRIBE),
    ],
)
def test_bare_openrouter_picks_the_model_by_language(openrouter, ffmpeg, tmp_path, language, model):
    pipeline.run(str(local(tmp_path)), tmp_path / "out", model="openrouter", language=language)
    assert openrouter.sent()[0]["model"] == model.removeprefix("openrouter/")
    assert pipeline.list_transcripts()[0].transcript.model == model


def test_a_full_name_is_used_whatever_the_language(openrouter, ffmpeg, tmp_path):
    pipeline.run(str(local(tmp_path)), tmp_path / "out", model=MAI, language="ka")
    assert openrouter.sent()[0]["model"] == "microsoft/mai-transcribe-2.5"


def transcribed(tmp_path, model, language=None, force=False):
    """One Run of the same Source; the Export's path."""
    audio = local(tmp_path)
    return pipeline.run(str(audio), tmp_path / "out", model=model, language=language, force=force)


def says(openrouter, text):
    """Make the next Cloud model answer text, so an Export shows which Run it came from."""
    openrouter.answer = {"language": "en", "words": [{"word": text, "start": 0, "end": 1}]}


def read(path):
    return path.read_text(encoding="utf-8").removeprefix("[00:00:00] ").strip()


def test_bare_openrouter_returns_the_newest_cloud_transcript_of_any_model_without_a_key(
    openrouter, ffmpeg, tmp_path, monkeypatch, capsys
):
    says(openrouter, "older")
    transcribed(tmp_path, MAI)
    says(openrouter, "newer")
    transcribed(tmp_path, GROK)
    monkeypatch.delenv("OPENROUTER_API_KEY")
    capsys.readouterr()
    assert read(transcribed(tmp_path, "openrouter")) == "newer"
    assert len(openrouter.requests) == 2
    assert f"({GROK})" in capsys.readouterr().err


def test_with_a_language_the_newest_cloud_transcript_in_it_is_returned(
    openrouter, ffmpeg, tmp_path
):
    says(openrouter, "russian")
    transcribed(tmp_path, MAI, language="ru")
    says(openrouter, "english")
    transcribed(tmp_path, GROK, language="en")
    assert read(transcribed(tmp_path, "openrouter", language="RU")) == "russian"
    assert read(transcribed(tmp_path, "openrouter")) == "english"
    assert len(openrouter.requests) == 2
    says(openrouter, "georgian")
    assert read(transcribed(tmp_path, "openrouter", language="ka")) == "georgian"
    assert openrouter.sent()[-1]["model"] == "elevenlabs/scribe-v3"


def test_bare_openrouter_never_returns_a_local_transcript(
    openrouter, ffmpeg, tmp_path, monkeypatch
):
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    transcribed(tmp_path, "tiny")
    says(openrouter, "cloud")
    assert read(transcribed(tmp_path, "openrouter")) == "cloud"
    assert len(openrouter.requests) == 1


def test_force_transcribes_again_with_the_model_chosen_by_language(openrouter, ffmpeg, tmp_path):
    transcribed(tmp_path, GROK)
    says(openrouter, "again")
    assert read(transcribed(tmp_path, "openrouter", force=True)) == "again"
    assert openrouter.sent()[-1]["model"] == "moondream/parakeet-ultra"


def test_a_waiting_bare_run_returns_the_cloud_transcript_another_run_stored(
    openrouter, ffmpeg, tmp_path, monkeypatch, capsys
):
    audio = local(tmp_path)
    key = sources.resolve(str(audio)).key
    open_library = library.open_library

    class OtherRunFirst:
        """The Run lock as a waiting Run sees it: the other Run has stored by the time it opens."""

        def __init__(self):
            self.lib = open_library()

        def __getattr__(self, name):
            return getattr(self.lib, name)

        @contextlib.contextmanager
        def run_lock(self, on_wait, *, cloud):
            assert cloud
            words = (Segment(0.0, 1.0, "Готово"),)
            self.lib.store(
                key, source=str(audio), title="call", transcript=Transcript(words, "ru", GROK)
            )
            yield

    monkeypatch.setattr(library, "open_library", OtherRunFirst)
    assert read(transcribed(tmp_path, "openrouter")) == "Готово"
    assert openrouter.requests == []
    assert f"({GROK})" in capsys.readouterr().err


def export(tmp_path, model, capsys):
    """`export -m` of the Source; the exit code, the text of the Export and stderr."""
    capsys.readouterr()
    code = cli.main(["export", str(local(tmp_path)), "-o", str(tmp_path / "x"), "-m", model])
    captured = capsys.readouterr()
    return code, read(Path(captured.out.strip())) if code == 0 else captured.out, captured.err


def test_export_accepts_bare_openrouter_and_full_names(
    openrouter, ffmpeg, tmp_path, monkeypatch, capsys
):
    says(openrouter, "older")
    transcribed(tmp_path, MAI)
    says(openrouter, "newer")
    transcribed(tmp_path, GROK)
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    transcribed(tmp_path, "tiny")
    monkeypatch.delenv("OPENROUTER_API_KEY")
    assert export(tmp_path, "openrouter", capsys)[:2] == (0, "newer")
    assert export(tmp_path, MAI, capsys)[:2] == (0, "older")
    assert export(tmp_path, GROK, capsys)[:2] == (0, "newer")


@pytest.mark.parametrize(
    ("model", "said"),
    [("openrouter", "from a Cloud model"), (SCRIBE, f"from the model {SCRIBE}")],
)
def test_export_of_a_missing_cloud_transcript_says_what_is_missing(
    has_ffmpeg, tmp_path, monkeypatch, capsys, model, said
):
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    transcribed(tmp_path, "tiny")
    code, out, err = export(tmp_path, model, capsys)
    assert (code, out) == (1, "")
    assert f"No Transcript {said} is stored for file:" in err


def test_list_shows_the_full_name_of_the_chosen_model(openrouter, ffmpeg, tmp_path, capsys):
    transcribed(tmp_path, "openrouter", language="ka")
    capsys.readouterr()
    assert cli.main(["list"]) == 0
    assert capsys.readouterr().out.rstrip("\n").split("\t")[-1] == SCRIBE


def test_a_language_detected_by_name_is_stored_as_its_code(openrouter, ffmpeg, tmp_path):
    openrouter.answer = {**openrouter.answer, "language": "Russian"}
    transcribed(tmp_path, "openrouter")
    assert pipeline.list_transcripts()[0].transcript.language == "ru"
    transcribed(tmp_path, "openrouter", language="ru")
    assert len(openrouter.requests) == 1
