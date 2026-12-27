"""Two real Pipeline processes on one Library and one Source."""

import os
import subprocess
import sys
import time
from pathlib import Path

FAKE_WHISPER = Path(__file__).parent / "fake_mlx_whisper_for_child"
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


def test_the_second_process_waits_then_reuses_the_first_ones_transcript(tmp_path):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    calls = tmp_path / "calls"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "ffmpeg").write_text("#!/bin/sh\n")
    (bin_dir / "ffmpeg").chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "PYTHONPATH": os.pathsep.join([str(FAKE_WHISPER), *sys.path[1:]]),
        "FAKE_WHISPER_CALLS": str(calls),
        "FAKE_WHISPER_SLEEP": "5",
    }
    first = start(audio, tmp_path / "out1", env)
    second = None
    try:
        deadline = time.monotonic() + 30
        while not calls.exists() and time.monotonic() < deadline:
            time.sleep(0.02)  # the first process is now inside Whisper, holding the lock
        assert calls.exists(), "the first process never reached Whisper"
        second = start(audio, tmp_path / "out2", env)
        # Reading the second's stderr until it says it waits proves it reached the lock.
        seen = ""
        while "waiting for another Run" not in seen:
            line = second.stderr.readline()
            assert line, f"the second process ended without waiting: {seen}"
            seen += line
        _, first_err = first.communicate(timeout=60)
        second_out, rest = second.communicate(timeout=60)
    finally:
        for process in (first, second):
            if process is not None and process.poll() is None:
                process.kill()
                process.wait()
    seen += rest
    assert first.returncode == 0, first_err
    assert second.returncode == 0, seen
    assert calls.read_text() == "call\n"
    assert "Using the stored Transcript" in seen
    assert Path(second_out.strip()).read_text(encoding="utf-8") == "[01:02:05] Привет.\n"
