"""Fetch a Source and transcribe it. The CLI and the MCP server both call this."""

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
    media = sources.fetch(source, out, browser, item)
    print(f"Transcribing with {model}: {media.path.name}", file=sys.stderr)
    return transcribe.run(
        media.path,
        media.folder,
        model=model,
        language=language,
        source=source,
        title=media.title,
    )
