import importlib.abc
import json
import sys
import types

import pytest

from media_transcribe import cli, sources, transcribe
from media_transcribe.errors import UserError

RESULT = {"language": "ru", "segments": [{"start": 3725.9, "end": 3727.0, "text": "  Привет. "}]}


def fake_whisper(monkeypatch, transcribe_fn):
    monkeypatch.setitem(sys.modules, "mlx_whisper", types.SimpleNamespace(transcribe=transcribe_fn))


@pytest.fixture(autouse=True)
def forget_missing_metal(monkeypatch):
    monkeypatch.setattr(transcribe, "_metal_missing", False)


def fail_import(monkeypatch, message):
    asked = []

    class Finder(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path=None, target=None):
            if name == "mlx_whisper":
                asked.append(name)
                raise ImportError(message)

    monkeypatch.delitem(sys.modules, "mlx_whisper", raising=False)
    monkeypatch.setattr(sys, "meta_path", [Finder(), *sys.meta_path])
    return asked


def run_with_defaults(tmp_path, **overrides):
    options = {"model": "tiny", "language": None, "source": "https://x", "title": "T"}
    return transcribe.run(tmp_path / "call.mp3", tmp_path / "new", **{**options, **overrides})


def test_run_writes_the_text_and_creates_the_folder(tmp_path, monkeypatch):
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    path = run_with_defaults(tmp_path)
    assert path == tmp_path / "new" / "transcript.txt"
    assert path.read_text(encoding="utf-8") == "[01:02:05] Привет.\n"


def test_run_writes_json_with_metadata_and_unescaped_cyrillic(tmp_path, monkeypatch):
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    run_with_defaults(tmp_path, source="https://x/1", title="Заголовок")
    raw = (tmp_path / "new" / "transcript.json").read_text(encoding="utf-8")
    assert "Привет" in raw
    saved = json.loads(raw)
    assert saved["source"] == "https://x/1"
    assert saved["title"] == "Заголовок"
    assert saved["model"] == "tiny"
    assert saved["language"] == "ru"
    assert saved["segments"] == RESULT["segments"]


def test_run_keeps_whisper_output_off_stdout(tmp_path, monkeypatch, capsys):
    def noisy(path, **options):
        print("Detected language: English")
        return RESULT

    fake_whisper(monkeypatch, noisy)
    run_with_defaults(tmp_path)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Detected language: English" in captured.err


def test_run_without_metal_raises_a_transcribe_error_pointing_to_the_mcp_server(
    tmp_path, monkeypatch
):
    fail_import(monkeypatch, "[metal::load_device] No Metal device available. ...")
    with pytest.raises(transcribe.TranscribeError, match="MCP server") as caught:
        run_with_defaults(tmp_path)
    assert "Metal" in str(caught.value)
    assert isinstance(caught.value, UserError)


def test_run_after_a_metal_failure_does_not_retry_the_import(tmp_path, monkeypatch):
    # A second import of mlx.core aborts the interpreter, which would kill the MCP server.
    asked = fail_import(monkeypatch, "[metal::load_device] No Metal device available.")
    for _ in range(2):
        with pytest.raises(transcribe.TranscribeError):
            run_with_defaults(tmp_path)
    assert len(asked) == 1


def test_run_lets_an_import_error_that_only_mentions_metal_propagate(tmp_path, monkeypatch):
    fail_import(monkeypatch, "Metal toolchain missing")
    with pytest.raises(ImportError, match="toolchain") as caught:
        run_with_defaults(tmp_path)
    assert not isinstance(caught.value, transcribe.TranscribeError)


def test_run_does_not_feed_earlier_text_back_to_whisper(tmp_path, monkeypatch):
    seen = {}

    def spy(path, **options):
        seen.update(options)
        return RESULT

    fake_whisper(monkeypatch, spy)
    run_with_defaults(tmp_path)
    assert seen["condition_on_previous_text"] is False


def test_run_lets_other_import_errors_propagate(tmp_path, monkeypatch):
    fail_import(monkeypatch, "libfoo.so missing")
    with pytest.raises(ImportError, match="libfoo") as caught:
        run_with_defaults(tmp_path)
    assert not isinstance(caught.value, transcribe.TranscribeError)


def test_main_reports_a_missing_metal_device_on_stderr(tmp_path, monkeypatch, capsys):
    fail_import(monkeypatch, "[metal::load_device] No Metal device available.")
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    assert cli.main([str(audio), "-o", str(tmp_path / "out")]) == 1
    captured = capsys.readouterr()
    assert "MCP server" in captured.err
    assert captured.out == ""


def test_main_saves_the_source_title_and_model_in_the_json(tmp_path, monkeypatch):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    cli.main([str(audio), "-o", str(tmp_path / "out"), "-m", "tiny"])
    saved = json.loads((tmp_path / "out" / "call" / "transcript.json").read_text("utf-8"))
    assert (saved["source"], saved["title"], saved["model"]) == (str(audio), "call", "tiny")


def test_main_does_not_hide_unexpected_errors(tmp_path, monkeypatch):
    def broken(path, **options):
        raise RuntimeError("ffmpeg failed")

    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    fake_whisper(monkeypatch, broken)
    with pytest.raises(RuntimeError, match="ffmpeg failed"):
        cli.main([str(audio), "-o", str(tmp_path / "out")])


def test_main_prints_only_the_transcript_path_to_stdout(tmp_path, monkeypatch, capsys):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    calls = []

    def fake_transcribe(path, **options):
        calls.append((path, options["path_or_hf_repo"], options["language"]))
        return RESULT

    fake_whisper(monkeypatch, fake_transcribe)
    code = cli.main([str(audio), "-o", str(tmp_path / "out"), "-m", "tiny", "-l", "ru"])
    assert code == 0
    expected = tmp_path / "out" / "call" / "transcript.txt"
    assert capsys.readouterr().out.strip() == str(expected)
    assert calls == [(str(audio.resolve()), transcribe.MODELS["tiny"], "ru")]


def test_main_reports_a_source_error_and_exits_non_zero(tmp_path, monkeypatch, capsys):
    def denied(*args):
        raise sources.SourceError("needs a subscription")

    monkeypatch.setattr(sources, "fetch", denied)
    assert cli.main(["https://example.com/x", "-o", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert "needs a subscription" in captured.err
    assert captured.out == ""


def test_main_requires_ffmpeg(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)
    assert cli.main(["x.mp3", "-o", str(tmp_path)]) == 1
    assert "ffmpeg" in capsys.readouterr().err
