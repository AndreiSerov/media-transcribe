"""Play a Mac with Apple Silicon in a child process, and fake the edges of the cloud module.

Python imports this at startup because the folder is on the child's PYTHONPATH.
FAKE_OTHER_MACHINE, when set, makes the child a machine without the local models.

A child never reaches OpenRouter or a real ffmpeg for a Cloud Run: every request gets the
recorded MAI answer, and the Chunk is a stub file.
FAKE_OPENROUTER_CALLS names a file that gets one line per request.
FAKE_OPENROUTER_GATE names a file; an answer waits until it exists.
"""

import io
import os
import subprocess
import time
from pathlib import Path

from media_transcribe import cloud, transcribe

ANSWER = Path(__file__).parents[1] / "fixtures" / "mai-transcribe-2.5.json"


def urlopen(request, timeout=None):
    calls = os.environ.get("FAKE_OPENROUTER_CALLS")
    if calls:
        with open(calls, "a", encoding="utf-8") as handle:
            handle.write("request\n")
    gate = os.environ.get("FAKE_OPENROUTER_GATE")
    while gate and not os.path.exists(gate):
        time.sleep(0.02)
    return io.BytesIO(ANSWER.read_bytes())


def run_ffmpeg(command, **kwargs):
    Path(command[-1]).write_bytes(b"ID3 not really audio")
    return subprocess.CompletedProcess(command, 0, b"", b"")


cloud.urlopen = urlopen
cloud.run_ffmpeg = run_ffmpeg
transcribe.on_apple_silicon = lambda: not os.environ.get("FAKE_OTHER_MACHINE")
