"""Run Whisper locally and write the Transcript files."""

import contextlib
import json
import sys
import threading
from pathlib import Path

from media_transcribe.errors import UserError

MODELS = {
    "tiny": "mlx-community/whisper-tiny",
    "turbo": "mlx-community/whisper-large-v3-turbo",
    "large-v3": "mlx-community/whisper-large-v3-mlx",
}


class TranscribeError(UserError):
    """Whisper could not run in this process."""


# Importing mlx.core a second time after it failed aborts the interpreter, which would kill
# a long-running MCP server, so a failed import is remembered instead of retried.
_metal_missing = False
# Two threads importing at once would both reach the failing import, so one at a time.
_import_lock = threading.Lock()


def run(
    audio: Path,
    folder: Path,
    *,
    model: str,
    language: str | None,
    source: str,
    title: str,
) -> Path:
    """Transcribe audio, write the Transcript into folder and return the path of transcript.txt."""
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
    metadata = {"source": source, "title": title, "model": model}
    return _write_outputs(result, folder, metadata)


def _stamp(seconds: float) -> str:
    total = int(seconds)
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def _format_text(segments: list[dict]) -> str:
    return "".join(f"[{_stamp(s['start'])}] {s['text'].strip()}\n" for s in segments)


def _write_outputs(result: dict, folder: Path, metadata: dict) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    text_path = folder / "transcript.txt"
    text_path.write_text(_format_text(result["segments"]), encoding="utf-8")
    (folder / "transcript.json").write_text(
        json.dumps({**metadata, **result}, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return text_path
