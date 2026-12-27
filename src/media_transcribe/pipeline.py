"""Run a Source to its Transcript and an Export. The CLI and the MCP server both call this."""

import contextlib
import json
import math
import shutil
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path

from media_transcribe import cloud, export, library, sources, transcribe
from media_transcribe.errors import UserError
from media_transcribe.transcript import Segment, Transcript

# Media URLs in a resolved yt-dlp entry expire by wall-clock time, so a resolution this old
# (a laptop's sleep counts) is made again.
RERESOLVE_AFTER_SECONDS = 600.0

# A progress callback gets (stage, fraction). Stage is "download" (only for a URL) or
# "transcribe"; a Run that reuses a Transcript reports nothing. Fraction is a float from 0 to 1,
# or None while the stage has started but its size is unknown. Each stage ends with 1.0.
# "transcribe" fractions come from Whisper's own bar, so they follow the audio, or are the share
# of Chunks a Cloud model has done; the last one is 1.0, and the end event is sent once.
Progress = Callable[[str, float | None], None]

MODEL_FORMS = (
    f"{', '.join(transcribe.MODELS)}, {cloud.PREFIX} or {cloud.PREFIX}/<author>/<model> "
    f"(such as {cloud.PREFIX}/{cloud.DEFAULT_MODEL} or a name ending in :free)"
)


def check_model(model: str) -> str:
    """Return model if it names a local model or a Cloud model, else say what would."""
    if model in transcribe.MODELS or cloud.is_cloud_name(model):
        return model
    raise UserError(f"Unknown model {model!r}; accepted: {MODEL_FORMS}")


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
    """Get the Transcript of source, from the Library or from a model, and return its Export."""
    if shutil.which("ffmpeg") is None:
        how = (
            "brew install ffmpeg"
            if sys.platform == "darwin"
            else "install the ffmpeg package (on Debian or Ubuntu: sudo apt install ffmpeg)"
        )
        raise UserError(f"ffmpeg is required: {how}")
    language = language.lower() if language else None
    in_cloud = cloud.is_cloud_name(model)
    if language and in_cloud:
        language = cloud.canonical_language(language)
    resolved = sources.resolve(source, browser, item)
    resolved_at = time.time()
    lib = library.open_library()
    try:
        stored = None if force else _find(lib, resolved.key, model, language)
        if stored is not None:
            _say_reused(stored)
        else:
            if in_cloud:
                cloud.require_key()
            else:
                transcribe.require_local_model(model)
            with lib.run_lock(lambda: _say_waiting(in_cloud), cloud=in_cloud):
                if time.time() - resolved_at > RERESOLVE_AFTER_SECONDS:
                    resolved = _resolve_again(resolved, source, browser, item)
                if not force:
                    stored = _find(lib, resolved.key, model, language)
                if stored is not None:
                    _say_reused(stored)
                else:
                    name = cloud.full_name(model, language)
                    stored = _transcribe(
                        lib, resolved, source, name, language, progress, in_cloud=in_cloud
                    )
        return _write_export(stored, out, resolved.slug, with_json)
    finally:
        lib.close()


def export_stored(
    target: str,
    out: Path,
    *,
    model: str | None = None,
    browser: str | None = None,
    item: int = 1,
    with_json: bool = False,
) -> Path:
    """Write the Export of a stored Transcript without a Run; target is a Source or a Source key.

    A Source is resolved for its key only (no download); a Source key needs no network.
    Without a model the newest Transcript of the key is exported, and bare `openrouter`
    takes the newest one from any Cloud model.
    """
    if sources.is_key(target):
        key, slug = target, None
    else:
        resolved = sources.resolve(target, browser, item)
        key, slug = resolved.key, resolved.slug
    lib = library.open_library()
    try:
        stored = lib.find_model(key, None) if model is None else _find(lib, key, model, None)
        # One Export per Source: name it as a Run does, after the newest title stored.
        newest = lib.find_model(key, None)
    finally:
        lib.close()
    if stored is None:
        which, option = "", ""
        if model:
            named = {cloud.PREFIX: "a Cloud model"}.get(model, f"the model {model}")
            which, option = f" from {named}", f" -m {model}"
        raise UserError(
            f"No Transcript{which} is stored for {key}. "
            f"Run `media-transcribe <Source>{option}` first."
        )
    slug = slug or sources.slug_of_key(key, newest.title)
    return _write_export(stored, out, slug, with_json)


def list_transcripts() -> list[library.Stored]:
    """Every Transcript in the Library, newest first."""
    lib = library.open_library()
    try:
        return lib.list()
    finally:
        lib.close()


def _write_export(stored: library.Stored, out: Path, slug: str, with_json: bool) -> Path:
    path = export.write(stored, out, slug, with_json=with_json)
    if not with_json:
        # An Export left by an earlier Run would disagree with the .txt just written.
        path.with_suffix(".json").unlink(missing_ok=True)
    return path


def _say_waiting(in_cloud: bool) -> None:
    # The other Run may still be downloading, so say its kind, not what it is busy with.
    ahead = "a Cloud Run" if in_cloud else "a local Run"
    print(f"waiting for another Run to finish ({ahead})", file=sys.stderr)


def _find(
    lib: library.Library, key: str, model: str, language: str | None
) -> library.Stored | None:
    """The stored Transcript a Run returns: bare `openrouter` takes any Cloud model's."""
    if model == cloud.PREFIX:
        return lib.find_newest(key, prefix=f"{cloud.PREFIX}/", language=language)
    return lib.find(key, model=model, language=language)


def _say_reused(stored: library.Stored) -> None:
    print(
        f"Using the stored Transcript of {stored.title} ({stored.transcript.model}); "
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


@contextlib.contextmanager
def _stage(report: Progress, name: str) -> Iterator[Callable[[float | None], None]]:
    """Report the start of a stage, pass its fractions on, and end it with 1.0 once."""
    last: list[float | None] = [None]

    def update(fraction: float | None) -> None:
        last[0] = fraction
        report(name, fraction)

    report(name, None)
    yield update
    if last[0] != 1.0:
        report(name, 1.0)


def _media_root(lib: library.Library) -> Path:
    return lib.path.with_name(f"{lib.path.stem}-media")


def _media_folder(lib: library.Library, slug: str, *, in_cloud: bool) -> Path:
    """Where a Run downloads to. A local and a Cloud Run of one Source never share it."""
    if in_cloud:
        return _media_root(lib) / "cloud" / slug
    # A slug has no dot, so "cloud.local" is no other Source's; macOS folds "Cloud" to "cloud".
    return _media_root(lib) / ("cloud.local" if slug.casefold() == "cloud" else slug)


def _transcribe(
    lib: library.Library,
    resolved: sources.ResolvedSource,
    source: str,
    model: str,
    language: str | None,
    progress: Progress | None,
    *,
    in_cloud: bool,
) -> library.Stored:
    # Next to the Library, so a failed download is still there for the rerun to resume.
    folder = _media_folder(lib, resolved.slug, in_cloud=in_cloud)
    report = progress or (lambda stage, fraction: None)
    if isinstance(resolved, sources.ResolvedUrl):
        with _stage(report, "download") as update:
            media = sources.fetch(resolved, folder, update)
    else:
        media = sources.fetch(resolved, folder)
    print(f"Transcribing with {model}: {media.path.name}", file=sys.stderr)
    with _stage(report, "transcribe") as update:
        if in_cloud:
            transcript = _run_cloud(media.path, model, language, update, _between_bars(progress))
        else:
            transcript = transcribe.run(media.path, model=model, language=language, progress=update)
    stored = lib.store(resolved.key, source=source, title=media.title, transcript=transcript)
    if isinstance(resolved, sources.ResolvedUrl):
        shutil.rmtree(folder, ignore_errors=True)
    return stored


def _between_bars(progress: Progress | None) -> Callable[[str], None]:
    """Print a line about a Run in progress on stderr, on its own line."""

    def say(line: str) -> None:
        # A bar drawn in place, like the CLI's, is mid-line until it is closed.
        close = getattr(progress, "close", None)
        if close is not None:
            close()
        print(line, file=sys.stderr)

    return say


def _run_cloud(
    audio: Path,
    model: str,
    language: str | None,
    progress: Callable[[float], None],
    say: Callable[[str], None],
) -> Transcript:
    """Transcribe in the cloud and say on stderr what it cost, also when it fails after paying."""
    try:
        result = cloud.run(audio, model=model, language=language, progress=progress, say=say)
    except cloud.CloudError as error:
        if error.paid:
            say(_cost_line(error.cost, error.short))
        raise
    say(_cost_line(result.cost, result.short))
    return result.transcript


def _cost_line(cost: float | None, short: bool) -> str:
    if cost is None:
        return "Cost: unknown"
    return f"Cost: {'at least ' if short else ''}${cost:.4f}"


class Outcome(Enum):
    IMPORTED = "imported"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass(frozen=True)
class ImportSummary:
    imported: int
    skipped: int
    failed: int


def import_folder(folder: Path, *, browser: str | None = None) -> ImportSummary:
    """Move the old Transcript folders under `folder` into the Library; leave them untouched.

    An old folder is `<name>/transcript.json`; the text file beside it is not read. Each
    folder is reported on stderr, a bad one does not stop the rest, and the summary is last.
    """
    if not folder.is_dir():
        raise UserError(f"Not a folder: {folder}")
    lib = library.open_library()
    try:
        # The folder itself may be one old Transcript folder.
        if (folder / "transcript.json").exists():
            folders = [folder]
        else:
            media = _media_root(lib).name
            folders = sorted(
                p
                for p in folder.iterdir()
                if p.is_dir() and not p.name.startswith(".") and p.name != media
            )
        outcomes = [_import_one(lib, old, browser) for old in folders]
    finally:
        lib.close()
    summary = ImportSummary(*(outcomes.count(outcome) for outcome in Outcome))
    print(
        f"Import done: {summary.imported} imported, {summary.skipped} skipped, "
        f"{summary.failed} failed",
        file=sys.stderr,
    )
    return summary


def _import_one(lib: library.Library, old: Path, browser: str | None) -> Outcome:
    try:
        source, title, transcript, created_at = _read_old(old)
        key = sources.resolve_old(source, old.name, browser)
        if lib.find_model(key, transcript.model) is not None:
            print(f"{old.name}: already in the Library, skipped", file=sys.stderr)
            return Outcome.SKIPPED
        lib.store(key, source=source, title=title, transcript=transcript, created_at=created_at)
    except UserError as error:
        print(f"{old.name}: {error}", file=sys.stderr)
        return Outcome.FAILED
    print(f"{old.name}: imported as {key}", file=sys.stderr)
    return Outcome.IMPORTED


def _old_segment(raw: dict) -> Segment:
    start, end, text = raw["start"], raw["end"], raw["text"]
    for time_ in (start, end):
        if (
            isinstance(time_, bool)
            or not isinstance(time_, int | float)
            or not math.isfinite(time_)
        ):
            raise ValueError("segment times must be numbers")
    if not isinstance(text, str):
        raise TypeError("segment text must be a string")
    return Segment(start, end, text)


def _read_old(old: Path) -> tuple[str, str, Transcript, str]:
    """Read source, title, Transcript and date from an old folder's transcript.json.

    Both old shapes have these top-level fields: the whole Whisper result plus
    source/title/model, and the later one of source/title/model/language/segments.
    """
    path = old / "transcript.json"
    if not path.is_file():
        raise UserError("no transcript.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        segments = tuple(_old_segment(s) for s in data["segments"])
        source, model, language = data["source"], data["model"], data["language"]
        if not all(isinstance(v, str) and v for v in (source, model, language)):
            raise ValueError("source, model and language must be text")
        title = data.get("title") or old.name
        created = datetime.fromtimestamp(path.stat().st_mtime, UTC)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise UserError(f"can't read transcript.json ({type(error).__name__}: {error})") from error
    return (
        source,
        title,
        Transcript(segments, language.lower(), model),
        created.isoformat(timespec="seconds"),
    )
