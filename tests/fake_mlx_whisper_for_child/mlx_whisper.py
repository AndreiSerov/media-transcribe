"""A fake `mlx_whisper` for child processes, put on PYTHONPATH by tests that start a real child.

FAKE_WHISPER_SLEEP (seconds) makes a transcription wait, so a test can end the child mid-Run.
FAKE_WHISPER_GATE names a file; a transcription waits until it exists.
FAKE_WHISPER_BAR (a count) makes it advance a tqdm bar that many times in a row, as fast as it can.
FAKE_WHISPER_CALLS names a file that gets one line per call, so a test can count Whisper runs.
"""

import os
import sys
import time
import types

import tqdm

# Like the real package, which has an `mlx_whisper.transcribe` module that calls tqdm.tqdm.
sys.modules["mlx_whisper.transcribe"] = types.SimpleNamespace(tqdm=tqdm)


def transcribe(path, **options):
    calls = os.environ.get("FAKE_WHISPER_CALLS")
    if calls:
        with open(calls, "a", encoding="utf-8") as handle:
            handle.write("call\n")
    steps = int(os.environ.get("FAKE_WHISPER_BAR", "0"))
    if steps:
        bar = sys.modules["mlx_whisper.transcribe"].tqdm
        with bar.tqdm(total=steps, unit="frames", disable=False) as pbar:
            for _ in range(steps):
                pbar.update(1)
    time.sleep(float(os.environ.get("FAKE_WHISPER_SLEEP", "0")))
    gate = os.environ.get("FAKE_WHISPER_GATE")
    while gate and not os.path.exists(gate):
        time.sleep(0.02)
    return {"language": "ru", "segments": [{"start": 3725.9, "end": 3727.0, "text": "  Привет. "}]}
