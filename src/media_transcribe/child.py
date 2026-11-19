"""Child-process entry: run one Pipeline Run for the MCP server.

`python -m media_transcribe.child '<json options>'`. Stdout is JSON Lines: later progress
events, then exactly one result line, `{"ok": true, "path": ...}` or `{"ok": false, "error": ...}`
for a UserError. Stderr is a log. The process exits when its stdin reaches EOF, which is how it
learns the MCP server died.
"""

import json
import os
import signal
import sys
import threading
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


def main(argv: list[str]) -> int:
    options = json.loads(argv[1])
    # The result line owns stdout, so anything else that prints goes to the log.
    result_stream = sys.stdout
    sys.stdout = sys.stderr
    threading.Thread(target=_exit_on_stdin_eof, daemon=True).start()
    try:
        path = pipeline.run(
            options["source"],
            Path(options["out"]),
            model=options.get("model", "turbo"),
            language=options.get("language"),
            browser=options.get("browser"),
            item=options.get("item", 1),
            force=options.get("force", False),
        )
        line = {"ok": True, "path": str(path.resolve())}
    except UserError as error:
        line = {"ok": False, "error": str(error)}
    result_stream.write(json.dumps(line, ensure_ascii=False) + "\n")
    result_stream.flush()
    return 0


if __name__ == "__main__":
    code = main(sys.argv)
    sys.stderr.flush()
    # The watcher thread is still blocked reading stdin, and a normal shutdown would abort on it.
    os._exit(code)
