"""The real HTTP sender of the cloud module, against servers on this machine."""

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from media_transcribe import cli, cloud, pipeline

# Taken at import, before the autouse fixture replaces it for each test.
REAL_URLOPEN = cloud.urlopen


@pytest.fixture
def serve():
    servers = []

    def start(handle):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                handle(self)

            do_GET = do_POST

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_port}/"

    yield start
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
