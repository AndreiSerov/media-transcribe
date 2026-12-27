import copy
import io
import json
import math
import os
import shutil
import subprocess
from email.message import Message
from pathlib import Path
from typing import ClassVar
from urllib.error import HTTPError

import pytest
from support import load

from media_transcribe import cloud, sources, transcribe


@pytest.fixture(autouse=True)
def apple_silicon(monkeypatch):
    """Play a Mac with Apple Silicon, so the faked Whisper runs on any machine.

    A test of another machine replaces `on_apple_silicon` again. Child processes get the same
    from the `sitecustomize.py` next to their fake `mlx_whisper`.
    """
    monkeypatch.setattr(transcribe, "on_apple_silicon", lambda: True)


@pytest.fixture
def has_ffmpeg(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: f"/bin/{name}")


@pytest.fixture
def ytdlp(monkeypatch):
    """Fake yt-dlp: returns `result` (copied per call), records options, writes source.m4a."""

    class Fake:
        result: ClassVar[dict] = {}
        error: ClassVar[Exception | None] = None
        built: ClassVar[list[dict]] = []
        partial: ClassVar[bool] = False
        extractions: ClassVar[list[bool]] = []  # the `download` flag of each extract_info
        processed: ClassVar[list[dict]] = []  # the entries given to process_ie_result
        # Dicts handed to the progress hooks during a download, shaped like yt-dlp's own.
        progress: ClassVar[list[dict]] = []

        def __init__(self, options):
            self.options = options
            Fake.built.append(options)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download):
            Fake.extractions.append(download)
            if Fake.error:
                raise Fake.error
            result = copy.deepcopy(Fake.result)
            wanted = self.options.get("playlist_items")
            if wanted and not self.options.get("extract_flat") and "entries" in result:
                # Like yt-dlp: only the asked-for position of the list comes back.
                chosen = [
                    e for e in result["entries"] if e and str(e.get("playlist_index")) == wanted
                ]
                if chosen:
                    result["entries"] = chosen
            return result

        def process_ie_result(self, entry, download):
            assert download is True
            Fake.processed.append(entry)
            if Fake.error:
                raise Fake.error
            for update in Fake.progress:
                for hook in self.options.get("progress_hooks", []):
                    hook(dict(update))
            template = self.options["outtmpl"]["default"]
            finished = Path(template.replace("%(ext)s", "m4a"))
            finished.write_bytes(b"x")
            if Fake.partial:
                # Newer than the finished file, so only skipping .part keeps it out.
                part = Path(template.replace("%(ext)s", "m4a.part"))
                part.write_bytes(b"x")
                later = finished.stat().st_mtime + 60
                os.utime(part, (later, later))

    Fake.built = []
    Fake.extractions = []
    Fake.processed = []
    Fake.progress = []
    Fake.error = None
    Fake.partial = False
    monkeypatch.setattr(sources, "YoutubeDL", Fake)
    return Fake


@pytest.fixture(autouse=True)
def library_db(tmp_path_factory, monkeypatch):
    """Point every test at its own Library, so none can touch the real transcripts/ folder."""
    path = tmp_path_factory.mktemp("library") / "library.db"
    monkeypatch.setenv("MEDIA_TRANSCRIBE_DB", str(path))
    return path


KEY = "sk-or-test-0123456789"


@pytest.fixture(autouse=True)
def no_real_openrouter(monkeypatch):
    """No test sends a request or sees the machine's key; the `openrouter` fake replaces this."""
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    def refuse(*args, **kwargs):
        raise AssertionError("a test reached for the real OpenRouter")

    monkeypatch.setattr(cloud, "urlopen", refuse)


@pytest.fixture
def openrouter(monkeypatch):
    """Fake the HTTP call to OpenRouter, with a key set.

    It answers `answer` (a recorded response by default), or `status` with an error body.
    `answers`, when set, holds one answer (or an exception to raise) for each request in order.
    Nothing really waits before a retry: `pauses` holds the seconds asked for.
    """

    class Fake:
        answer: ClassVar[dict] = load("mai-transcribe-2.5.json")
        answers: ClassVar[list] = []
        status: ClassVar[int] = 200
        error: ClassVar[Exception | None] = None
        requests: ClassVar[list] = []  # the urllib requests, in order
        timeouts: ClassVar[list] = []
        pauses: ClassVar[list] = []

        @classmethod
        def sent(cls) -> list[dict]:
            return [json.loads(request.data) for request in cls.requests]

        @classmethod
        def open(cls, request, timeout=None):
            cls.requests.append(request)
            cls.timeouts.append(timeout)
            if cls.error:
                raise cls.error
            answer = cls.answers[len(cls.requests) - 1] if cls.answers else cls.answer
            if isinstance(answer, Exception):
                raise answer
            body = io.BytesIO(json.dumps(answer).encode())
            if cls.status >= 400:
                raise HTTPError(request.full_url, cls.status, "error", Message(), body)
            return body

    Fake.answer = load("mai-transcribe-2.5.json")
    Fake.answers = []
    Fake.status = 200
    Fake.error = None
    Fake.requests = []
    Fake.timeouts = []
    Fake.pauses = []
    monkeypatch.setattr(cloud, "urlopen", Fake.open)
    monkeypatch.setattr(cloud, "sleep", Fake.pauses.append)
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    return Fake


@pytest.fixture
def ffmpeg(monkeypatch, has_ffmpeg):
    """Fake the ffmpeg call: it records the command and writes the file named last.

    With `seconds` set that file is as long as the MP3 of such a recording: frames of 288 bytes
    and 36 ms, two more than the audio fills (seen with ffmpeg 9.0.2). Each holds its number.
    """

    class Fake:
        commands: ClassVar[list[list[str]]] = []
        returncode: ClassVar[int] = 0
        seconds: ClassVar[float | None] = None

        @classmethod
        def written(cls) -> bytes:
            if cls.seconds is None:
                return MP3
            frames = math.ceil(round(cls.seconds / 0.036, 6)) + 2
            return b"".join(n.to_bytes(4).ljust(288, b"-") for n in range(frames))

        @classmethod
        def run(cls, command, **kwargs):
            cls.commands.append(command)
            if cls.returncode == 0:
                Path(command[-1]).write_bytes(cls.written())
            return subprocess.CompletedProcess(
                command, cls.returncode, b"", b"noise\nsource.m4a: Invalid data found\n"
            )

    Fake.commands = []
    Fake.returncode = 0
    Fake.seconds = None
    monkeypatch.setattr(cloud, "run_ffmpeg", Fake.run)
    return Fake


MP3 = b"ID3 not really audio"
