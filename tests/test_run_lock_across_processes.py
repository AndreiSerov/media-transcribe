"""Two real Pipeline processes on one Library and one Source."""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

CHILD_FAKES = Path(__file__).parent / "child_fakes"
SCRIPT = (
    "import sys; from pathlib import Path; from media_transcribe import pipeline; "
    "print(pipeline.run(sys.argv[1], Path(sys.argv[2]), model='tiny'))"
)


def start(audio, out, env):
    return subprocess.Popen(
        [sys.executable, "-c", SCRIPT, str(audio), str(out)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="the child processes need ffmpeg")
def test_the_second_process_waits_then_reuses_the_first_ones_transcript(tmp_path, monkeypatch):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    calls = tmp_path / "calls"
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(CHILD_FAKES), *sys.path[1:]]),
        "FAKE_WHISPER_CALLS": str(calls),
        "FAKE_WHISPER_SLEEP": "2",
    }
    first = start(audio, tmp_path / "out1", env)
    deadline = time.monotonic() + 20
    while not calls.exists() and time.monotonic() < deadline:
        time.sleep(0.02)  # the first process is now inside Whisper, holding the lock
    second = start(audio, tmp_path / "out2", env)
    first.communicate(timeout=60)
    second_out, second_err = second.communicate(timeout=60)
    assert first.returncode == 0 and second.returncode == 0, second_err
    assert calls.read_text() == "call\n"
    assert "waiting for another Run" in second_err
    assert "Using the stored Transcript" in second_err
    assert Path(second_out.strip()).read_text(encoding="utf-8") == "[00:00:00] Привет.\n"
