"""A stand-in for the child-process entry. The `source` option picks what it does.

ok, error, progress: print the lines a real child would (progress: a download then Whisper).
progressslow: one progress event, then as slow. crash: log 25 lines and die with
exit code 3, no result. wait: record the pids of itself and a grandchild in `out`/pids, then wait
for the result like a long Run, with the real stdin watcher. slow: append its pid to `out`/starts,
then return the result once `out`/release exists. ignore: as wait, but ignores
SIGTERM and SIGHUP. key: report the argv and, reversed, the OpenRouter key from the environment.
record: keep a recording in a temporary folder, as a Cloud Run does, write its path to
`out`/recording and wait to be killed.
keycrash, keyerror: leak that key into the log of a crash, or into an error result.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from media_transcribe import child

options = json.loads(sys.argv[-1])
mode = options["source"]


def say(**line):
    print(json.dumps(line), flush=True)


if mode == "ok":
    say(ok=True, path="/exports/done.txt")
elif mode == "error":
    say(ok=False, error="Whisper needs the Metal GPU")
elif mode == "progress":
    for stage, fraction in [
        ("download", None),
        ("download", 0.5),
        ("download", 1.0),
        ("transcribe", None),
        ("transcribe", 0.25),
        ("transcribe", 1.0),
    ]:
        say(progress={"stage": stage, "fraction": fraction})
    say(ok=True, path="/exports/done.txt")
elif mode == "options":
    say(ok=True, path=json.dumps(options, sort_keys=True))
elif mode == "key":
    # Reversed, so that the server's masking of the key can't hide what arrived.
    key = os.environ.get("OPENROUTER_API_KEY", "")
    say(ok=True, path=json.dumps({"argv": sys.argv, "reversed": key[::-1]}))
elif mode == "keycrash":
    key = os.environ["OPENROUTER_API_KEY"]
    print(f"Authorization: Bearer {key}", file=sys.stderr)
    # One unbroken line, so that the server's cap on it cuts through a key.
    sys.stderr.write(key * 500)
    sys.exit(3)
elif mode == "keycyrillic":
    # One line whose two-byte letters make its length in bytes differ from that in characters.
    sys.stderr.buffer.write((os.environ["OPENROUTER_API_KEY"] + "ж" * 1025).encode())
    sys.exit(3)
elif mode == "mentions":
    say(ok=False, error="No Transcript is stored. Run `media-transcribe <Source> -m openrouter`.")
elif mode == "keyerror":
    say(ok=False, error=f"refused: {os.environ['OPENROUTER_API_KEY']}")
elif mode == "crash":
    for number in range(25):
        print(f"log line {number}", file=sys.stderr)
    sys.exit(3)
elif mode == "record":
    with tempfile.TemporaryDirectory() as folder:
        recording = Path(folder) / "recording.mp3"
        recording.write_bytes(b"private")
        (Path(options["out"]) / "recording").write_text(str(recording))
        time.sleep(300)
elif mode == "leftover":
    subprocess.Popen(["sleep", "8"])
    say(ok=True, path="/exports/done.txt")
elif mode == "bigline":
    sys.stderr.write("x" * 5_000_000)
    sys.stderr.flush()
    sys.exit(2)
elif mode in ("slow", "progressslow"):
    out = Path(options["out"])
    out.mkdir(parents=True, exist_ok=True)
    with (out / "starts").open("a") as starts:
        starts.write(f"{os.getpid()}\n")
    with (out / "models").open("a") as models:
        models.write(f"{options['model']}\n")
    if mode == "progressslow":
        say(progress={"stage": "download", "fraction": 0.5})
    while not (out / "release").exists():
        time.sleep(0.02)
    if mode == "progressslow":
        say(progress={"stage": "transcribe", "fraction": 1.0})
    say(ok=True, path="/exports/slow.txt")
else:
    grandchild = subprocess.Popen(["sleep", "300"])
    pids = Path(options["out"]) / "pids"
    pids.parent.mkdir(parents=True, exist_ok=True)
    pids.write_text(f"{os.getpid()} {grandchild.pid}")
    threading.Thread(target=child._exit_on_stdin_eof, daemon=True).start()
    time.sleep(300)
