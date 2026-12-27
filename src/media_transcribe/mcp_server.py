"""MCP server: lets an agent start a Run outside its sandbox.

A local model needs the Metal GPU, and a Cloud model needs the network and the OpenRouter key;
the Run gets what this server's process has.

Stdout carries the protocol, so nothing in this process may print there. Each Run happens in a
child process (`media_transcribe.child`), so this server never imports Whisper, survives a crash
inside a Run, and leaves no child behind when it dies.
"""

import asyncio
import collections
import dataclasses
import json
import math
import os
import re
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable

import anyio
import anyio.abc
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from media_transcribe import cloud, pipeline, transcribe
from media_transcribe.errors import UserError

server = MCPServer("media-transcribe")
# The seam: the command that starts a child, to which the options are appended as one JSON
# argument. Tests replace it with a stub script.
CHILD_COMMAND = [sys.executable, "-m", "media_transcribe.child"]
_STDERR_LINES = 20
# What an agent is told after an error of a kind, by the marker in the child's result line.
_AGENT_NOTES = {
    transcribe.NoLocalModelError.marker: (
        f'In this tool that is model="{cloud.PREFIX}". Ask the user before using it: it '
        "uploads the audio to OpenRouter and costs money."
    ),
    cloud.KeyUnusableError.marker: (
        "The user must set it in the MCP server's environment and restart the server; don't "
        "look for the key yourself."
    ),
}


@server.tool(
    name="transcribe",
    description=(
        "Transcribe a Source, a URL (YouTube, Boosty, podcast, RSS feed) or a local media "
        "path, and return the absolute path of the Export `.txt`. `model` is a local model, "
        "`turbo` (default), `large-v3` or `tiny`, run with Whisper on this machine, or a "
        "Cloud model, `openrouter` or `openrouter/<author>/<model>`. Use a Cloud model only "
        "when the user asked for it: it uploads the audio to OpenRouter and a provider that "
        "may keep it, and it costs money. Bare `openrouter` without `language` knows only 25 "
        "European languages and writes nonsense for others, so pass `language` for speech in "
        "another one, such as `zh`. If a local model can't run here, ask the user "
        "instead of switching yourself. A Cloud model needs OPENROUTER_API_KEY in the MCP "
        "server's environment; never pass a key as an argument. A Run takes minutes. Runs "
        "of each kind, local or Cloud, go one at a time, and a retry joins a Run in progress "
        "instead of starting another, when its Source, model, language, Item, browser and "
        "`out` match too. The Export lands in `out`, which defaults to a `transcripts` "
        "folder in the MCP server's working folder; pass an absolute `out` inside your "
        "workspace if you need to read the files there. `force` transcribes again even when "
        "the Library already holds the Transcript. With a progress token the call reports "
        "progress from 0 to 1 and a message naming the stage: the download (a URL only) "
        "covers 0 to 0.29 and the transcription 0.3 to 1."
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
    ctx: Context | None = None,
) -> str:
    try:
        pipeline.check_model(model)
    except UserError as error:
        raise ToolError(str(error)) from None
    options = {
        "source": source,
        "out": os.path.abspath(out or "transcripts"),
        "model": model,
        "language": language,
        "item": item,
        "browser": browser,
        "force": force,
    }
    # Two calls share a Run only when it gives both what each asked for. A Cloud Run keeps one
    # code per language, so calls that differ only in the code are the same. Bare `openrouter`
    # and the full name it stands for are not: without `force` the bare one returns any Cloud
    # model's stored Transcript, the full name only its own. With `force` both transcribe with
    # that model, so they share by `forced_as`. A call kept apart and not forced looks in the
    # Library again once it has waited for the lock.
    code, forced_as = language, None
    if cloud.is_cloud_name(model):
        code = cloud.canonical_language(language) if language else None
        if force:
            full = cloud.full_name(model, code)
            forced_as = (source, full, code, item, browser, options["out"])
    key = (source, model, code, item, browser, options["out"])
    return await _join_or_start(key, options, ctx, forced_as)


@dataclasses.dataclass(eq=False)
class _Run:
    """One Run in progress, shared by every call with the same key.

    The child is driven by a task of its own, so the call that started it can go away while
    others still wait. `listeners` is the fan-out of the child's progress events: each waiting
    call may add a callback, which is how a joined call receives events too.
    """

    key: tuple
    # For a forced Cloud Run, the key with the full model name in place of the one asked for.
    forced_as: tuple | None = None
    done: anyio.Event = dataclasses.field(default_factory=anyio.Event)
    waiters: int = 0
    path: str | None = None
    error: Exception | None = None
    task: asyncio.Task | None = None
    # Entered by the driver. The last waiter cancels it, which (unlike Task.cancel) leaves the
    # shielded clean-up of the child alone.
    scope: anyio.CancelScope = dataclasses.field(default_factory=anyio.CancelScope)
    listeners: list[Callable[[dict], None]] = dataclasses.field(default_factory=list)

    def publish(self, event: dict) -> None:
        for listener in list(self.listeners):
            listener(event)


_runs: dict[tuple, _Run] = {}


# Where each stage sits on the 0..1 scale of a progress notification. The transcription, by
# Whisper or a Cloud model, gets the larger share; a local file has no download, so its scale
# starts at the end of that stage's share. Download ends just below where the transcription
# starts, so that start still grows the value.
_STAGE_RANGE = {"download": (0.0, 0.29), "transcribe": (0.3, 1.0)}


def _notification(event: dict) -> tuple[float, str] | None:
    """The progress value and message for a child's progress event, None if it isn't one."""
    detail = event.get("progress")
    if not isinstance(detail, dict):
        return None
    stage, fraction = detail.get("stage"), detail.get("fraction")
    if not isinstance(stage, str) or stage not in _STAGE_RANGE:
        return None
    low, high = _STAGE_RANGE[stage]
    if not isinstance(fraction, int | float):
        return low, f"{stage} started"
    fraction = min(max(float(fraction), 0.0), 1.0)
    return round(low + (high - low) * fraction, 3), f"{stage} {fraction:.0%}"


async def _forward_progress(events: anyio.abc.ObjectReceiveStream, ctx: Context) -> None:
    sent = -1.0
    warned = False
    async for event in events:
        notification = _notification(event)
        # A client may drop a value that doesn't grow, and a joined call can see a repeat.
        if notification is None or notification[0] <= sent:
            continue
        sent = notification[0]
        try:
            await ctx.report_progress(sent, 1.0, notification[1])
        except Exception as error:  # noqa: BLE001 - a courtesy: a broken one must not fail the Run
            if not warned:
                warned = True
                print(f"Progress notification failed: {error!r}", file=sys.stderr)


async def _join_or_start(
    key: tuple, options: dict, ctx: Context | None = None, forced_as: tuple | None = None
) -> str:
    run = _runs.get(key)
    if run is None and forced_as is not None:
        run = next((other for other in _runs.values() if other.forced_as == forced_as), None)
    if run is None:
        run = _runs[key] = _Run(key, forced_as)
        run.task = asyncio.create_task(_drive(run, options))
    run.waiters += 1
    try:
        await _wait(run, ctx)
    finally:
        run.waiters -= 1
        if run.waiters == 0 and not run.done.is_set():
            # The last call left: forget the Run now, so a new call starts its own, and stop it.
            if _runs.get(run.key) is run:
                del _runs[run.key]
            assert run.task is not None
            run.scope.cancel()
            # Leave only once the child's group is dead.
            with anyio.CancelScope(shield=True):
                await run.done.wait()
    if run.error is not None:
        raise run.error
    assert run.path is not None
    return run.path


async def _wait(run: _Run, ctx: Context | None) -> None:
    """Wait for the Run, passing its progress events to this call's client as notifications."""
    if ctx is None:
        await run.done.wait()
        return
    send, receive = anyio.create_memory_object_stream[dict](math.inf)
    run.listeners.append(send.send_nowait)
    try:
        async with anyio.create_task_group() as tg:
            tg.start_soon(_forward_progress, receive, ctx)
            try:
                await run.done.wait()
            finally:
                run.listeners.remove(send.send_nowait)
                # Closing ends the forwarder after it has sent what is queued, which is
                # before the result goes out.
                send.close()
    finally:
        receive.close()


async def _drive(run: _Run, options: dict) -> None:
    try:
        with run.scope:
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


def _mask_key(text: str) -> str:
    """text with the OpenRouter key starred out, at the same length, so a cap on it still holds."""
    key = os.environ.get(cloud.KEY_VARIABLE, "").strip()
    return text.replace(key, "*" * len(key)) if key else text


async def _run_child(options: dict, publish: Callable[[dict], None]) -> str:
    # The child is killed, not asked to end, so it can't clear its temporary files, which hold
    # the recording: it gets a folder that goes once it is dead. The short name keeps room for
    # a Unix socket path inside.
    with tempfile.TemporaryDirectory(prefix="mt-", ignore_cleanup_errors=True) as tmp:
        return await _child_result(options, tmp, publish)


async def _child_result(options: dict, tmp: str, publish: Callable[[dict], None]) -> str:
    result: dict | None = None
    tail: collections.deque[str] = collections.deque(maxlen=_STDERR_LINES)
    try:
        process = await anyio.open_process(
            [*CHILD_COMMAND, json.dumps(options)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            env={**os.environ, "TMPDIR": tmp},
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
        # A cap can cut through a key and leave a piece that no longer matches. Keeping one
        # key's length more, then masking and cutting again, drops that piece.
        keep = _PARTIAL_LINE_BYTES + len(os.fsencode(os.environ.get(cloud.KEY_VARIABLE, "")))
        async for line in _lines(process.stderr, keep=keep):
            # Cut by bytes, as the cap above does: a cut by characters would spare the piece.
            masked = _mask_key(line).encode()
            tail.append(masked[-_PARTIAL_LINE_BYTES:].decode(errors="replace"))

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
        error = _mask_key(str(result["error"]))
        if note := _AGENT_NOTES.get(result.get("marker")):
            error = f"{error} {note}"
        raise ToolError(error)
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
