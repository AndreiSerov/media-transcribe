"""Run a Source to its Transcript and an Export. The CLI and the MCP server both call this."""

import shutil
import sys
from pathlib import Path

from media_transcribe import export, library, sources, transcribe
from media_transcribe.errors import UserError


def run(
    source: str,
    out: Path,
    *,
    model: str = "turbo",
    language: str | None = None,
    browser: str | None = None,
    item: int = 1,
    with_json: bool = False,
    force: bool = False,
) -> Path:
    """Get the Transcript of source, from the Library or from Whisper, and return its Export."""
    if shutil.which("ffmpeg") is None:
        raise UserError("ffmpeg is required: brew install ffmpeg")
    resolved = sources.resolve(source, browser, item)
    lib = library.open_library()
    try:
        stored = None if force else lib.find(resolved.key, model=model, language=language)
        if stored is not None:
            print(
                f"Using the stored Transcript of {stored.title} ({model}); "
                "pass --force to transcribe it again.",
                file=sys.stderr,
            )
        else:
            stored = _transcribe(lib, resolved, source, model, language)
        return export.write(stored, out, resolved.slug, with_json=with_json)
    finally:
        lib.close()


def _transcribe(
    lib: library.Library,
    resolved: sources.ResolvedSource,
    source: str,
    model: str,
    language: str | None,
) -> library.Stored:
    # Next to the Library, so a failed download is still there for the rerun to resume.
    folder = lib.path.parent / "media" / resolved.slug
    media = sources.fetch(resolved, folder)
    print(f"Transcribing with {model}: {media.path.name}", file=sys.stderr)
    transcript = transcribe.run(media.path, model=model, language=language)
    lib.store(resolved.key, source=source, title=media.title, transcript=transcript)
    if isinstance(resolved, sources.ResolvedUrl):
        shutil.rmtree(folder, ignore_errors=True)
    stored = lib.find(resolved.key, model=model, language=None)
    assert stored is not None
    return stored
