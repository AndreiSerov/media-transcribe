import importlib.abc
import json
import subprocess
import sys
import time
from pathlib import Path

import anyio
import pytest
from mcp import Client
from support import RESULT, fail_import, fake_whisper

from media_transcribe import mcp_server, pipeline, transcribe


def call(tool, arguments):
    async def go():
        async with Client(mcp_server.server) as client:
            if tool is None:
                return await client.list_tools()
            return await client.call_tool(tool, arguments)

    return anyio.run(go)


@pytest.fixture
def audio(tmp_path):
    path = tmp_path / "call.mp3"
    path.write_bytes(b"x")
    return path


def test_the_server_offers_one_tool_that_requires_a_source():
    tools = call(None, None).tools
    assert [tool.name for tool in tools] == ["transcribe"]
    assert tools[0].input_schema["required"] == ["source"]
    assert "minutes" in tools[0].description
    assert "absolute" in tools[0].description


def test_transcribing_a_local_file_returns_the_transcript_path(
    has_ffmpeg, tmp_path, monkeypatch, audio
):
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    out = tmp_path / "out"
    result = call("transcribe", {"source": str(audio), "model": "tiny", "out": str(out)})
    assert not result.is_error
    path = Path(result.content[0].text)
    assert path.parent == out
    assert path.name.startswith("call-") and path.suffix == ".txt"
    assert path.read_text(encoding="utf-8") == "[01:02:05] Привет.\n"


def test_out_defaults_to_transcripts_in_the_working_folder(
    has_ffmpeg, tmp_path, monkeypatch, audio
):
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    monkeypatch.chdir(tmp_path)
    result = call("transcribe", {"source": str(audio), "model": "tiny"})
    path = Path(result.content[0].text)
    assert path.parent == tmp_path / "transcripts"
    assert path.exists()


def test_a_source_error_is_a_tool_error_with_the_message(has_ffmpeg, tmp_path):
    result = call("transcribe", {"source": "nope", "out": str(tmp_path)})
    assert result.is_error
    assert "Not an existing file or an http(s) URL: nope" in result.content[0].text


def test_a_missing_metal_device_is_a_tool_error_mentioning_metal(
    has_ffmpeg, tmp_path, monkeypatch, audio
):
    fail_import(monkeypatch, "[metal::load_device] No Metal device available.")
    result = call("transcribe", {"source": str(audio), "out": str(tmp_path / "out")})
    assert result.is_error
    assert "Metal" in result.content[0].text


def test_an_unknown_model_is_a_tool_error_naming_the_models(has_ffmpeg, tmp_path, audio):
    result = call("transcribe", {"source": str(audio), "model": "huge", "out": str(tmp_path)})
    assert result.is_error
    assert all(name in result.content[0].text for name in transcribe.MODELS)


def test_the_first_line_on_stdout_is_json_rpc():
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "0"},
        },
    }
    process = subprocess.Popen(
        [str(Path(sys.executable).parent / "media-transcribe-mcp")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        process.stdin.write(json.dumps(request) + "\n")
        process.stdin.flush()
        reply = json.loads(process.stdout.readline())
    finally:
        process.kill()
        process.wait()
    assert reply["jsonrpc"] == "2.0"
    assert reply["id"] == 1
    assert "serverInfo" in reply["result"]


def test_concurrent_calls_without_metal_import_mlx_once(has_ffmpeg, tmp_path, monkeypatch):
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"x")
    asked = []

    class Finder(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path=None, target=None):
            if name == "mlx_whisper":
                asked.append(name)
                time.sleep(0.3)
                raise ImportError("[metal::load_device] No Metal device available.")

    monkeypatch.delitem(sys.modules, "mlx_whisper", raising=False)
    monkeypatch.setattr(sys, "meta_path", [Finder(), *sys.meta_path])
    results = []

    async def go():
        async with Client(mcp_server.server) as client:

            async def one(i):
                arguments = {"source": str(audio), "out": str(tmp_path / f"o{i}")}
                results.append(await client.call_tool("transcribe", arguments))

            async with anyio.create_task_group() as tg:
                tg.start_soon(one, 1)
                tg.start_soon(one, 2)

    anyio.run(go)
    assert all(r.is_error for r in results)
    assert asked == ["mlx_whisper"]


def test_runs_go_one_at_a_time(tmp_path, monkeypatch):
    events = []

    def slow(*args, **kwargs):
        events.append("start")
        time.sleep(0.2)
        events.append("end")
        return tmp_path / "t.txt"

    monkeypatch.setattr(pipeline, "run", slow)

    async def go():
        async with Client(mcp_server.server) as client, anyio.create_task_group() as tg:
            for _ in range(2):
                tg.start_soon(client.call_tool, "transcribe", {"source": "s", "out": str(tmp_path)})

    anyio.run(go)
    assert events == ["start", "end", "start", "end"]


def test_the_server_answers_while_a_run_is_in_progress(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "run", lambda *a, **kw: (time.sleep(1), tmp_path / "t.txt")[1])
    elapsed = []

    async def go():
        async with Client(mcp_server.server) as client, anyio.create_task_group() as tg:
            start = time.monotonic()
            tg.start_soon(client.call_tool, "transcribe", {"source": "s", "out": str(tmp_path)})
            await anyio.sleep(0.1)
            await client.list_tools()
            elapsed.append(time.monotonic() - start)

    anyio.run(go)
    assert elapsed[0] < 0.5


def test_the_tool_passes_language_item_and_browser(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(
        pipeline, "run", lambda source, out, **kw: seen.update(kw) or tmp_path / "t.txt"
    )

    async def go():
        async with Client(mcp_server.server) as client:
            return await client.call_tool(
                "transcribe",
                {
                    "source": "s",
                    "language": "ru",
                    "item": 3,
                    "browser": "firefox",
                    "out": str(tmp_path),
                },
            )

    assert not anyio.run(go).is_error
    assert seen == {"model": "turbo", "language": "ru", "browser": "firefox", "item": 3}


def test_the_tool_description_says_runs_queue_and_a_retry_does_not_stop_one():
    description = call(None, None).tools[0].description
    assert "one at a time" in description
    assert "retry" in description
