"""The real HTTP sender of the cloud module, against servers on this machine."""

import select
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from media_transcribe import cli, cloud, pipeline

# Taken at import, before the autouse fixture replaces it for each test.
REAL_URLOPEN = cloud.urlopen


# Ends the trickling of a test's servers.
stop = threading.Event()


@pytest.fixture
def serve():
    servers = []
    stop.clear()

    def start(handle):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                handle(self)

            do_GET = do_POST

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_port}/"

    yield start
    stop.set()
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_is_an_error_and_nothing_follows_it(
    openrouter, ffmpeg, serve, tmp_path, monkeypatch, capsys, status
):
    seen = []

    def elsewhere(request):
        seen.append((request.command, request.headers.get("Authorization")))
        request.send_response(200)
        request.end_headers()
        request.wfile.write(b'{"text": "", "words": []}')

    target = serve(elsewhere).replace("127.0.0.1", "localhost")

    def redirect(request):
        request.send_response(status)
        request.send_header("Location", target)
        request.end_headers()

    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setattr(cloud, "urlopen", REAL_URLOPEN)
    monkeypatch.setattr(cloud, "URL", serve(redirect))
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    model = "openrouter/microsoft/mai-transcribe-2.5"
    assert cli.main([str(audio), "-o", str(tmp_path / "out"), "-m", model]) == 1
    assert seen == []
    assert f"OpenRouter answered {status}" in capsys.readouterr().err
    assert pipeline.list_transcripts() == []


def closed(connection):
    """Whether the client has closed its end of a server's connection."""
    try:
        readable = select.select([connection], [], [], 0)[0]
        return bool(readable) and connection.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):  # reset, or closed by the server after it saw the client go
        return True


def trickle(opening, still_open):
    """A handler that sends `opening` and then a byte every 50 ms, for at most 10 seconds.

    `still_open` gets, for each request, how many earlier ones the client still holds open.
    """
    connections = []

    def handle(request):
        request.close_connection = True
        still_open.append(sum(not closed(connection) for connection in connections))
        connections.append(request.connection)
        try:
            request.wfile.write(opening)
            for _ in range(200):
                if stop.wait(0.05):
                    break
                request.wfile.write(b" ")
        except OSError:
            pass

    return handle


@pytest.mark.parametrize(
    "opening",
    [
        b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n{",
        b"HTTP/1.1 503 Busy\r\nContent-Length: 100000\r\n\r\n{",
        b"HTTP/1.1 200 OK\r\nX-Slow:",
        b"HTTP/1.1",
    ],
    ids=["body", "error body", "header", "status line"],
)
def test_a_trickling_server_holds_a_request_only_up_to_the_limit(
    openrouter, ffmpeg, serve, tmp_path, monkeypatch, opening
):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(cloud, "urlopen", REAL_URLOPEN)
    still_open = []
    monkeypatch.setattr(cloud, "URL", serve(trickle(opening, still_open)))
    monkeypatch.setattr(cloud, "REQUEST_SECONDS", 0.3)
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    said, failed = [], []

    def run():
        # Not on the main thread, where no signal could end the wait.
        try:
            cloud.run(audio, model="openrouter/a/b", language=None, say=said.append)
        except cloud.CloudError as error:
            failed.append(str(error))

    thread = threading.Thread(target=run, daemon=True)
    started = time.monotonic()
    thread.start()
    thread.join(8)
    assert not thread.is_alive()
    assert time.monotonic() - started < 8
    assert len(said) == 3
    (message,) = failed
    assert "gave up after 3 retries" in message
    assert openrouter.pauses == [2, 4, 8]
    assert still_open == [0, 0, 0, 0]


def test_a_tls_handshake_that_never_ends_is_closed_at_the_limit(
    openrouter, ffmpeg, tmp_path, monkeypatch
):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(cloud, "urlopen", REAL_URLOPEN)
    monkeypatch.setattr(cloud, "REQUEST_SECONDS", 0.3)
    monkeypatch.setattr(cloud, "RETRY_PAUSES", ())
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    with socket.create_server(("127.0.0.1", 0)) as server:
        monkeypatch.setattr(cloud, "URL", f"https://127.0.0.1:{server.getsockname()[1]}/")
        with pytest.raises(cloud.CloudError, match="within 0.3 seconds"):
            cloud.run(audio, model="openrouter/a/b", language=None)
        connection, _ = server.accept()
        with connection:
            connection.settimeout(3)
            while connection.recv(4096):  # the client's hello, then the end
                pass


def test_the_limit_leaves_a_slow_uplink_time_for_a_chunk():
    # 15 minutes at 64 kbit/s is under 10 MB as base64: 300 seconds at 256 kbit/s.
    assert cloud.REQUEST_SECONDS >= 600
    assert cloud.TIMEOUT_SECONDS >= 300


def test_dropped_connections_are_retried_and_retry_after_is_read_from_a_real_answer(
    openrouter, ffmpeg, serve, tmp_path, monkeypatch
):
    ok = b"HTTP/1.1 200 OK\r\n"
    answers = [
        b"",  # closed without a word
        ok + b"Content-Length: 100\r\n\r\n{",  # cut short
        b"HTTP/1.1 429 Busy\r\nRetry-After: 11\r\nContent-Length: 0\r\n\r\n",
        ok + b'Retry-After: 12\r\n\r\n{"error": {"code": 503}}',
        ok + b'\r\n{"text": "", "words": []}',
    ]

    def handle(request):
        request.close_connection = True
        request.wfile.write(answers.pop(0))

    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(cloud, "urlopen", REAL_URLOPEN)
    monkeypatch.setattr(cloud, "URL", serve(handle))
    monkeypatch.setattr(cloud, "RETRY_PAUSES", (2, 4, 8, 16))
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    cloud.run(audio, model="openrouter/a/b", language=None)
    assert openrouter.pauses == [2, 4, 11, 12]
