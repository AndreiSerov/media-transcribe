"""Child-process entry: run one Pipeline Run for the MCP server.

`python -m media_transcribe.child '<json options>'`. Stdout is JSON Lines: progress events,
`{"progress": {"stage": ..., "fraction": ...}}`, then exactly one result line, `{"ok": true,
"path": ...}` or `{"ok": false, "error": ...}` for a UserError, with `"marker": ...` when the
error has one. Stderr is a log. The process exits when its stdin reaches EOF, which is how it
learns the MCP server died.
"""

import json
import os
import signal
import sys
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path

from media_transcribe import pipeline
from media_transcribe.errors import UserError


def _exit_on_stdin_eof() -> None:
    sys.stdin.buffer.read()  # blocks until the MCP server closes or loses its end of the pipe
    # Lead of its own group (the server starts it with start_new_session): take yt-dlp and
    # ffmpeg down too. Otherwise (run by hand) only this process.
    if os.getpgrp() == os.getpid():
        os.killpg(os.getpgrp(), signal.SIGKILL)
    os._exit(1)


# Seconds between two events of one stage, so a fast hook can't flood the pipe.
_PROGRESS_INTERVAL = 0.5


def _progress_writer(write: Callable[[dict], None]) -> Callable[[str, float | None], None]:
    """A pipeline progress callback that writes throttled events with `write`.

    The first event of a stage and its end (1.0) always go through; the others at most every
    _PROGRESS_INTERVAL per stage.
    """
    last: dict[str, float] = {}

    def report(stage: str, fraction: float | None) -> None:
        now = time.monotonic()
        if fraction != 1.0 and now - last.get(stage, -1e9) < _PROGRESS_INTERVAL:
            return
        last[stage] = now
        write({"progress": {"stage": stage, "fraction": fraction}})

    return report


def main(argv: list[str]) -> int:
    options = json.loads(argv[1])
    # The result line owns the original stdout. Fd 1 itself now points at the log, so C code and
    # subprocesses that write to it can't run into the result line either.
    result_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    threading.Thread(target=_exit_on_stdin_eof, daemon=True).start()
    result = os.fdopen(result_fd, "wb")

    def write(line: dict) -> None:
        result.write((json.dumps(line, ensure_ascii=False) + "\n").encode("utf-8"))
        result.flush()

    try:
        path = pipeline.run(
            options["source"],
            Path(options["out"]),
            model=options["model"],
            language=options["language"],
            browser=options["browser"],
            item=options["item"],
            force=options["force"],
            progress=_progress_writer(write),
        )
        line = {"ok": True, "path": str(path.resolve())}
    except UserError as error:
        line = {"ok": False, "error": str(error)}
        if error.marker:
            line["marker"] = error.marker
    write(line)
    result.close()
    return 0


if __name__ == "__main__":
    code = 1
    try:
        code = main(sys.argv)
    except BaseException:  # noqa: BLE001 - whatever ends the Run is logged, and the exit must be ours
        traceback.print_exc()
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        # The watcher thread is still blocked reading stdin, and a normal shutdown would abort.
        os._exit(code)
