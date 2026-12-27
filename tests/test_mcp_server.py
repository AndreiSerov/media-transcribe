import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import anyio
import pytest
from conftest import KEY
from mcp import Client

from media_transcribe import mcp_server, pipeline

STUB = Path(__file__).parent / "stub_child.py"
FAKE_WHISPER = Path(__file__).parent / "fake_mlx_whisper_for_child"


@pytest.fixture(autouse=True)
def stub_child(monkeypatch):
    monkeypatch.setattr(mcp_server, "CHILD_COMMAND", [sys.executable, str(STUB)])


def call(tool, arguments):
    async def go():
        async with Client(mcp_server.server) as client:
            if tool is None:
                return await client.list_tools()
            return await client.call_tool(tool, arguments)

    return anyio.run(go)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A killed orphan stays a zombie until init reaps it, and kill(0) still finds it. Linux
    # tells which it is; macOS has no /proc and reaps at once.
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        # Reaped between the two looks on Linux, where every live process has an entry.
        return not Path("/proc").is_dir()
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


@pytest.mark.skipif(not Path("/proc").is_dir(), reason="alive() sees a zombie only through /proc")
def test_a_killed_process_that_nobody_has_reaped_yet_is_not_alive():
    process = subprocess.Popen(["sleep", "30"])
    try:
        assert alive(process.pid)
        process.kill()
        os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOWAIT)  # dead, not reaped
        assert not alive(process.pid)
    finally:
        process.kill()
        process.wait()


def wait_until(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return False


def read_pids(out):
    assert wait_until(lambda: (out / "pids").exists() and (out / "pids").read_text().count(" "))
    return [int(pid) for pid in (out / "pids").read_text().split()]


def test_the_server_offers_one_tool_that_requires_a_source():
    tools = call(None, None).tools
    assert [tool.name for tool in tools] == ["transcribe"]
    assert tools[0].input_schema["required"] == ["source"]
    assert {"out", "force"} <= set(tools[0].input_schema["properties"])
    assert "minutes" in tools[0].description
    assert "absolute" in tools[0].description
    assert "one at a time" in tools[0].description
    assert "retry" in tools[0].description


def test_the_result_line_gives_the_export_path():
    result = call("transcribe", {"source": "ok"})
    assert not result.is_error
    assert result.content[0].text == "/exports/done.txt"


def test_progress_lines_before_the_result_are_skipped():
    result = call("transcribe", {"source": "progress"})
    assert result.content[0].text == "/exports/done.txt"


def test_an_error_result_is_a_tool_error_with_the_message():
    result = call("transcribe", {"source": "error"})
    assert result.is_error
    assert "Whisper needs the Metal GPU" in result.content[0].text


def test_the_child_gets_every_option_and_an_absolute_out(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    arguments = {"source": "options", "model": "tiny", "language": "ru", "item": 3}
    arguments |= {"browser": "firefox", "force": True}
    seen = json.loads(call("transcribe", arguments).content[0].text)
    assert seen == {
        "source": "options",
        "out": str(tmp_path / "transcripts"),
        "model": "tiny",
        "language": "ru",
        "item": 3,
        "browser": "firefox",
        "force": True,
    }


def test_a_child_that_dies_without_a_result_gives_its_exit_code_and_last_20_log_lines():
    result = call("transcribe", {"source": "crash"})
    text = result.content[0].text
    assert result.is_error
    assert "exit code 3" in text
    assert "log line 24" in text and "log line 5" in text
    assert "log line 4" not in text


@pytest.mark.parametrize(
    "model",
    [
        "turbo",
        "large-v3",
        "tiny",
        "openrouter",
        "openrouter/x-ai/grok-stt-2.0",
        "openrouter/a/b:free",
    ],
)
def test_the_tool_accepts_the_cli_model_names_and_passes_them_on_unchanged(model):
    result = call("transcribe", {"source": "options", "model": model, "language": "KAT"})
    seen = json.loads(result.content[0].text)
    assert (seen["model"], seen["language"]) == (model, "KAT")


def test_the_default_model_stays_local():
    result = call("transcribe", {"source": "options"})
    assert json.loads(result.content[0].text)["model"] == "turbo"


@pytest.mark.parametrize("model", ["huge", "openrouter/x-ai", "x-ai/grok-stt-2.0"])
def test_a_wrong_model_name_is_a_tool_error_with_the_message_the_cli_gives(model):
    result = call("transcribe", {"source": "ok", "model": model})
    assert result.is_error
    message = f"Unknown model {model!r}; accepted: {pipeline.MODEL_FORMS}"
    assert message in result.content[0].text


def test_a_cancelled_call_kills_the_child_and_its_group(tmp_path):
    pids = []

    async def go():
        async with Client(mcp_server.server) as client, anyio.create_task_group() as tg:
            tg.start_soon(client.call_tool, "transcribe", {"source": "wait", "out": str(tmp_path)})
            await anyio.sleep(0.1)
            # The server still answers while the Run is going.
            assert (await client.list_tools()).tools
            pids.extend(await anyio.to_thread.run_sync(read_pids, tmp_path))
            tg.cancel_scope.cancel()

    anyio.run(go)
    assert wait_until(lambda: not any(alive(pid) for pid in pids))


def test_a_grandchild_left_after_the_child_exits_does_not_hold_the_call_up():
    start = time.monotonic()
    result = call("transcribe", {"source": "leftover"})
    assert result.content[0].text == "/exports/done.txt"
    assert time.monotonic() - start < 5


def test_a_huge_stderr_line_does_not_make_a_huge_error():
    result = call("transcribe", {"source": "bigline"})
    assert result.is_error
    assert "exit code 2" in result.content[0].text
    assert len(result.content[0].text) < 10_000


def test_options_too_big_for_the_command_line_are_a_tool_error_with_the_reason():
    result = call("transcribe", {"source": "x" * 5_000_000})
    assert result.is_error
    assert "too long" in result.content[0].text.lower()


def serve_with_stub(tmp_path):
    code = textwrap.dedent(
        f"""
        import sys
        from media_transcribe import mcp_server
        mcp_server.CHILD_COMMAND = [sys.executable, {str(STUB)!r}]
        mcp_server.main()
        """
    )
    return subprocess.Popen(
        [sys.executable, "-c", code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )


def send(process, message):
    process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
    process.stdin.flush()


def handshake(process):
    send(
        process,
        {
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "0"},
            },
        },
    )
    reply = json.loads(process.stdout.readline())
    send(process, {"method": "notifications/initialized"})
    return reply


def test_the_first_line_on_stdout_is_json_rpc(tmp_path):
    process = serve_with_stub(tmp_path)
    try:
        reply = handshake(process)
    finally:
        process.kill()
        process.wait()
    assert reply["jsonrpc"] == "2.0" and reply["id"] == 1
    assert "serverInfo" in reply["result"]


def test_killing_the_server_during_a_run_leaves_no_child(tmp_path):
    process = serve_with_stub(tmp_path)
    try:
        handshake(process)
        arguments = {"source": "wait", "out": str(tmp_path)}
        send(
            process,
            {
                "id": 2,
                "method": "tools/call",
                "params": {"name": "transcribe", "arguments": arguments},
            },
        )
        pids = read_pids(tmp_path)
        assert all(alive(pid) for pid in pids)
    finally:
        process.kill()
        process.wait()
    assert wait_until(lambda: not any(alive(pid) for pid in pids))


def test_the_server_process_does_not_import_whisper():
    code = (
        "import sys; from media_transcribe import mcp_server; "
        "sys.exit('mlx_whisper' in sys.modules or 'mlx' in sys.modules)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


@pytest.mark.parametrize("token", [None, "tok-1"])
def test_a_real_server_runs_a_real_child_pipeline_on_a_local_file(tmp_path, token):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "ffmpeg").write_text("#!/bin/sh\n")
    (bin_dir / "ffmpeg").chmod(0o755)
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["PYTHONPATH"] = str(FAKE_WHISPER)
    process = subprocess.Popen(
        [str(Path(sys.executable).parent / "media-transcribe-mcp")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        env=env,
    )
    try:
        handshake(process)
        arguments = {"source": str(audio), "model": "tiny", "out": str(tmp_path / "out")}
        params = {"name": "transcribe", "arguments": arguments}
        if token is not None:
            params["_meta"] = {"progressToken": token}
        send(process, {"id": 2, "method": "tools/call", "params": params})
        messages = []
        while "result" not in (message := json.loads(process.stdout.readline())):
            messages.append(message)
        reply = message
    finally:
        process.kill()
        process.wait()
    notifications = [m for m in messages if m.get("method") == "notifications/progress"]
    if token is None:
        assert notifications == []
    else:
        assert notifications and {m["params"]["progressToken"] for m in notifications} == {token}
    assert not reply["result"].get("isError")
    path = Path(reply["result"]["content"][0]["text"])
    assert path.parent == tmp_path / "out"
    assert path.read_text(encoding="utf-8") == "[01:02:05] Привет.\n"


async def slow_call(client, out, **extra):
    arguments = {"source": "slow", "out": str(out)} | extra
    return await client.call_tool("transcribe", arguments)


def starts(out):
    path = out / "starts"
    return [int(pid) for pid in path.read_text().split()] if path.exists() else []


def test_calls_for_the_same_run_share_one_child_and_get_the_same_path(tmp_path):
    results = []

    async def caller(client):
        results.append((await slow_call(client, tmp_path)).content[0].text)

    async def go():
        async with Client(mcp_server.server) as client, anyio.create_task_group() as tg:
            tg.start_soon(caller, client)
            await anyio.to_thread.run_sync(wait_until, lambda: starts(tmp_path))
            tg.start_soon(caller, client)
            await anyio.sleep(0.3)
            (tmp_path / "release").touch()

    anyio.run(go)
    assert results == ["/exports/slow.txt"] * 2
    assert len(starts(tmp_path)) == 1


def test_a_forced_call_joins_a_run_in_progress(tmp_path):
    results = []

    async def caller(client, **extra):
        results.append((await slow_call(client, tmp_path, **extra)).content[0].text)

    async def go():
        async with Client(mcp_server.server) as client, anyio.create_task_group() as tg:
            tg.start_soon(caller, client)
            await anyio.to_thread.run_sync(wait_until, lambda: starts(tmp_path))
            tg.start_soon(lambda: caller(client, force=True))
            await anyio.sleep(0.3)
            (tmp_path / "release").touch()

    anyio.run(go)
    assert results == ["/exports/slow.txt"] * 2
    assert len(starts(tmp_path)) == 1


def test_calls_that_differ_in_model_do_not_share_a_run(tmp_path):
    async def go():
        async with Client(mcp_server.server) as client, anyio.create_task_group() as tg:
            tg.start_soon(lambda: slow_call(client, tmp_path))
            tg.start_soon(lambda: slow_call(client, tmp_path, model="tiny"))
            await anyio.to_thread.run_sync(wait_until, lambda: len(starts(tmp_path)) == 2)
            (tmp_path / "release").touch()

    anyio.run(go)
    assert len(starts(tmp_path)) == 2


def test_cancelling_one_of_two_waiting_calls_keeps_the_run_for_the_other(tmp_path):
    results = []
    pids = []

    async def second(client):
        results.append((await slow_call(client, tmp_path)).content[0].text)

    async def go():
        async with Client(mcp_server.server) as client, anyio.create_task_group() as tg:
            with anyio.CancelScope() as first:
                tg.start_soon(second, client)
                await anyio.to_thread.run_sync(wait_until, lambda: starts(tmp_path))
                pids.extend(starts(tmp_path))
                async with anyio.create_task_group() as inner:
                    inner.start_soon(lambda: slow_call(client, tmp_path))
                    await anyio.sleep(0.3)
                    inner.cancel_scope.cancel()
            assert not first.cancelled_caught  # the other call's cancel stayed in its own scope
            await anyio.sleep(0.3)
            assert alive(pids[0])
            (tmp_path / "release").touch()

    anyio.run(go)
    assert results == ["/exports/slow.txt"]
    assert len(starts(tmp_path)) == 1


def test_cancelling_the_last_waiting_call_kills_the_child(tmp_path):
    pids = []

    async def go():
        async with Client(mcp_server.server) as client, anyio.create_task_group() as tg:
            tg.start_soon(lambda: slow_call(client, tmp_path))
            tg.start_soon(lambda: slow_call(client, tmp_path))
            await anyio.to_thread.run_sync(wait_until, lambda: starts(tmp_path))
            pids.extend(starts(tmp_path))
            await anyio.sleep(0.3)
            tg.cancel_scope.cancel()

    anyio.run(go)
    assert wait_until(lambda: not alive(pids[0]))


def test_a_finished_run_is_forgotten_so_the_next_identical_call_starts_a_child(tmp_path):
    (tmp_path / "release").touch()
    for _ in range(2):
        assert call("transcribe", {"source": "slow", "out": str(tmp_path)}).content[0].text
    assert len(starts(tmp_path)) == 2


def test_a_call_returns_while_another_run_is_in_progress(tmp_path):
    results = []

    async def go():
        async with Client(mcp_server.server) as client, anyio.create_task_group() as tg:
            tg.start_soon(lambda: slow_call(client, tmp_path))
            await anyio.to_thread.run_sync(wait_until, lambda: starts(tmp_path))
            with anyio.fail_after(5):
                results.append(await client.call_tool("transcribe", {"source": "ok"}))
            (tmp_path / "release").touch()

    anyio.run(go)
    assert results[0].content[0].text == "/exports/done.txt"


async def collect_progress(client, arguments, into):
    async def on_progress(progress, total, message):
        into.append((progress, total, message))

    return await client.call_tool("transcribe", arguments, progress_callback=on_progress)


def test_a_progress_token_gets_increasing_notifications_for_the_download_then_whisper():
    seen = []

    async def go():
        async with Client(mcp_server.server) as client:
            return await collect_progress(client, {"source": "progress"}, seen)

    result = anyio.run(go)
    assert result.content[0].text == "/exports/done.txt"
    values = [progress for progress, _, _ in seen]
    assert values == sorted(set(values)) and len(values) >= 4
    assert all(0 <= value <= 1 for value in values) and values[-1] == 1.0
    messages = [message for _, _, message in seen]
    assert "download" in messages[0]
    assert "transcribe" in messages[-1]
    first_transcribe = next(i for i, m in enumerate(messages) if "transcribe" in m)
    assert all("download" in m for m in messages[:first_transcribe])


def test_without_a_progress_token_the_result_is_the_same():
    result = call("transcribe", {"source": "progress"})
    assert not result.is_error
    assert result.content[0].text == "/exports/done.txt"


def test_calls_joined_to_one_run_each_get_progress_on_their_own_token(tmp_path):
    first, second = [], []

    async def go():
        async with Client(mcp_server.server) as client, anyio.create_task_group() as tg:
            arguments = {"source": "progressslow", "out": str(tmp_path)}
            tg.start_soon(lambda: collect_progress(client, arguments, first))
            await anyio.to_thread.run_sync(wait_until, lambda: starts(tmp_path))
            tg.start_soon(lambda: collect_progress(client, arguments, second))
            await anyio.sleep(0.3)
            (tmp_path / "release").touch()

    anyio.run(go)
    assert len(starts(tmp_path)) == 1
    assert len(first) == 2  # its event before the join, and the one after
    assert len(second) == 1  # only the one after
    assert second[0][0] == first[-1][0]


def test_whisper_start_is_announced_after_a_download():
    seen = []

    async def cb(p, t, m):
        seen.append(m)

    async def go():
        async with Client(mcp_server.server) as client:
            await client.call_tool("transcribe", {"source": "progress"}, progress_callback=cb)

    anyio.run(go)
    assert "transcribe started" in seen


def test_a_stage_that_is_not_a_string_is_not_a_notification():
    assert mcp_server._notification({"progress": {"stage": ["x"], "fraction": 0.5}}) is None


def test_a_call_with_a_browser_does_not_join_a_run_without_one(tmp_path):
    async def go():
        async with Client(mcp_server.server) as client, anyio.create_task_group() as tg:
            tg.start_soon(lambda: slow_call(client, tmp_path))
            tg.start_soon(lambda: slow_call(client, tmp_path, browser="firefox"))
            await anyio.to_thread.run_sync(wait_until, lambda: len(starts(tmp_path)) == 2)
            (tmp_path / "release").touch()

    anyio.run(go)
    assert len(starts(tmp_path)) == 2


def test_cancelling_a_run_does_not_cut_its_shielded_cleanup(monkeypatch):
    log = []

    async def fake(options, publish):
        try:
            await anyio.sleep(0.2)
            log.append("result")
            return "/p"
        finally:
            with anyio.CancelScope(shield=True):
                await anyio.sleep(0.5)
                log.append("cleaned")

    monkeypatch.setattr(mcp_server, "_run_child", fake)

    async def go():
        with anyio.move_on_after(0.4):
            await mcp_server._join_or_start(("n",), {})
        log.append("returned")

    anyio.run(go)
    assert log == ["result", "cleaned", "returned"]


def test_the_last_of_two_cancelled_calls_returns_after_child_and_grandchild_die(tmp_path):
    arguments = {"source": "wait", "out": str(tmp_path)}
    pids = []

    async def go():
        async with Client(mcp_server.server) as client:
            async with anyio.create_task_group() as tg:
                tg.start_soon(client.call_tool, "transcribe", arguments)
                tg.start_soon(client.call_tool, "transcribe", arguments)
                pids.extend(await anyio.to_thread.run_sync(read_pids, tmp_path))
                await anyio.sleep(0.3)
                tg.cancel_scope.cancel()
            # Both calls have returned: nothing may be left.
            pids.append([alive(pid) for pid in pids[:2]])

    anyio.run(go)
    assert pids[2] == [False, False]


def test_the_description_keeps_the_cloud_for_when_the_user_asked_for_it():
    text = " ".join(call(None, None).tools[0].description.split())
    assert "`openrouter/<author>/<model>`" in text
    assert "only when the user asked for it" in text
    assert "uploads the audio to OpenRouter" in text and "may keep it" in text
    assert "costs money" in text
    assert "OPENROUTER_API_KEY" in text
    assert "Runs of each kind, local or Cloud, go one at a time" in text


def test_the_key_reaches_the_child_through_the_environment_and_not_its_arguments(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    result = call("transcribe", {"source": "key", "model": "openrouter"})
    seen = json.loads(result.content[0].text)
    assert seen["reversed"] == KEY[::-1]
    assert not any(KEY in argument for argument in seen["argv"])


@pytest.mark.parametrize("source", ["keycrash", "keyerror"])
def test_a_key_that_the_child_leaks_is_masked_in_the_tool_error(monkeypatch, source):
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    result = call("transcribe", {"source": source})
    text = result.content[0].text
    assert result.is_error
    assert "***" in text
    # Not even a piece of it, as a cap on a long log line could leave.
    assert not any(KEY[start : start + 6] in text for start in range(len(KEY) - 5))


# A real child, with the machine and the edges of the cloud module faked inside it.
def real_child(setup):
    code = textwrap.dedent(setup) + textwrap.dedent(
        """
        import runpy
        runpy.run_module("media_transcribe.child", run_name="__main__", alter_sys=True)
        """
    )
    return [sys.executable, "-c", code]


@pytest.fixture
def local_file(tmp_path, monkeypatch):
    """A file to transcribe, with an ffmpeg that does nothing on the PATH."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "ffmpeg").write_text("#!/bin/sh\n")
    (bin_dir / "ffmpeg").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    return {"source": str(audio), "out": str(tmp_path / "out")}


NO_METAL = """
    from media_transcribe import transcribe
    transcribe.on_apple_silicon = lambda: False
"""


def test_a_missing_key_is_the_tool_error_text(local_file, monkeypatch):
    monkeypatch.setattr(mcp_server, "CHILD_COMMAND", real_child(NO_METAL))
    result = call("transcribe", local_file | {"model": "openrouter"})
    assert result.is_error
    assert "Set OPENROUTER_API_KEY to use a Cloud model." in result.content[0].text


def test_a_local_model_that_cannot_run_here_tells_the_agent_to_ask_the_user(
    local_file, monkeypatch
):
    monkeypatch.setattr(mcp_server, "CHILD_COMMAND", real_child(NO_METAL))
    result = call("transcribe", local_file)
    assert result.is_error
    text = result.content[0].text
    assert "The local model turbo needs a Mac with Apple Silicon." in text
    assert 'model="openrouter"' in text
    assert "Ask the user" in text and "costs money" in text


def test_other_errors_carry_no_advice_about_the_cloud():
    result = call("transcribe", {"source": "error"})
    assert "Ask the user" not in result.content[0].text


# Stands in for ffmpeg and OpenRouter in a real child. `answer` is completed by each test.
FAKE_CLOUD = """
    import io, json, os, subprocess
    from pathlib import Path
    from media_transcribe import cloud

    def to_mp3(command, **kwargs):
        Path(command[-1]).write_bytes(b"ID3")
        return subprocess.CompletedProcess(command, 0, b"", b"")

    def answer(request, timeout=None):
        key = os.environ["OPENROUTER_API_KEY"]
        assert request.get_header("Authorization") == f"Bearer {key}"
        words = [{"word": "Hello.", "start": 0.0, "end": 0.5}]
        return io.BytesIO(json.dumps({"words": words, "usage": {"cost": 0.01}}).encode())

    def fail(request, timeout=None):
        raise RuntimeError("boom")

    cloud.run_ffmpeg = to_mp3
"""


def test_a_cloud_run_through_a_real_child_returns_the_export(local_file, monkeypatch):
    setup = FAKE_CLOUD + "    cloud.urlopen = answer\n"
    monkeypatch.setattr(mcp_server, "CHILD_COMMAND", real_child(setup))
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    result = call("transcribe", local_file | {"model": "openrouter"})
    assert not result.is_error
    assert Path(result.content[0].text).read_text(encoding="utf-8") == "[00:00:00] Hello.\n"


def test_the_log_of_a_crashed_cloud_run_does_not_hold_the_key(local_file, monkeypatch):
    setup = FAKE_CLOUD + "    cloud.urlopen = fail\n"
    monkeypatch.setattr(mcp_server, "CHILD_COMMAND", real_child(setup))
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    result = call("transcribe", local_file | {"model": "openrouter"})
    assert result.is_error
    text = result.content[0].text
    assert "RuntimeError: boom" in text
    assert KEY not in text and "***" not in text


def test_a_key_cut_on_a_line_of_two_byte_letters_leaves_no_piece_in_the_log(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    result = call("transcribe", {"source": "keycyrillic"})
    text = result.content[0].text
    assert result.is_error and "жжж" in text
    assert not any(KEY[start : start + 6] in text for start in range(len(KEY) - 5))


def two_calls(out, first, second, *, children):
    """Make the second call while the first one's Run is going; return the models children got."""

    async def go():
        async with Client(mcp_server.server) as client, anyio.create_task_group() as tg:
            tg.start_soon(lambda: slow_call(client, out, **first))
            await anyio.to_thread.run_sync(wait_until, lambda: starts(out))
            tg.start_soon(lambda: slow_call(client, out, **second))
            if children == 2:
                await anyio.to_thread.run_sync(wait_until, lambda: len(starts(out)) == 2)
            else:
                await anyio.sleep(0.3)
            (out / "release").touch()

    anyio.run(go)
    return (out / "models").read_text().split()


FULL = "openrouter/microsoft/mai-transcribe-2.5"
SCRIBE = "openrouter/elevenlabs/scribe-v3"


@pytest.mark.parametrize(
    "first, second",
    [
        ({"model": "openrouter", "force": True}, {"model": FULL, "force": True}),
        ({"model": FULL, "force": True}, {"model": "openrouter", "force": True}),
        (
            {"model": "openrouter", "language": "ka", "force": True},
            {"model": SCRIBE, "language": "KAT", "force": True},
        ),
        ({"model": "openrouter", "language": "ka"}, {"model": "openrouter", "language": "KAT"}),
        ({"model": FULL, "language": "ka"}, {"model": FULL, "language": "KAT", "force": True}),
    ],
)
def test_one_cloud_request_named_in_two_ways_shares_a_run(tmp_path, first, second):
    # The child gets the agent's own name: the reuse rule of bare `openrouter` depends on it.
    assert two_calls(tmp_path, first, second, children=1) == [first["model"]]


@pytest.mark.parametrize(
    "first, second",
    [
        # Without force a bare call reuses any Cloud model's Transcript, a full name only its own.
        ({"model": "openrouter"}, {"model": FULL}),
        ({"model": "openrouter"}, {"model": FULL, "force": True}),
        ({"model": "openrouter", "force": True}, {"model": FULL}),
        ({"model": FULL, "force": True}, {"model": "openrouter"}),
        ({"model": "openrouter", "force": True}, {"model": SCRIBE, "force": True}),
        (
            {"model": "openrouter", "language": "ka", "force": True},
            {"model": FULL, "language": "ka", "force": True},
        ),
    ],
)
def test_cloud_calls_that_may_end_in_different_transcripts_do_not_share_a_run(
    tmp_path, first, second
):
    assert len(two_calls(tmp_path, first, second, children=2)) == 2


@pytest.mark.parametrize("error", ["OPENROUTER_API_KEY", "can't be sent"])
def test_a_missing_or_unusable_key_is_left_to_the_user(local_file, monkeypatch, error):
    monkeypatch.setattr(mcp_server, "CHILD_COMMAND", real_child(NO_METAL))
    if error == "can't be sent":
        monkeypatch.setenv("OPENROUTER_API_KEY", "ключ")
    result = call("transcribe", local_file | {"model": "openrouter"})
    text = result.content[0].text
    assert result.is_error and error in text
    assert "The user must set it in the MCP server's environment and restart the server" in text
    assert "don't look for the key yourself" in text


def test_the_advice_follows_the_kind_of_error_and_not_its_wording():
    result = call("transcribe", {"source": "mentions"})
    assert result.is_error
    assert "Ask the user" not in result.content[0].text


def test_a_key_with_a_byte_that_is_not_utf_8_does_not_fail_a_local_run(monkeypatch):
    # As os.environ gives it for the byte 0xff.
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-\udcff")
    result = call("transcribe", {"source": "ok"})
    assert not result.is_error, result.content[0].text


def test_a_cancelled_run_leaves_no_copy_of_the_recording_in_the_temporary_folder(tmp_path):
    note = tmp_path / "recording"
    paths = []

    async def go():
        async with Client(mcp_server.server) as client, anyio.create_task_group() as tg:
            arguments = {"source": "record", "out": str(tmp_path)}
            tg.start_soon(client.call_tool, "transcribe", arguments)
            await anyio.to_thread.run_sync(wait_until, lambda: note.exists() and note.read_text())
            paths.append(Path(note.read_text()))
            assert paths[0].exists()
            tg.cancel_scope.cancel()

    anyio.run(go)
    assert wait_until(lambda: not paths[0].parent.exists())
