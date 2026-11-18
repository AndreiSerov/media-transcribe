import json
import shutil
import subprocess
import sys

import anyio
import pytest
from mcp import Client
from support import RESULT, fail_import, fake_whisper

from media_transcribe import mcp_server, transcribe


@pytest.fixture(autouse=True)
def has_ffmpeg(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: f"/bin/{name}")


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


def test_transcribing_a_local_file_returns_the_transcript_path(tmp_path, monkeypatch, audio):
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    out = tmp_path / "out"
    result = call("transcribe", {"source": str(audio), "model": "tiny", "out": str(out)})
    assert not result.is_error
    path = out / "call" / "transcript.txt"
    assert result.content[0].text == str(path)
    assert path.exists()


def test_out_defaults_to_transcripts_in_the_working_folder(tmp_path, monkeypatch, audio):
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    monkeypatch.chdir(tmp_path)
    result = call("transcribe", {"source": str(audio), "model": "tiny"})
    assert result.content[0].text == str(tmp_path / "transcripts" / "call" / "transcript.txt")


def test_a_source_error_is_a_tool_error_with_the_message(tmp_path):
    result = call("transcribe", {"source": "nope", "out": str(tmp_path)})
    assert result.is_error
    assert "Not an existing file or an http(s) URL: nope" in result.content[0].text


def test_a_missing_metal_device_is_a_tool_error_mentioning_metal(tmp_path, monkeypatch, audio):
    fail_import(monkeypatch, "[metal::load_device] No Metal device available.")
    result = call("transcribe", {"source": str(audio), "out": str(tmp_path / "out")})
    assert result.is_error
    assert "Metal" in result.content[0].text


def test_an_unknown_model_is_a_tool_error_naming_the_models(tmp_path, audio):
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
        [sys.executable, "-m", "media_transcribe.mcp_server"],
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
