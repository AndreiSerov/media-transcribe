# The Library is one SQLite database, and Transcripts are no longer files

Transcripts live in one SQLite Library, keyed by Source key (yt-dlp's extractor, media id and Item for a URL, the content hash for a local file, or, for an imported local file that no longer exists or was recorded relative, its path as `path:<path>:1`), so the same Source never runs Whisper twice whatever URL form or file name it comes with, and segments are rows ready for vector search later. The `.txt` and `.json` a Run returns are Exports written from the Library, so files stay usable in editors, the clipboard skill and agents, while the Library is the only source of truth.

## Considered Options

- Files with a `transcript.json` per folder and a content hash in the folder name: no database, but reuse means scanning folders, files and an index can drift, and there is no place for vectors.
- Postgres with `pgvector`: needed once a Library is shared across hosts, at the cost of running a server even for the local CLI. Library access stays behind one module so this is a one-module change.

## Consequences

- The GPU lock stays a `flock` on a file next to the database rather than a row, because the OS releases it when a process dies and a row would need lease or PID checks.
- The Library defaults to `transcripts/library.db` in the project checkout, or `MEDIA_TRANSCRIBE_DB` on a server, and a missing one is an error rather than a second, hidden Library.
