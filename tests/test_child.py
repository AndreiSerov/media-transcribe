"""The child-process entry, started the way the MCP server starts it."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

FAKE_WHISPER = Path(__file__).parent / "fake_mlx_whisper_for_child"


@pytest.fixture
def child_env(tmp_path):
    """An environment with a fake ffmpeg and a fake mlx_whisper, for a real child."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    ffmpeg = bin_dir / "ffmpeg"
    ffmpeg.write_text("#!/bin/sh\n")
    ffmpeg.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["PYTHONPATH"] = str(FAKE_WHISPER)
    return env


def start_child(env, **options):
    """Start a child with every option the server sends, the given ones overriding."""
    full = {"model": "turbo", "language": None, "item": 1, "browser": None, "force": False}
    options = full | options
    return subprocess.Popen(
        [sys.executable, "-m", "media_transcribe.child", json.dumps(options)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )


def finish(child):
    """Read the output and wait for the exit with stdin still open, as the server does.

    Closing stdin sooner races the child's own exit: its watcher would end it with code 1.
    """
    stdout = child.stdout.read()
    stderr = child.stderr.read()
    child.wait(timeout=60)
    child.stdin.close()
    return stdout, stderr


def json_lines(text):
    return [json.loads(line) for line in text.splitlines()]


def test_a_run_ends_with_one_result_line_with_the_export_path(child_env, tmp_path):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    child = start_child(child_env, source=str(audio), out=str(tmp_path / "out"), model="tiny")
    stdout, stderr = finish(child)
    assert child.returncode == 0
    lines = json_lines(stdout)
    results = [line for line in lines if "ok" in line]
    assert results == lines[-1:] and results[0]["ok"] is True
    assert Path(results[0]["path"]).read_text(encoding="utf-8") == "[01:02:05] Привет.\n"
    assert "Transcribing with tiny" in stderr


def test_a_user_error_is_the_result_line_with_its_message(child_env, tmp_path):
    child = start_child(child_env, source="nope", out=str(tmp_path / "out"))
    stdout, _ = finish(child)
    assert child.returncode == 0
    assert json_lines(stdout) == [
        {"ok": False, "error": "Not an existing file or an http(s) URL: nope"}
    ]


def test_a_child_off_apple_silicon_says_to_pass_openrouter(child_env, tmp_path):
    child_env["FAKE_OTHER_MACHINE"] = "1"
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    child = start_child(child_env, source=str(audio), out=str(tmp_path / "out"), model="tiny")
    stdout, _ = finish(child)
    (line,) = json_lines(stdout)
    assert line["ok"] is False and "-m openrouter" in line["error"]


def test_the_child_exits_when_its_stdin_reaches_eof(child_env, tmp_path):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    child_env["FAKE_WHISPER_SLEEP"] = "60"
    child = start_child(child_env, source=str(audio), out=str(tmp_path / "out"), model="tiny")
    child.stdin.close()
    child.wait(timeout=10)
    assert child.returncode == 1
    child.stdout.close()
    child.stderr.close()


def test_an_unexpected_error_exits_1_with_its_traceback(child_env, tmp_path):
    fake = tmp_path / "boom" / "mlx_whisper"
    fake.mkdir(parents=True)
    (fake / "__init__.py").write_text(
        "def transcribe(path, **o):\n    raise RuntimeError('mlx crashed')\n"
    )
    child_env["PYTHONPATH"] = f"{fake.parent}{os.pathsep}{FAKE_WHISPER}"
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    child = start_child(child_env, source=str(audio), out=str(tmp_path / "out"), model="tiny")
    stdout, stderr = finish(child)
    assert all("ok" not in line for line in json_lines(stdout))  # no result line
    assert child.returncode == 1
    assert "RuntimeError: mlx crashed" in stderr
    assert "Fatal Python error" not in stderr


def test_output_on_fd_1_without_a_newline_does_not_swallow_the_result_line(child_env, tmp_path):
    fake = tmp_path / "noisy" / "mlx_whisper"
    fake.mkdir(parents=True)
    (fake / "__init__.py").write_text(
        "import os\n"
        "def transcribe(path, **o):\n"
        "    os.write(1, b'frame= 10')\n"
        "    return {'language': 'ru', 'segments': []}\n"
    )
    child_env["PYTHONPATH"] = f"{fake.parent}{os.pathsep}{FAKE_WHISPER}"
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    child = start_child(child_env, source=str(audio), out=str(tmp_path / "out"), model="tiny")
    stdout, stderr = finish(child)
    lines = json_lines(stdout)
    assert "ok" in lines[-1] and [line["ok"] for line in lines if "ok" in line] == [True]
    assert "frame= 10" in stderr


def test_the_result_line_survives_a_non_utf8_locale(child_env, tmp_path):
    child_env["LC_ALL"] = "en_US.ISO8859-1"
    child = start_child(child_env, source="нет", out=str(tmp_path / "out"))
    stdout, _ = finish(child)
    assert json_lines(stdout) == [
        {"ok": False, "error": "Not an existing file or an http(s) URL: нет"}
    ]


def test_progress_events_come_before_the_result_and_a_fast_bar_is_throttled(child_env, tmp_path):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    child_env["FAKE_WHISPER_BAR"] = "5000"
    child = start_child(child_env, source=str(audio), out=str(tmp_path / "out"), model="tiny")
    stdout, _ = finish(child)
    lines = json_lines(stdout)
    assert lines[-1]["ok"] is True
    events = [line["progress"] for line in lines[:-1]]
    assert all(set(event) == {"stage", "fraction"} for event in events)
    transcribe = [event["fraction"] for event in events if event["stage"] == "transcribe"]
    assert transcribe[0] is None and transcribe[-1] == 1.0
    assert len(transcribe) < 20  # 5000 updates in a fraction of a second
    middle = [f for f in transcribe[1:] if f is not None]
    assert middle == sorted(middle)


def test_unknown_size_download_events_are_throttled_too():
    from media_transcribe import child

    lines = []
    report = child._progress_writer(lines.append)
    for _ in range(1001):
        report("download", None)
    assert len(lines) <= 2
