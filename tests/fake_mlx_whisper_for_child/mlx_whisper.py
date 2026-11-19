"""A fake `mlx_whisper` for child processes, put on PYTHONPATH by tests that start a real child.

FAKE_WHISPER_SLEEP (seconds) makes a transcription wait, so a test can end the child mid-Run.
"""

import os
import time


def transcribe(path, **options):
    time.sleep(float(os.environ.get("FAKE_WHISPER_SLEEP", "0")))
    return {"language": "ru", "segments": [{"start": 3725.9, "end": 3727.0, "text": "  Привет. "}]}
