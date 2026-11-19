"""Fetch a Source and transcribe it. The CLI and the MCP server both call this."""

import json
import shutil
import sys
from pathlib import Path

from media_transcribe import sources, transcribe
from media_transcribe.errors import UserError


def run(
    source: str,
    out: Path,
    *,
    model: str = "turbo",
    language: str | None = None,
    browser: str | None = None,
    item: int = 1,
) -> Path:
    """Fetch source into out, transcribe it and return the path of transcript.txt."""
    if shutil.which("ffmpeg") is None:
        raise UserError("ffmpeg is required: brew install ffmpeg")
    resolved = sources.resolve(source, browser, item)
    folder = out / resolved.slug
    media = sources.fetch(resolved, folder)
    print(f"Transcribing with {model}: {media.path.name}", file=sys.stderr)
    transcript = transcribe.run(media.path, model=model, language=language)
    return _write_folder(transcript, folder, source, media.title)


def _stamp(seconds: float) -> str:
    total = int(seconds)
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def _write_folder(transcript: transcribe.Transcript, folder: Path, source: str, title: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    text_path = folder / "transcript.txt"
    text_path.write_text(
        "".join(f"[{_stamp(s.start)}] {s.text.strip()}\n" for s in transcript.segments),
        encoding="utf-8",
    )
    saved = {
        "source": source,
        "title": title,
        "model": transcript.model,
        "language": transcript.language,
        "segments": [{"start": s.start, "end": s.end, "text": s.text} for s in transcript.segments],
    }
    (folder / "transcript.json").write_text(
        json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return text_path
