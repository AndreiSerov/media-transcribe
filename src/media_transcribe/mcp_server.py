"""MCP server: lets an agent in a sandbox run a Transcript where Metal is available.

Stdout carries the protocol, so nothing in this process may print there. Each Run happens in a
child process (`media_transcribe.child`), so this server never imports Whisper, survives a crash
inside a Run, and leaves no child behind when it dies.
"""

import asyncio
import collections
import dataclasses
import json
import os
import re
import signal
import subprocess
import sys
from collections.abc import Callable

import anyio
import anyio.abc
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from media_transcribe import transcribe

server = MCPServer("media-transcribe")
# The seam: the command that starts a child, to which the options are appended as one JSON
# argument. Tests replace it with a stub script.
CHILD_COMMAND = [sys.executable, "-m", "media_transcribe.child"]
_STDERR_LINES = 20


@server.tool(
    name="transcribe",
    description=(
        "Transcribe a Source, a URL (YouTube, Boosty, podcast, RSS feed) or a local media "
        "path, with Whisper on this Mac and return the absolute path of the Export "
        "`.txt`. A run takes minutes. Runs queue and go one at a time, and "
        "a retry joins an earlier run for the same Source instead of starting another. The Export lands in `out`, which defaults to a "
        "`transcripts` folder in the MCP server's working folder; pass an absolute `out` "
        "inside your workspace if you need to read the files there. `force` transcribes "
        "again even when the Library already holds the Transcript."
    ),
)
async def transcribe_source(
    source: str,
    model: str = "turbo",
    language: str | None = None,
    item: int = 1,
    browser: str | None = None,
    out: str | None = None,
    force: bool = False,
) -> str:
    if model not in transcribe.MODELS:
        raise ToolError(f"Unknown model {model!r}; choose one of {', '.join(transcribe.MODELS)}")
    options = {
        "source": source,
        "out": os.path.abspath(out or "transcripts"),
        "model": model,
        "language": language,
        "item": item,
        "browser": browser,
        "force": force,
    }
    key = (source, model, language, item, options["out"])
    return await _join_or_start(key, options)


@dataclasses.dataclass(eq=False)
class _Run:
    """One Run in progress, shared by every call with the same key.

    The child is driven by a task of its own, so the call that started it can go away while
    others still wait. `listeners` is the fan-out of the child's progress events: each waiting
    call may add a callback, which is how a joined call receives events too.
    """

    key: tuple
    done: anyio.Event = dataclasses.field(default_factory=anyio.Event)
    waiters: int = 0
    path: str | None = None
    error: BaseException | None = None
    task: asyncio.Task | None = None
    listeners: list[Callable[[dict], None]] = dataclasses.field(default_factory=list)

    def publish(self, event: dict) -> None:
        for listener in list(self.listeners):
            listener(event)


_runs: dict[tuple, _Run] = {}


async def _join_or_start(key: tuple, options: dict) -> str:
    run = _runs.get(key)
    if run is None:
        run = _runs[key] = _Run(key)
        run.task = asyncio.create_task(_drive(run, options))
    run.waiters += 1
    try:
        await run.done.wait()
    finally:
        run.waiters -= 1
        if run.waiters == 0 and not run.done.is_set():
            # The last call left: forget the Run now, so a new call starts its own, and stop it.
            if _runs.get(key) is run:
                del _runs[key]
            assert run.task is not None
            run.task.cancel()
            # Leave only once the child's group is dead.
            with anyio.CancelScope(shield=True):
                await run.done.wait()
    if run.error is not None:
        raise run.error
    assert run.path is not None
    return run.path


async def _drive(run: _Run, options: dict) -> None:
    try:
        run.path = await _run_child(options, run.publish)
    except Exception as error:  # noqa: BLE001 - handed to every waiting call
        run.error = error
    finally:
        if _runs.get(run.key) is run:
            del _runs[run.key]
        run.done.set()


_LINE_BREAK = re.compile(rb"[\r\n]")
_PARTIAL_LINE_BYTES = 2048


async def _lines(stream: anyio.abc.ByteReceiveStream, *, keep: int | None = None):
    """Yield the non-empty lines of a stream, \\r counting as a line break.

    keep caps an unfinished line to its last bytes, so a stream with no line breaks can't grow
    without bound. Only the new chunk is searched for a break.
    """
    buffer = bytearray()
    async for chunk in stream:
        start = len(buffer)
        buffer += chunk
        while match := _LINE_BREAK.search(buffer, start):
            line = bytes(buffer[: match.start()])
            del buffer[: match.end()]
            start = 0
            if line:
                yield line.decode(errors="replace")
        if keep is not None and len(buffer) > keep:
            del buffer[:-keep]
        start = len(buffer)
    if buffer:
        yield bytes(buffer).decode(errors="replace")


async def _run_child(options: dict, publish: Callable[[dict], None]) -> str:
    result: dict | None = None
    tail: collections.deque[str] = collections.deque(maxlen=_STDERR_LINES)
    try:
        process = await anyio.open_process(
            [*CHILD_COMMAND, json.dumps(options)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as error:
        raise ToolError(f"Could not start the Run: {error.strerror or error}") from error

    async def read_stdout() -> None:
        nonlocal result
        async for line in _lines(process.stdout):
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if "ok" in event:
                result = event
            else:
                publish(event)

    async def read_stderr() -> None:
        async for line in _lines(process.stderr, keep=_PARTIAL_LINE_BYTES):
            tail.append(line)

    try:
        async with anyio.create_task_group() as tg:
            tg.start_soon(read_stdout)
            tg.start_soon(read_stderr)
            await process.wait()
            # A grandchild that outlived the child still holds the pipes open: end it, so
            # the readers see EOF.
            _kill_group(process.pid)
    finally:
        # A cancelled call must not leave its child running.
        with anyio.CancelScope(shield=True):
            if process.returncode is None:
                _kill_group(process.pid)
            if process.stdin is not None:
                await process.stdin.aclose()
            await process.wait()
            for stream in (process.stdout, process.stderr):
                if stream is not None:
                    await stream.aclose()

    if result is None:
        log = "\n".join(tail)
        raise ToolError(f"The Run ended without a result (exit code {process.returncode}).\n{log}")
    if not result["ok"]:
        raise ToolError(str(result["error"]))
    return str(result["path"])


def _kill_group(pid: int) -> None:
    # The child leads its own process group, so this reaches yt-dlp and ffmpeg too.
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
