"""Run a Source to its Transcript and an Export. The CLI and the MCP server both call this."""

import shutil
import sys
import time
from collections.abc import Callable
from pathlib import Path

from media_transcribe import export, library, sources, transcribe
from media_transcribe.errors import UserError

# Media URLs in a resolved yt-dlp entry expire by wall-clock time, so a resolution this old
# (a laptop's sleep counts) is made again.
RERESOLVE_AFTER_SECONDS = 600.0

# A progress callback gets (stage, fraction). Stage is "download" (only for a URL) or
# "transcribe"; a Run that reuses a Transcript reports nothing. Fraction is a float from 0 to 1,
# or None while the stage has started but its size is unknown. Each stage ends with 1.0.
# Whisper gives no fractions, so "transcribe" is only (None) at the start and 1.0 at the end.
Progress = Callable[[str, float | None], None]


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
    progress: Progress | None = None,
) -> Path:
    """Get the Transcript of source, from the Library or from Whisper, and return its Export."""
    if shutil.which("ffmpeg") is None:
        raise UserError("ffmpeg is required: brew install ffmpeg")
    language = language.lower() if language else None
    resolved = sources.resolve(source, browser, item)
    resolved_at = time.time()
    lib = library.open_library()
    try:
        stored = None if force else lib.find(resolved.key, model=model, language=language)
        if stored is not None:
            _say_reused(stored, model)
        else:
            with lib.run_lock(lambda: print("waiting for another Run", file=sys.stderr)):
                if time.time() - resolved_at > RERESOLVE_AFTER_SECONDS:
                    resolved = _resolve_again(resolved, source, browser, item)
                if not force:
                    stored = lib.find(resolved.key, model=model, language=language)
                if stored is not None:
                    _say_reused(stored, model)
                else:
                    stored = _transcribe(lib, resolved, source, model, language, progress)
        path = export.write(stored, out, resolved.slug, with_json=with_json)
        if not with_json:
            # An Export left by an earlier Run would disagree with the .txt just written.
            path.with_suffix(".json").unlink(missing_ok=True)
        return path
    finally:
        lib.close()


def _say_reused(stored: library.Stored, model: str) -> None:
    print(
        f"Using the stored Transcript of {stored.title} ({model}); "
        "pass --force to transcribe it again.",
        file=sys.stderr,
    )


def _resolve_again(
    resolved: sources.ResolvedSource, source: str, browser: str | None, item: int
) -> sources.ResolvedSource:
    fresh = sources.resolve(source, browser, item)
    if fresh.key != resolved.key:
        print(
            f"The Source changed while waiting ({resolved.key} is now {fresh.key}); "
            "using the new one.",
            file=sys.stderr,
        )
    return fresh


def _transcribe(
    lib: library.Library,
    resolved: sources.ResolvedSource,
    source: str,
    model: str,
    language: str | None,
    progress: Progress | None,
) -> library.Stored:
    # Next to the Library, so a failed download is still there for the rerun to resume.
    folder = lib.path.with_name(f"{lib.path.stem}-media") / resolved.slug
    report = progress or (lambda stage, fraction: None)
    if isinstance(resolved, sources.ResolvedUrl):
        report("download", None)
        media = sources.fetch(resolved, folder, lambda fraction: report("download", fraction))
        report("download", 1.0)
    else:
        media = sources.fetch(resolved, folder)
    print(f"Transcribing with {model}: {media.path.name}", file=sys.stderr)
    report("transcribe", None)
    transcript = transcribe.run(media.path, model=model, language=language)
    report("transcribe", 1.0)
    stored = lib.store(resolved.key, source=source, title=media.title, transcript=transcript)
    if isinstance(resolved, sources.ResolvedUrl):
        shutil.rmtree(folder, ignore_errors=True)
    return stored
