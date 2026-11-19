"""The Library: every Transcript in one SQLite database. Only this module touches sqlite."""

import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from media_transcribe.errors import UserError
from media_transcribe.transcript import Segment, Stored, Transcript

ENV_VAR = "MEDIA_TRANSCRIBE_DB"
BUSY_TIMEOUT_MS = 30_000
# The project checkout, found from this file: everything runs through `uv` from a checkout.
_CHECKOUT = Path(__file__).resolve().parents[2]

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
        self._db = sqlite3.connect(path, timeout=BUSY_TIMEOUT_MS / 1000)
        self._db.execute(f"pragma busy_timeout = {BUSY_TIMEOUT_MS}")
        self._db.execute("pragma journal_mode = wal")
        self._db.execute("pragma foreign_keys = on")
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    def busy_timeout_ms(self) -> int:
        return self._db.execute("pragma busy_timeout").fetchone()[0]

    def find(self, key: str, *, model: str, language: str | None) -> Stored | None:
        """The Transcript of this Source key and model, if its language is the one asked for.

        No language asked for matches whatever language Whisper detected.
        """
        row = self._db.execute(
            "select id, source_key, source, title, model, language, duration, created_at "
            "from transcripts where source_key = ? and model = ?",
            (key, model),
        ).fetchone()
        if row is None or (language is not None and row[5] != language):
            return None
        return self._load(row)

    def store(self, key: str, *, source: str, title: str, transcript: Transcript) -> None:
        """Keep the Transcript, replacing one with the same Source key and model."""
        duration = max((s.end for s in transcript.segments), default=0.0)
        created_at = datetime.now(UTC).isoformat(timespec="seconds")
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
                "insert into segments (transcript_id, idx, start, end, text) values (?, ?, ?, ?, ?)",
                [
                    (cursor.lastrowid, i, s.start, s.end, s.text)
                    for i, s in enumerate(transcript.segments)
                ],
            )

    def list(self) -> list[Stored]:
        rows = self._db.execute(
            "select id, source_key, source, title, model, language, duration, created_at "
            "from transcripts order by created_at desc, id desc"
        ).fetchall()
        return [self._load(row) for row in rows]

    def _load(self, row: tuple) -> Stored:
        id_, key, source, title, model, language, duration, created_at = row
        segments = self._db.execute(
            "select start, end, text from segments where transcript_id = ? order by idx", (id_,)
        ).fetchall()
        transcript = Transcript(tuple(Segment(*s) for s in segments), language, model)
        return Stored(key, source, title, duration, created_at, transcript)


def open_library() -> Library:
    """Open the Library, creating it when its folder exists; never a hidden second one."""
    return Library(_path())


def _path() -> Path:
    named = os.environ.get(ENV_VAR)
    if named:
        path = Path(named).expanduser()
        if not path.parent.is_dir():
            raise UserError(f"{ENV_VAR} points into a folder that doesn't exist: {path.parent}")
        return path
    if (_CHECKOUT / "pyproject.toml").is_file():
        folder = _CHECKOUT / "transcripts"
        folder.mkdir(exist_ok=True)
        return folder / "library.db"
    raise UserError(
        f"No Library found: this isn't running from a project checkout. Set {ENV_VAR} "
        "to the path of the Library database."
    )
