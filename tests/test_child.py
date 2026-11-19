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
    return subprocess.Popen(
        [sys.executable, "-m", "media_transcribe.child", json.dumps(options)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )


def finish(child):
    """Read stdout to its end with stdin still open, as the server does, then close stdin."""
    stdout = child.stdout.read()
    child.stdin.close()
    child.wait(timeout=60)
    stderr = child.stderr.read()
    return stdout, stderr


def json_lines(text):
    return [json.loads(line) for line in text.splitlines()]


def test_a_run_prints_one_result_line_with_the_export_path(child_env, tmp_path):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    child = start_child(child_env, source=str(audio), out=str(tmp_path / "out"), model="tiny")
    stdout, stderr = finish(child)
    assert child.returncode == 0
    lines = json_lines(stdout)
    assert len(lines) == 1 and lines[0]["ok"] is True
    assert Path(lines[0]["path"]).read_text(encoding="utf-8") == "[01:02:05] Привет.\n"
    assert "Transcribing with tiny" in stderr


def test_a_user_error_is_the_result_line_with_its_message(child_env, tmp_path):
    child = start_child(child_env, source="nope", out=str(tmp_path / "out"))
    stdout, _ = finish(child)
    assert child.returncode == 0
    assert json_lines(stdout) == [
        {"ok": False, "error": "Not an existing file or an http(s) URL: nope"}
    ]


def test_the_child_exits_when_its_stdin_reaches_eof(child_env, tmp_path):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    child_env["FAKE_WHISPER_SLEEP"] = "60"
    child = start_child(child_env, source=str(audio), out=str(tmp_path / "out"), model="tiny")
    child.stdin.close()
    child.wait(timeout=10)
    assert child.returncode != 0
    child.stdout.close()
    child.stderr.close()
