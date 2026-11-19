import json
import shutil

import pytest
from support import RESULT, fake_whisper, load

from media_transcribe import pipeline, sources, transcribe
from media_transcribe.errors import UserError


def test_run_on_a_local_file_returns_the_transcript_path(has_ffmpeg, tmp_path, monkeypatch, capsys):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    path = pipeline.run(str(audio), tmp_path / "out", model="tiny")
    assert path == tmp_path / "out" / "call" / "transcript.txt"
    assert path.exists()
    assert "Transcribing with tiny: call.mp3" in capsys.readouterr().err


def test_run_without_ffmpeg_raises_before_fetching(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)

    def resolve(*args):
        raise AssertionError("resolve must not run")

    monkeypatch.setattr(sources, "resolve", resolve)
    with pytest.raises(UserError, match="brew install ffmpeg"):
        pipeline.run("x.mp3", tmp_path)


def test_pipeline_passes_every_option_through(has_ffmpeg, tmp_path, monkeypatch, ytdlp):
    ytdlp.result = load("youtube-video.json")
    seen = {}
    fake_whisper(monkeypatch, lambda path, **options: seen.update(options) or RESULT)
    path = pipeline.run(
        "https://www.youtube.com/watch?v=nBVuemyrMgE",
        tmp_path,
        model="large-v3",
        language="ru",
        browser="firefox",
        item=2,
    )
    assert seen["path_or_hf_repo"] == transcribe.MODELS["large-v3"]
    assert seen["language"] == "ru"
    assert ytdlp.built[0]["cookiesfrombrowser"] == ("firefox",)
    assert ytdlp.built[0]["playlist_items"] == "2"
    saved = json.loads((path.parent / "transcript.json").read_text(encoding="utf-8"))
    assert saved["title"] == ytdlp.result["title"]
    assert saved["model"] == "large-v3"


def test_run_writes_the_text_and_json_folder_as_before(has_ffmpeg, tmp_path, monkeypatch):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    path = pipeline.run(str(audio), tmp_path / "out", model="tiny")
    assert path.read_text(encoding="utf-8") == "[01:02:05] Привет.\n"
    raw = (path.parent / "transcript.json").read_text(encoding="utf-8")
    assert "Привет" in raw
    assert json.loads(raw) == {
        "source": str(audio),
        "title": "call",
        "model": "tiny",
        "language": "ru",
        "segments": RESULT["segments"],
    }
