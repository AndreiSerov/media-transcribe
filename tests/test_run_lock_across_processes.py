"""Real Pipeline processes on one Library: who waits for whom."""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from conftest import KEY
from support import path_with_stub_ffmpeg

FAKE_WHISPER = Path(__file__).parent / "fake_mlx_whisper_for_child"
SCRIPT = (
    "import sys; from pathlib import Path; from media_transcribe import pipeline; "
    "print(pipeline.run(sys.argv[1], Path(sys.argv[2]), model=sys.argv[3]))"
)


def start(audio, out, env, model="tiny"):
    return subprocess.Popen(
        [sys.executable, "-c", SCRIPT, str(audio), str(out), model],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def read_until(process, text, timeout=30):
    """Read stderr up to `text`; a "waiting" line there proves the process reached the lock.

    A process still silent after `timeout` seconds is killed, so a lock regression can't hang.
    """
    seen = ""
    deadline = threading.Timer(timeout, process.kill)  # ends the blocked readline
    deadline.start()
    try:
        while text not in seen:
            line = process.stderr.readline()
            assert line, f"the process ended without saying {text!r}: {seen}"
            seen += line
    finally:
        deadline.cancel()
    return seen


def child_env(tmp_path, **extra):
    return {
        **os.environ,
        "PATH": path_with_stub_ffmpeg(tmp_path),
        "PYTHONPATH": os.pathsep.join([str(FAKE_WHISPER), *sys.path[1:]]),
        "OPENROUTER_API_KEY": KEY,
        **extra,
    }


def wait_for_file(path):
    deadline = time.monotonic() + 30
    while not path.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert path.exists(), f"{path.name} never appeared"


def stop(*processes):
    for process in processes:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()


def test_the_second_process_waits_then_reuses_the_first_ones_transcript(tmp_path):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    gate = tmp_path / "gate"
    calls = tmp_path / "calls"
    env = child_env(tmp_path, FAKE_WHISPER_CALLS=str(calls), FAKE_WHISPER_GATE=str(gate))
    first = start(audio, tmp_path / "out1", env)
    second = None
    try:
        wait_for_file(calls)  # the first process is now inside Whisper, holding the lock
        second = start(audio, tmp_path / "out2", env)
        seen = read_until(second, "waiting for another Run to finish (a local Run)")
        gate.touch()
        _, first_err = first.communicate(timeout=60)
        second_out, rest = second.communicate(timeout=60)
    finally:
        stop(first, second)
    seen += rest
    assert first.returncode == 0, first_err
    assert second.returncode == 0, seen
    assert calls.read_text() == "call\n"
    assert "Using the stored Transcript" in seen
    assert Path(second_out.strip()).read_text(encoding="utf-8") == "[01:02:05] Привет.\n"


def test_a_cloud_run_finishes_while_another_process_holds_the_whisper_lock(tmp_path):
    for name in ("long", "short"):
        (tmp_path / f"{name}.mp3").write_bytes(name.encode())
    gate = tmp_path / "gate"
    calls = tmp_path / "calls"
    env = child_env(tmp_path, FAKE_WHISPER_CALLS=str(calls), FAKE_WHISPER_GATE=str(gate))
    local = start(tmp_path / "long.mp3", tmp_path / "out1", env)
    cloud = None
    try:
        wait_for_file(calls)  # the local Run is inside Whisper, holding its lock
        cloud = start(tmp_path / "short.mp3", tmp_path / "out2", env, "openrouter")
        out, err = cloud.communicate(timeout=30)
        assert cloud.returncode == 0, err
        assert "waiting for another Run" not in err
        assert Path(out.strip()).exists()
        assert local.poll() is None, "the local Run should still be holding its lock"
        gate.touch()
        _, local_err = local.communicate(timeout=60)
        assert local.returncode == 0, local_err
    finally:
        stop(local, cloud)


def test_two_cloud_runs_of_one_source_send_requests_once(tmp_path):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    gate = tmp_path / "gate"
    calls = tmp_path / "calls"
    env = child_env(tmp_path, FAKE_OPENROUTER_CALLS=str(calls), FAKE_OPENROUTER_GATE=str(gate))
    first = start(audio, tmp_path / "out1", env, "openrouter")
    second = None
    try:
        wait_for_file(calls)  # the first process is now waiting for OpenRouter's answer
        second = start(audio, tmp_path / "out2", env, "openrouter")
        seen = read_until(second, "waiting for another Run to finish (a Cloud Run)")
        gate.touch()
        first_out, first_err = first.communicate(timeout=60)
        second_out, rest = second.communicate(timeout=60)
    finally:
        stop(first, second)
    seen += rest
    assert first.returncode == 0, first_err
    assert second.returncode == 0, seen
    assert calls.read_text() == "request\n"
    assert "Using the stored Transcript" in seen
    assert "Cost" not in seen
    exports = [Path(out.strip()).read_text(encoding="utf-8") for out in (first_out, second_out)]
    assert exports[0] == exports[1]


def test_reading_a_silent_process_gives_up_at_the_deadline():
    silent = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(20)"], stderr=subprocess.PIPE, text=True
    )
    started = time.monotonic()
    try:
        with pytest.raises(AssertionError, match="without saying"):
            read_until(silent, "waiting", timeout=0.5)
    finally:
        stop(silent)
        silent.stderr.close()
    assert time.monotonic() - started < 10
