"""Turn a local path or a URL into a media file on disk."""

import hashlib
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

from media_transcribe.errors import UserError


class SourceError(UserError):
    """The source could not be read; the message is meant for the user."""


@dataclass(frozen=True)
class Media:
    path: Path
    title: str


@dataclass(frozen=True)
class ResolvedFile:
    """A local file known by its content; its Media is the file itself, used in place.

    Source key: `file:<sha256 of the content>`.
    """

    key: str
    title: str
    slug: str  # the Export name: the title plus a short hash of the content
    path: Path


@dataclass(frozen=True)
class ResolvedUrl:
    """One Item of a URL, as yt-dlp described it; fetching downloads exactly this entry.

    Source key: `<extractor>:<media id>:<Item>`. The extractor is the part before the first
    ':' and the Item the part after the last ':'; the media id between them may hold ':', so
    a parser splits from both ends.
    """

    key: str
    title: str
    slug: str
    entry: dict = field(repr=False, compare=False)
    browser: str | None
    item: int


ResolvedSource = ResolvedFile | ResolvedUrl


def _slugify(title: str, media_id: str = "", max_length: int = 80) -> str:
    """Make an Export name, keeping Cyrillic and adding the id so episodes never collide."""
    slug = re.sub(r"[^\w]+", "-", title, flags=re.UNICODE).strip("-_")[:max_length].rstrip("-_")
    safe_id = re.sub(r"[^\w-]+", "", media_id)[:12]
    return "-".join(part for part in (slug, safe_id) if part) or "untitled"


def _build_options(browser: str | None, item: int, outtmpl: str | None = None) -> dict:
    options = {
        # The smallest video is enough when a site has no separate audio track.
        "format": "bestaudio/worst",
        "noplaylist": True,
        "playlist_items": str(item),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _QuietLogger(),
        # YouTube needs a JS runtime, and yt-dlp only enables deno by default.
        "js_runtimes": {"node": {}},
    }
    if browser:
        options["cookiesfrombrowser"] = (browser,)
    if outtmpl:
        options["outtmpl"] = {"default": outtmpl}
    return options


def _pick_entry(info: dict) -> dict:
    """Return the single media item from a yt-dlp result, which may wrap it in a playlist."""
    if "entries" not in info:
        return info
    entries = [entry for entry in info["entries"] if entry]
    if not entries:
        raise SourceError("No media found at this item number.")
    return entries[0]


def _pick_title(info: dict, entry: dict) -> str:
    # Boosty calls every video "Video"; yt-dlp keeps the post's title in alt_title.
    if entry.get("extractor_key") == "Boosty" and entry.get("alt_title"):
        return entry["alt_title"]
    return entry.get("title") or info.get("title") or "untitled"


def resolve(source: str, browser: str | None = None, item: int = 1) -> ResolvedSource:
    """Work out which Source this is without downloading anything."""
    local = Path(source).expanduser()
    if local.is_file():
        digest = _hash_file(local)
        return ResolvedFile(
            key="file:" + digest,
            title=local.stem,
            slug=_slugify(local.stem, digest),
            path=local.resolve(),
        )
    if not re.match(r"https?://", source):
        raise SourceError(f"Not an existing file or an http(s) URL: {source}")
    try:
        with YoutubeDL(_build_options(browser, item)) as ydl:
            info = ydl.extract_info(source, download=False)
    except DownloadError as error:
        raise SourceError(_explain(error, browser)) from error
    entry = _pick_entry(info)
    title = _pick_title(info, entry)
    count = info.get("playlist_count") or 0
    if count > 1:
        print(f"This link has {count} items; using item {item} (see --item).", file=sys.stderr)
    media_id = str(entry.get("id") or "")
    if not media_id:
        raise SourceError("The site gave no id for this media, so it can't be told apart.")
    extractor = entry.get("extractor_key") or info.get("extractor_key") or "unknown"
    entry_item = entry.get("playlist_index") or 1
    return ResolvedUrl(
        key=f"{extractor}:{media_id}:{entry_item}",
        title=title,
        slug=_slugify(title, media_id),
        entry=entry,
        browser=browser,
        item=item,
    )


def fetch(
    resolved: ResolvedSource,
    folder: Path,
    progress: Callable[[float | None], None] | None = None,
) -> Media:
    """Get the Media of a resolved Source: a URL is downloaded into folder, a file stays put.

    progress gets the fraction done (None when yt-dlp can't tell the size) as the download runs.
    """
    if isinstance(resolved, ResolvedFile):
        return Media(resolved.path, resolved.title)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        print(f"Downloading: {resolved.title}", file=sys.stderr)
        # Downloads the entry resolve saw, not a fresh extraction of the link. yt-dlp skips a
        # finished file and resumes a partial one, so reruns stay cheap.
        options = _build_options(resolved.browser, resolved.item, str(folder / "source.%(ext)s"))
        if progress is not None:
            options["progress_hooks"] = [_hook(progress)]
        with YoutubeDL(options) as ydl:
            ydl.process_ie_result(resolved.entry, download=True)
    except DownloadError as error:
        raise SourceError(_explain(error, resolved.browser)) from error
    return Media(_downloaded_file(folder), resolved.title)


def _hook(progress: Callable[[float | None], None]) -> Callable[[dict], None]:
    def hook(update: dict) -> None:
        # "finished" is per file (video and audio come apart), so only the caller knows the end.
        if update.get("status") == "downloading":
            total = update.get("total_bytes") or update.get("total_bytes_estimate")
            done = update.get("downloaded_bytes")
            progress(min(done / total, 1.0) if total and done is not None else None)

    return hook


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
    except OSError as error:
        raise SourceError(f"Can't read {path}: {error.strerror or error}") from error
    return digest.hexdigest()


def _downloaded_file(folder: Path) -> Path:
    files = [path for path in folder.glob("source.*") if path.suffix != ".part"]
    if not files:
        raise SourceError(f"The download finished without a file in {folder}")
    return max(files, key=lambda path: path.stat().st_mtime)


def _explain(error: DownloadError, browser: str | None) -> str:
    message = re.sub(r"^ERROR:\s*", "", str(error))
    if "cookies" in message.lower() and not browser:
        return f"{message}\nIf you have access, retry with --browser firefox."
    return message


class _QuietLogger:
    """Keep yt-dlp's output off the terminal; errors reach the user through SourceError."""

    def debug(self, message: str) -> None:
        pass

    def info(self, message: str) -> None:
        pass

    def warning(self, message: str) -> None:
        pass

    def error(self, message: str) -> None:
        pass
