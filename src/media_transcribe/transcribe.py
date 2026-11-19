"""Run Whisper locally and return the Transcript as a value."""

import contextlib
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from media_transcribe.errors import UserError

MODELS = {
    "tiny": "mlx-community/whisper-tiny",
    "turbo": "mlx-community/whisper-large-v3-turbo",
    "large-v3": "mlx-community/whisper-large-v3-mlx",
}


@dataclass(frozen=True)
class Segment:
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Transcript:
    segments: tuple[Segment, ...]
    language: str
    model: str


class TranscribeError(UserError):
    """Whisper could not run in this process."""


# Importing mlx.core a second time after it failed aborts the interpreter, which would kill
# a long-running MCP server, so a failed import is remembered instead of retried.
_metal_missing = False
# Two threads importing at once would both reach the failing import, so one at a time.
_import_lock = threading.Lock()


def run(audio: Path, *, model: str, language: str | None) -> Transcript:
    """Transcribe audio and return the Transcript. Nothing is written."""
    global _metal_missing
    no_metal = TranscribeError(
        "Whisper needs the Metal GPU, which this process can't reach. "
        "Run the media-transcribe MCP server outside the sandbox: Codex does that only "
        "for a trusted project, so trust this one (see the README)."
    )
    with _import_lock:
        if _metal_missing:
            raise no_metal
        try:
            # Imported here because mlx-whisper takes seconds to load and --help should not wait.
            import mlx_whisper
        except ImportError as error:
            if "No Metal device" not in str(error):
                raise
            _metal_missing = True
            raise no_metal from error

    # mlx-whisper prints the detected language to stdout, which is reserved for the Transcript path.
    with contextlib.redirect_stdout(sys.stderr):
        result = mlx_whisper.transcribe(
            str(audio),
            path_or_hf_repo=MODELS[model],
            language=language,
            # Without earlier text as a prompt, one misheard phrase cannot repeat in a loop.
            condition_on_previous_text=False,
            verbose=False,
        )
    segments = tuple(Segment(s["start"], s["end"], s["text"]) for s in result["segments"])
    return Transcript(segments, result["language"], model)
