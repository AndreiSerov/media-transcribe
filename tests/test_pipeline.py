import shutil

import pytest
from support import RESULT, fake_whisper

from media_transcribe import pipeline, sources
from media_transcribe.errors import UserError


@pytest.fixture(autouse=True)
def has_ffmpeg(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: f"/bin/{name}")


def test_run_on_a_local_file_returns_the_transcript_path(tmp_path, monkeypatch, capsys):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    path = pipeline.run(str(audio), tmp_path / "out", model="tiny")
    assert path == tmp_path / "out" / "call" / "transcript.txt"
    assert path.exists()
    assert "Transcribing with tiny: call.mp3" in capsys.readouterr().err


def test_run_without_ffmpeg_raises_before_fetching(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)

    def fetch(*args):
        raise AssertionError("fetch must not run")

    monkeypatch.setattr(sources, "fetch", fetch)
    with pytest.raises(UserError, match="brew install ffmpeg"):
        pipeline.run("x.mp3", tmp_path)
