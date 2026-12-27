"""Fakes shared by the test modules."""

import importlib.abc
import json
import os
import sys
import types
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


RESULT = {"language": "ru", "segments": [{"start": 3725.9, "end": 3727.0, "text": "  Привет. "}]}


def fake_whisper(monkeypatch, transcribe_fn):
    monkeypatch.setitem(sys.modules, "mlx_whisper", types.SimpleNamespace(transcribe=transcribe_fn))


def fail_import(monkeypatch, message):
    asked = []

    class Finder(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path=None, target=None):
            if name == "mlx_whisper":
                asked.append(name)
                raise ImportError(message)

    monkeypatch.delitem(sys.modules, "mlx_whisper", raising=False)
    monkeypatch.setattr(sys, "meta_path", [Finder(), *sys.meta_path])
    return asked


def path_with_stub_ffmpeg(folder: Path) -> str:
    """A PATH for a child process that finds an ffmpeg which does nothing, in `folder`/bin."""
    bin_dir = folder / "bin"
    bin_dir.mkdir()
    ffmpeg = bin_dir / "ffmpeg"
    ffmpeg.write_text("#!/bin/sh\n")
    ffmpeg.chmod(0o755)
    return f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
