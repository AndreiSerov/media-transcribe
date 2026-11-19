"""MCP server: lets an agent in a sandbox run a Transcript where Metal is available.

Stdout carries the protocol, so nothing in this process may print there. Each Run happens in a
child process (`media_transcribe.child`), so this server never imports Whisper, survives a crash
inside a Run, and leaves no child behind when it dies.
"""

import collections
import json
import os
import signal
import subprocess
import sys

import anyio
import anyio.abc
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from media_transcribe import transcribe

server = MCPServer("media-transcribe")
# One run at a time: they share the GPU, and a retried call must not start a second run.
_one_run = anyio.CapacityLimiter(1)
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
        "a retry does not stop an earlier run. The Export lands in `out`, which defaults to a "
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
    async with _one_run:
        return await _run_child(options)


async def _run_child(options: dict) -> str:
    result: dict | None = None
    tail: collections.deque[str] = collections.deque(maxlen=_STDERR_LINES)
    process = await anyio.open_process(
        [*CHILD_COMMAND, json.dumps(options)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )

    async def read_lines(stream: anyio.abc.ByteReceiveStream):
        buffer = b""
        async for chunk in stream:
            buffer += chunk
            *lines, buffer = buffer.split(b"\n")
            for line in lines:
                yield line.decode(errors="replace")
        if buffer:
            yield buffer.decode(errors="replace")

    async def read_stdout() -> None:
        nonlocal result
        async for line in read_lines(process.stdout):
            try:
                event = json.loads(line)
            except ValueError:
                continue
            # Other lines are progress events.
            if isinstance(event, dict) and "ok" in event:
                result = event

    async def read_stderr() -> None:
        async for line in read_lines(process.stderr):
            tail.append(line)

    try:
        async with anyio.create_task_group() as tg:
            tg.start_soon(read_stdout)
            tg.start_soon(read_stderr)
        await process.wait()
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
