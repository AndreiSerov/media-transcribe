import copy
import os
import shutil
from pathlib import Path
from typing import ClassVar

import pytest

from media_transcribe import sources, transcribe


@pytest.fixture
def has_ffmpeg(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: f"/bin/{name}")


@pytest.fixture(autouse=True)
def forget_missing_metal(monkeypatch):
    monkeypatch.setattr(transcribe, "_metal_missing", False)


@pytest.fixture
def ytdlp(monkeypatch):
    """Fake yt-dlp: returns `result` (copied per call), records options, writes source.m4a."""

    class Fake:
        result: ClassVar[dict] = {}
        error: ClassVar[Exception | None] = None
        built: ClassVar[list[dict]] = []
        partial: ClassVar[bool] = False

        def __init__(self, options):
            self.options = options
            Fake.built.append(options)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download):
            if Fake.error:
                raise Fake.error
            return copy.deepcopy(Fake.result)

        def download(self, urls):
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
    Fake.error = None
    Fake.partial = False
    monkeypatch.setattr(sources, "YoutubeDL", Fake)
    return Fake
