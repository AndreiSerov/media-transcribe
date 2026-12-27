"""A Run through a Cloud model, seen through the Pipeline and the CLI."""

import base64
from http.client import RemoteDisconnected
from pathlib import Path
from urllib.error import URLError

import pytest
from conftest import KEY, MP3
from support import RESULT, fake_whisper, load

from media_transcribe import cli, pipeline, transcribe

MAI = "openrouter/microsoft/mai-transcribe-2.5"


def local(tmp_path, name="call.mp3"):
    path = tmp_path / name
    path.write_bytes(b"x")
    return path


def test_a_cloud_run_prints_the_export_path_on_stdout_and_the_cost_on_stderr(
    openrouter, ffmpeg, tmp_path, capsys
):
    audio = local(tmp_path)
    assert cli.main([str(audio), "-o", str(tmp_path / "out"), "-m", MAI]) == 0
    captured = capsys.readouterr()
    path = Path(captured.out.strip())
    assert captured.out == f"{path}\n"
    assert path.read_text(encoding="utf-8").startswith(
        "[00:00:01] All right, so here we are in front of the elephants.\n"
    )
    assert "Cost: $0.0006" in captured.err
    (stored,) = pipeline.list_transcripts()
    assert (stored.transcript.model, stored.transcript.language) == (MAI, "en")


def test_the_request_holds_the_audio_as_mono_mp3_and_asks_for_word_times(
    openrouter, ffmpeg, tmp_path
):
    pipeline.run(str(local(tmp_path)), tmp_path / "out", model=MAI)
    (request,) = openrouter.requests
    assert request.full_url == "https://openrouter.ai/api/v1/audio/transcriptions"
    assert request.get_method() == "POST"
    assert request.get_header("Authorization") == f"Bearer {KEY}"
    assert request.get_header("Content-type") == "application/json"
    assert openrouter.sent() == [
        {
            "model": "microsoft/mai-transcribe-2.5",
            "input_audio": {"data": base64.b64encode(MP3).decode(), "format": "mp3"},
            "response_format": "verbose_json",
            "timestamp_granularities": ["word", "segment"],
        }
    ]
    assert openrouter.timeouts[0] > 60
    (command,) = ffmpeg.commands
    assert command[0] == "ffmpeg"
    assert str(local(tmp_path)) in command
    for option, value in (("-ac", "1"), ("-ar", "16000"), ("-b:a", "64k")):
        assert command[command.index(option) + 1] == value
    assert command[-1].endswith(".mp3")
    assert not Path(command[-1]).exists()


def test_the_language_is_sent_and_stored_when_given(openrouter, ffmpeg, tmp_path):
    pipeline.run(str(local(tmp_path)), tmp_path / "out", model=MAI, language="RU")
    assert openrouter.sent()[0]["language"] == "ru"
    assert pipeline.list_transcripts()[0].transcript.language == "ru"


@pytest.mark.parametrize(
    ("name", "sent"),
    [
        ("openrouter", "microsoft/mai-transcribe-2.5"),
        ("openrouter/x-ai/grok-stt-2.0", "x-ai/grok-stt-2.0"),
        ("openrouter/fish-audio/transcribe-2-pro:free", "fish-audio/transcribe-2-pro:free"),
    ],
)
def test_the_model_is_sent_without_the_prefix_and_stored_with_it(
    openrouter, ffmpeg, tmp_path, name, sent
):
    assert cli.main([str(local(tmp_path)), "-o", str(tmp_path / "out"), "-m", name]) == 0
    assert openrouter.sent()[0]["model"] == sent
    assert "provider" not in openrouter.sent()[0]
    assert pipeline.list_transcripts()[0].transcript.model == f"openrouter/{sent}"


@pytest.mark.parametrize(
    "name",
    ["huge", "openrouter/", "openrouter/x-ai", "openrouter/a/b/c", "openrouter/a/b:", "x-ai/grok"],
)
@pytest.mark.parametrize("command", [[], ["export"]])
def test_another_name_is_an_error_listing_the_accepted_forms(tmp_path, capsys, command, name):
    with pytest.raises(SystemExit) as caught:
        cli.main([*command, str(local(tmp_path)), "-m", name])
    assert caught.value.code == 2
    err = capsys.readouterr().err
    for form in ("tiny", "turbo", "large-v3", "openrouter/<author>/<model>", ":free"):
        assert form in err


def test_a_stored_cloud_transcript_is_returned_without_a_key_or_a_request(
    openrouter, ffmpeg, tmp_path, monkeypatch, capsys
):
    audio = local(tmp_path)
    first = pipeline.run(str(audio), tmp_path / "out", model=MAI)
    monkeypatch.delenv("OPENROUTER_API_KEY")
    capsys.readouterr()
    assert pipeline.run(str(audio), tmp_path / "out", model=MAI) == first
    assert len(openrouter.requests) == 1
    err = capsys.readouterr().err
    assert MAI in err
    assert "Cost" not in err


def test_bare_openrouter_reuses_and_exports_the_default_models_transcript(
    openrouter, ffmpeg, tmp_path, capsys
):
    audio = local(tmp_path)
    first = pipeline.run(str(audio), tmp_path / "out", model=MAI)
    assert pipeline.run(str(audio), tmp_path / "out", model="openrouter") == first
    assert len(openrouter.requests) == 1
    for name in ("openrouter", MAI):
        capsys.readouterr()
        assert cli.main(["export", str(audio), "-o", str(tmp_path / "out"), "-m", name]) == 0
        assert capsys.readouterr().out == f"{first}\n"


def test_force_sends_the_audio_again(openrouter, ffmpeg, tmp_path):
    audio = local(tmp_path)
    pipeline.run(str(audio), tmp_path / "out", model=MAI)
    pipeline.run(str(audio), tmp_path / "out", model=MAI, force=True)
    assert len(openrouter.requests) == 2


def test_a_local_transcript_is_not_returned_for_a_cloud_model(
    openrouter, ffmpeg, tmp_path, monkeypatch
):
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    audio = local(tmp_path)
    pipeline.run(str(audio), tmp_path / "out", model="tiny")
    pipeline.run(str(audio), tmp_path / "out", model=MAI)
    assert len(openrouter.requests) == 1


def test_a_cloud_run_needs_no_apple_silicon(openrouter, ffmpeg, tmp_path, monkeypatch):
    monkeypatch.setattr(transcribe, "on_apple_silicon", lambda: False)
    assert pipeline.run(str(local(tmp_path)), tmp_path / "out", model=MAI).exists()


def test_a_url_is_downloaded_and_the_media_deleted_after_the_run(
    openrouter, ffmpeg, ytdlp, library_db, tmp_path
):
    ytdlp.result = load("youtube-video.json")
    url = "https://youtu.be/nBVuemyrMgE"
    stages = []
    pipeline.run(url, tmp_path, model=MAI, progress=lambda *event: stages.append(event))
    assert stages[-2:] == [("transcribe", None), ("transcribe", 1.0)]
    assert not list(library_db.with_name("library-media").iterdir())


def test_a_missing_key_fails_before_the_download(ffmpeg, ytdlp, tmp_path, capsys):
    ytdlp.result = load("youtube-video.json")
    url = "https://youtu.be/nBVuemyrMgE"
    assert cli.main([url, "-o", str(tmp_path), "-m", MAI]) == 1
    captured = capsys.readouterr()
    assert "OPENROUTER_API_KEY" in captured.err
    assert captured.out == ""
    assert ytdlp.processed == []


@pytest.mark.parametrize("key", [f"{KEY}\nx", f"{KEY}\u00e9"])
def test_a_key_that_cannot_be_sent_is_not_shown(
    openrouter, ffmpeg, tmp_path, monkeypatch, capsys, key
):
    monkeypatch.setenv("OPENROUTER_API_KEY", key)
    assert cli.main([str(local(tmp_path)), "-o", str(tmp_path / "out"), "-m", MAI]) == 1
    captured = capsys.readouterr()
    assert KEY not in captured.out + captured.err
    assert openrouter.requests == []


def assert_fails(tmp_path, capsys, model=MAI):
    """Run the CLI, expect a failure that leaks nothing, and return what it said."""
    assert cli.main([str(local(tmp_path)), "-o", str(tmp_path / "out"), "-m", model]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    for secret in (KEY, "user_2", "input_audio", base64.b64encode(MP3).decode()):
        assert secret not in captured.err
    assert pipeline.list_transcripts() == []
    return captured.err


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (402, "This request would exceed your available credits"),
        (400, "The selected model does not support word-level timestamps."),
        (500, f"Upstream rejected the key {KEY}"),
    ],
)
def test_an_http_error_shows_the_status_and_openrouters_message_only(
    openrouter, ffmpeg, tmp_path, capsys, status, message
):
    openrouter.status = status
    error = {"message": message, "code": status, "metadata": {"raw": "input_audio"}}
    openrouter.answer = {"error": error, "user_id": "user_2abc"}
    err = assert_fails(tmp_path, capsys)
    assert str(status) in err
    assert message.replace(KEY, "***") in err


@pytest.mark.parametrize(
    "failure", [TimeoutError("timed out"), URLError("no route"), RemoteDisconnected("closed")]
)
def test_a_failed_connection_is_an_error_without_a_traceback(
    openrouter, ffmpeg, tmp_path, capsys, failure
):
    openrouter.error = failure
    assert "Can't reach OpenRouter" in assert_fails(tmp_path, capsys)


def test_an_error_sent_with_status_200_fails_the_run(openrouter, ffmpeg, tmp_path, capsys):
    openrouter.answer = {"error": {"message": "provider gave up"}, "user_id": "user_2abc"}
    assert "provider gave up" in assert_fails(tmp_path, capsys)


@pytest.mark.parametrize(
    "words", [None, [], [{"word": "Hello"}], [{"word": "Hello", "start": None, "end": None}]]
)
def test_text_without_word_times_is_an_error_naming_the_model_after_the_cost(
    openrouter, ffmpeg, tmp_path, capsys, words
):
    openrouter.answer = {"text": "Hello.", "words": words, "usage": {"cost": 0.25}}
    err = assert_fails(tmp_path, capsys)
    assert MAI in err
    assert "word times" in err
    assert "Cost: $0.2500" in err


def test_silence_gives_an_empty_transcript(openrouter, ffmpeg, tmp_path, capsys):
    openrouter.answer = {"text": "", "words": [], "segments": [], "usage": {"cost": 0.001}}
    path = pipeline.run(str(local(tmp_path)), tmp_path / "out", model=MAI)
    assert path.read_text(encoding="utf-8") == ""
    assert "Cost: $0.0010" in capsys.readouterr().err


def test_words_with_a_leading_space_read_like_any_other(openrouter, ffmpeg, tmp_path):
    openrouter.answer = {
        "language": "en",
        "text": " Hello there.",
        "words": [
            {"word": " Hello", "start": 0.0, "end": 0.4},
            {"word": " there.", "start": 0.5, "end": 0.9},
        ],
    }
    path = pipeline.run(str(local(tmp_path)), tmp_path / "out", model=MAI)
    assert path.read_text(encoding="utf-8") == "[00:00:00] Hello there.\n"


def test_audio_that_ffmpeg_cannot_read_fails_without_a_request(
    openrouter, ffmpeg, tmp_path, capsys
):
    ffmpeg.returncode = 1
    err = assert_fails(tmp_path, capsys)
    assert "call.mp3" in err
    assert "Invalid data found" in err
    assert openrouter.requests == []
    assert (tmp_path / "call.mp3").read_bytes() == b"x"
