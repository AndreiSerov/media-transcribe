import json
import platform
import shutil
import sys
import types
from pathlib import Path

import pytest
from support import RESULT, fail_import, fake_whisper, load

from media_transcribe import cli, sources, transcribe
from media_transcribe.errors import UserError

# Taken at import, before the autouse `apple_silicon` fixture replaces it.
REAL_ON_APPLE_SILICON = transcribe.on_apple_silicon


@pytest.mark.parametrize(
    ("system", "machine", "expected"),
    [
        ("darwin", "arm64", True),
        ("darwin", "x86_64", False),
        ("linux", "x86_64", False),
        ("linux", "aarch64", False),
    ],
)
def test_apple_silicon_is_an_arm_mac_and_nothing_else(monkeypatch, system, machine, expected):
    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.setattr(platform, "machine", lambda: machine)
    assert REAL_ON_APPLE_SILICON() is expected


def run_with_defaults(tmp_path, **overrides):
    options = {"model": "tiny", "language": None}
    return transcribe.run(tmp_path / "call.mp3", **{**options, **overrides})


def test_run_returns_the_transcript_as_a_value_and_writes_nothing(tmp_path, monkeypatch):
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    transcript = run_with_defaults(tmp_path)
    assert transcript.model == "tiny"
    assert transcript.language == "ru"
    assert [(s.start, s.end, s.text) for s in transcript.segments] == [
        (3725.9, 3727.0, "  Привет. ")
    ]
    assert isinstance(transcript.segments, tuple)
    assert list(tmp_path.iterdir()) == []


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
    assert "outside the sandbox" in str(caught.value)
    assert "trusted" in str(caught.value)
    assert isinstance(caught.value, UserError)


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


def test_main_reports_a_missing_metal_device_on_stderr(has_ffmpeg, tmp_path, monkeypatch, capsys):
    fail_import(monkeypatch, "[metal::load_device] No Metal device available.")
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    assert cli.main([str(audio), "-o", str(tmp_path / "out")]) == 1
    captured = capsys.readouterr()
    assert "MCP server" in captured.err
    assert captured.out == ""


def test_main_saves_the_source_title_and_model_in_the_json_on_request(
    has_ffmpeg, tmp_path, monkeypatch, capsys
):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    cli.main([str(audio), "-o", str(tmp_path / "out"), "-m", "tiny", "--json"])
    export_path = Path(capsys.readouterr().out.strip())
    saved = json.loads(export_path.with_suffix(".json").read_text("utf-8"))
    assert (saved["source"], saved["title"], saved["model"]) == (str(audio), "call", "tiny")


def test_main_does_not_hide_unexpected_errors(has_ffmpeg, tmp_path, monkeypatch):
    def broken(path, **options):
        raise RuntimeError("ffmpeg failed")

    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    fake_whisper(monkeypatch, broken)
    with pytest.raises(RuntimeError, match="ffmpeg failed"):
        cli.main([str(audio), "-o", str(tmp_path / "out")])


def test_main_prints_only_the_export_path_to_stdout(has_ffmpeg, tmp_path, monkeypatch, capsys):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    calls = []

    def fake_transcribe(path, **options):
        calls.append((path, options["path_or_hf_repo"], options["language"]))
        return RESULT

    fake_whisper(monkeypatch, fake_transcribe)
    code = cli.main([str(audio), "-o", str(tmp_path / "out"), "-m", "tiny", "-l", "ru"])
    assert code == 0
    printed = Path(capsys.readouterr().out.strip())
    assert printed.parent == tmp_path / "out"
    assert printed.name.startswith("call-") and printed.suffix == ".txt"
    assert calls == [(str(audio.resolve()), transcribe.MODELS["tiny"], "ru")]


def test_main_reports_a_source_error_and_exits_non_zero(has_ffmpeg, tmp_path, monkeypatch, capsys):
    def denied(*args):
        raise sources.SourceError("needs a subscription")

    monkeypatch.setattr(sources, "resolve", denied)
    assert cli.main(["https://example.com/x", "-o", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert "needs a subscription" in captured.err
    assert captured.out == ""


def test_main_requires_ffmpeg(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert cli.main(["x.mp3", "-o", str(tmp_path)]) == 1
    assert "ffmpeg" in capsys.readouterr().err


def test_main_reuses_a_stored_transcript_and_force_runs_whisper_again(
    has_ffmpeg, tmp_path, monkeypatch, capsys
):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    calls = []
    fake_whisper(monkeypatch, lambda path, **options: calls.append(path) or RESULT)
    args = [str(audio), "-o", str(tmp_path / "out"), "-m", "tiny"]
    cli.main(args)
    first = capsys.readouterr().out
    cli.main(args)
    second = capsys.readouterr()
    assert second.out == first
    assert "--force" in second.err
    assert len(calls) == 1
    cli.main([*args, "--force"])
    assert len(calls) == 2


def test_main_draws_one_progress_bar_on_stderr_and_keeps_stdout_clean(
    has_ffmpeg, tmp_path, monkeypatch, capsys, ytdlp
):
    ytdlp.result = load("youtube-video.json")
    ytdlp.progress = [{"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100}]
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    assert cli.main(["https://www.youtube.com/watch?v=nBVuemyrMgE", "-o", str(tmp_path)]) == 0
    out, err = capsys.readouterr()
    assert out.strip().endswith(".txt")
    assert "\r" not in out
    assert "download" in err
    assert "50%" in err
    assert "transcribe" in err
    assert "100%" in err


def test_main_shows_no_bar_for_a_reused_transcript(has_ffmpeg, tmp_path, monkeypatch, capsys):
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"x")
    cli.main([str(audio), "-o", str(tmp_path)])
    capsys.readouterr()
    cli.main([str(audio), "-o", str(tmp_path)])
    err = capsys.readouterr().err
    assert "%" not in err
    assert "\r" not in err


def test_installed_mlx_whisper_still_has_the_progress_bar_hook_point():
    # transcribe.run swaps the `tqdm` name inside mlx_whisper.transcribe. Fail loudly if an
    # upgrade moves the bar, so progress doesn't silently go back to start and end only.
    # Read as text: importing mlx_whisper.transcribe loads mlx.core, which needs Metal.
    import importlib.util

    spec = importlib.util.find_spec("mlx_whisper")
    if spec is None:
        pytest.skip("mlx-whisper is installed only on Apple Silicon")
    assert spec.origin
    source = Path(spec.origin).with_name("transcribe.py").read_text(encoding="utf-8")
    assert "import tqdm\n" in source
    assert "tqdm.tqdm(" in source
    assert "total=content_frames" in source
    assert "pbar.update(" in source


def test_installed_huggingface_hub_still_has_the_progress_bar_switch():
    # transcribe.run turns Hugging Face's bars off and on again. The other tests use a stand-in.
    pytest.importorskip("huggingface_hub", reason="installed only on Apple Silicon")
    from huggingface_hub import utils

    for name in ("are_progress_bars_disabled", "disable_progress_bars", "enable_progress_bars"):
        assert callable(getattr(utils, name, None)), name


def test_run_forwards_whisper_bar_fractions_and_prints_nothing_itself(
    tmp_path, monkeypatch, capsys
):
    import tqdm as real_tqdm

    seen_class = []

    def whisper(path, **options):
        # What mlx_whisper does: tqdm.tqdm(total=frames, unit="frames") and pbar.update(n).
        seen_class.append(module.tqdm.tqdm)
        with module.tqdm.tqdm(total=200, unit="frames", disable=False) as pbar:
            pbar.update(50)
            pbar.update(150)
        return RESULT

    module = types.SimpleNamespace(tqdm=real_tqdm)
    monkeypatch.setitem(sys.modules, "mlx_whisper.transcribe", module)
    fake_whisper(monkeypatch, whisper)
    fractions = []
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"x")
    transcribe.run(audio, model="tiny", language=None, progress=fractions.append)
    out, err = capsys.readouterr()
    assert fractions == [0.25, 1.0]
    assert out == ""
    assert "frames" not in err
    assert seen_class[0] is not real_tqdm.tqdm
    assert module.tqdm is real_tqdm  # restored


def test_unknown_size_download_keeps_one_line(capsys):
    bar = cli.Bar()
    for _ in range(51):
        bar("download", None)
    assert capsys.readouterr().err.count("\n") <= 2


def test_estimate_undershoot_keeps_one_line(capsys):
    bar = cli.Bar()
    for _ in range(50):
        bar("download", 1.0)
    assert capsys.readouterr().err.count("\n") <= 2


def test_bar_draws_one_finished_line_per_stage(capsys):
    bar = cli.Bar()
    for fraction in (None, 0.5, 1.0, 1.0):
        bar("download", fraction)
    assert capsys.readouterr().err.count("100%") == 1


def test_bar_does_not_redraw_an_unchanged_line(capsys):
    bar = cli.Bar()
    for _ in range(5):
        bar("download", 0.5)
    assert capsys.readouterr().err.count("50%") == 1


def test_main_ends_the_bar_line_when_the_run_is_interrupted(monkeypatch, capsys):
    def interrupted(source, out, **options):
        options["progress"]("download", 0.5)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli.pipeline, "run", interrupted)
    with pytest.raises(KeyboardInterrupt):
        cli.main(["x.mp3"])
    assert capsys.readouterr().err.endswith("\n")


def test_cli_shows_whisper_fractions(has_ffmpeg, tmp_path, monkeypatch, capsys):
    import tqdm as real_tqdm

    def whisper(path, **options):
        with module.tqdm.tqdm(total=200, unit="frames", disable=False) as pbar:
            pbar.update(100)
            pbar.update(100)
        return RESULT

    module = types.SimpleNamespace(tqdm=real_tqdm)
    monkeypatch.setitem(sys.modules, "mlx_whisper.transcribe", module)
    fake_whisper(monkeypatch, whisper)
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"x")
    assert cli.main([str(audio), "-o", str(tmp_path)]) == 0
    assert "transcribe [############------------]  50%" in capsys.readouterr().err


def fake_hf_bars(monkeypatch):
    """A stand-in for `huggingface_hub.utils`, which only Apple Silicon has installed."""
    off = [False]
    utils = types.SimpleNamespace(
        are_progress_bars_disabled=lambda: off[0],
        disable_progress_bars=lambda: off.__setitem__(0, True),
        enable_progress_bars=lambda: off.__setitem__(0, False),
    )
    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(utils=utils))
    monkeypatch.setitem(sys.modules, "huggingface_hub.utils", utils)
    return utils


def test_swap_and_hf_restored_when_whisper_raises(tmp_path, monkeypatch):
    import tqdm as real_tqdm

    hf = fake_hf_bars(monkeypatch)
    module = types.SimpleNamespace(tqdm=real_tqdm)
    monkeypatch.setitem(sys.modules, "mlx_whisper.transcribe", module)

    def boom(path, **options):
        assert hf.are_progress_bars_disabled()
        raise RuntimeError("boom")

    fake_whisper(monkeypatch, boom)
    with pytest.raises(RuntimeError):
        transcribe.run(tmp_path / "a.mp3", model="tiny", language=None)
    assert module.tqdm is real_tqdm
    assert not hf.are_progress_bars_disabled()
