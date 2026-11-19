"""A fake `mlx_whisper` for child processes: put tests/child_fakes on their PYTHONPATH.

Each call appends a line to the file named by FAKE_WHISPER_CALLS, sleeps FAKE_WHISPER_SLEEP
seconds, and returns one fixed segment.
"""

import os
import time


def transcribe(path, **options):
    with open(os.environ["FAKE_WHISPER_CALLS"], "a", encoding="utf-8") as calls:
        calls.write("call\n")
    time.sleep(float(os.environ.get("FAKE_WHISPER_SLEEP", "0")))
    return {"language": "ru", "segments": [{"start": 0.0, "end": 1.0, "text": " Привет. "}]}
