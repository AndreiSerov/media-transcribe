"""The Library: every Transcript in one SQLite database. Only this module touches sqlite."""

import fcntl
import os
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from media_transcribe.errors import UserError
from media_transcribe.transcript import Segment, Stored, Transcript

ENV_VAR = "MEDIA_TRANSCRIBE_DB"
BUSY_TIMEOUT_MS = 30_000
# The project checkout, found from this file: everything runs through `uv` from a checkout.
DEFAULT_CHECKOUT = Path(__file__).resolve().parents[2]
_COLUMNS = "id, source_key, source, title, model, language, duration, created_at"

_SCHEMA = """
create table if not exists transcripts (
    id integer primary key,
    source_key text not null,
    source text not null,
    title text not null,
    model text not null,
    language text not null,
    duration real not null,
    created_at text not null,
    unique (source_key, model)
);
create table if not exists segments (
    transcript_id integer not null references transcripts(id) on delete cascade,
    idx integer not null,
    start real not null,
    end real not null,
    text text not null,
    primary key (transcript_id, idx)
);
"""


class Library:
    def __init__(self, path: Path) -> None:
        self.path = path
        try:
            # The connection timeout is the busy timeout: a writer waits instead of failing.
            self._db = sqlite3.connect(path, timeout=BUSY_TIMEOUT_MS / 1000)
            self._db.execute("pragma journal_mode = wal")
            self._db.execute("pragma foreign_keys = on")
            self._db.executescript(_SCHEMA)
        except sqlite3.Error as error:
            raise UserError(f"Can't open the Library at {path} ({ENV_VAR}): {error}") from error

    @contextmanager
    def run_lock(self, on_wait: Callable[[], None], *, cloud: bool = False) -> Iterator[None]:
        """Hold a machine-wide Run lock; wait for it.

        Cloud Runs take their own, so they queue among themselves and not behind Whisper.

        `flock` on a file next to the database: the OS frees it when the process dies.
        The file is never deleted and its content is unused. `on_wait` is called once,
        only when another process holds the lock.
        """
        # The Whisper lock keeps its name, so an older version running alongside still queues.
        # The cloud one doesn't end in ".lock", so it is no Library's Whisper lock.
        suffix = "lock.cloud" if cloud else "lock"
        lock_path = self.path.with_name(f"{self.path.name}.{suffix}")
        try:
            handle = lock_path.open("a")
        except OSError as error:
            raise UserError(f"Can't open the Run lock {lock_path}: {error}") from error
        with handle:
            try:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    on_wait()
                    fcntl.flock(handle, fcntl.LOCK_EX)
            except OSError as error:
                raise UserError(
                    f"The Library's folder doesn't support file locks ({error}). "
                    f"Point {ENV_VAR} at a file on a local disk."
                ) from error
            yield

    def close(self) -> None:
        self._db.close()

    def find(self, key: str, *, model: str, language: str | None) -> Stored | None:
        """The Transcript of this Source key and model, if its language is the one asked for.

        No language asked for matches whatever language Whisper detected.
        """
        row = self._db.execute(
            f"select {_COLUMNS} from transcripts where source_key = ? and model = ?",
            (key, model),
        ).fetchone()
        if row is None or (language is not None and row[5] != language):
            return None
        return self._load(row)

    def find_model(self, key: str, model: str | None) -> Stored | None:
        """The Transcript of this Source key from this model, or the newest when none is named."""
        if model is not None:
            return self.find(key, model=model, language=None)
        return self.find_newest(key, prefix="", language=None)

    def find_newest(self, key: str, *, prefix: str, language: str | None) -> Stored | None:
        """The newest Transcript of this Source key whose model starts with prefix.

        With a language, the newest one in that language.
        """
        row = self._db.execute(
            f"select {_COLUMNS} from transcripts where source_key = ? "
            "and substr(model, 1, length(?)) = ? and language = coalesce(?, language) "
            "order by created_at desc, id desc limit 1",
            (key, prefix, prefix, language),
        ).fetchone()
        return None if row is None else self._load(row)

    def store(
        self,
        key: str,
        *,
        source: str,
        title: str,
        transcript: Transcript,
        created_at: str | None = None,
    ) -> Stored:
        """Keep the Transcript, replacing one with the same Source key and model.

        `created_at` is for an import that keeps the old date; a Run leaves it to now.
        """
        duration = max((s.end for s in transcript.segments), default=0.0)
        created_at = created_at or datetime.now(UTC).isoformat(timespec="seconds")
        with self._db:
            self._db.execute(
                "delete from transcripts where source_key = ? and model = ?",
                (key, transcript.model),
            )
            cursor = self._db.execute(
                "insert into transcripts "
                "(source_key, source, title, model, language, duration, created_at) "
                "values (?, ?, ?, ?, ?, ?, ?)",
                (key, source, title, transcript.model, transcript.language, duration, created_at),
            )
            self._db.executemany(
                "insert into segments (transcript_id, idx, start, end, text)"
                " values (?, ?, ?, ?, ?)",
                [
                    (cursor.lastrowid, i, s.start, s.end, s.text)
                    for i, s in enumerate(transcript.segments)
                ],
            )
        return Stored(key, source, title, duration, created_at, transcript)

    def list(self) -> list[Stored]:
        rows = self._db.execute(
            f"select {_COLUMNS} from transcripts order by created_at desc, id desc"
        ).fetchall()
        return [self._load(row) for row in rows]

    def _load(self, row: tuple) -> Stored:
        id_, key, source, title, model, language, duration, created_at = row
        segments = self._db.execute(
            "select start, end, text from segments where transcript_id = ? order by idx", (id_,)
        ).fetchall()
        transcript = Transcript(tuple(Segment(*s) for s in segments), language, model)
        return Stored(key, source, title, duration, created_at, transcript)


def open_library(checkout: Path = DEFAULT_CHECKOUT) -> Library:
    """Open the Library, creating it when its folder exists; never a hidden second one."""
    return Library(_path(checkout))


def _path(checkout: Path) -> Path:
    named = os.environ.get(ENV_VAR)
    if named:
        path = Path(named).expanduser()
        if not path.parent.is_dir():
            raise UserError(f"{ENV_VAR} points into a folder that doesn't exist: {path.parent}")
        return path
    if (checkout / "pyproject.toml").is_file():
        folder = checkout / "transcripts"
        folder.mkdir(exist_ok=True)
        return folder / "library.db"
    raise UserError(
        f"No Library found: this isn't running from a project checkout. Set {ENV_VAR} "
        "to the path of the Library database."
    )
