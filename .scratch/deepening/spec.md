# Library, Runs in a child process, and the MCP server

Status: ready-for-agent

Tickets 01–03 delivered the deep Transcript and Source modules, the Pipeline, and a first MCP server that writes Transcript folders. The grilling on 2026-11-18/19 changed the design, recorded below; this spec replaces the earlier one.

## Problem Statement

I transcribe YouTube videos, Boosty posts, podcast episodes and local recordings, from a terminal, from Claude Code through the `transcribe` skill, and from Codex or the ChatGPT app.

- From Codex and the ChatGPT app it doesn't work without full access: their sandbox has no Metal GPU, so Whisper fails to load.
- The same Source gets transcribed again when I pass it again, or pass the same video through another URL form, which wastes minutes of GPU.
- Two local files with the same name, in different folders, end up in one folder and overwrite each other.
- After one Run, the MCP server keeps about 3.5 GB of memory until the agent app quits.
- Several agents or terminals can run Whisper at once and fight over the GPU.
- Transcripts are loose folders with no list of what I already have, which also leaves nothing to search across later.
- I plan to deploy this on a Linux server later, so where things are stored must not depend on macOS.

## Solution

All Transcripts live in one Library, a SQLite database. A Run first works out the Source key (which video or file this is, whatever URL form was passed) and returns the Transcript already in the Library when the model and language fit, without running Whisper or downloading again. Otherwise it downloads the Media, runs Whisper, stores the Transcript, deletes the downloaded Media, and writes an Export: a `.txt` file (and a `.json` on request) whose path it returns, as today.

Only one Run uses the GPU at a time on a machine, across every terminal and every agent; the others wait and then usually find the Transcript ready.

An agent in a sandbox calls the `transcribe` tool of the MCP server, which Codex starts outside its sandbox in a trusted project. Each Run happens in a child process of the MCP server, so the server stays small while idle, a cancelled call can stop its Run, a crash in Whisper can't take the server down, and no child outlives the server.

The CLI gains `export`, `list`, `import` and `--force`, and shows a progress bar on stderr. The `transcribe` skill keeps working unchanged.

## User Stories

1. As a CLI user, I want `media-transcribe <Source>` to print the path of an Export `.txt`, so that scripts and the `transcribe` skill keep working as before.
2. As a CLI user, I want a progress bar on stderr for the download and then for Whisper, so that I can see how far a long Run is.
3. As a CLI user, I want a second Run of the same Source with the same model to return at once without Whisper, so that I don't waste GPU minutes.
4. As a CLI user, I want `youtube.com/watch?v=X`, `youtu.be/X` and a URL with `&t=30` to count as the same Source, so that URL forms don't cause repeat Runs.
5. As a CLI user, I want a stored Transcript to be reused only when its model matches and its language matches or I asked for none, so that I get what I asked for.
6. As a CLI user, I want `--force` to run Whisper again even when a Transcript exists, so that I can redo one with a better model or after a bad result.
7. As a CLI user, I want a line on stderr saying the existing Transcript was used and that `--force` redoes it, so that a fast answer doesn't surprise me.
8. As a CLI user, I want a local file identified by its content, so that renaming or moving it doesn't cause a new Run and two different files with one name don't collide.
9. As a CLI user, I want an edited local file (different content) to get a new Run, so that I never get a stale Transcript.
10. As a CLI user, I want each feed Item to be its own Source key, so that episode 2 and episode 3 of one feed don't share a Transcript.
11. As a CLI user, I want the downloaded Media deleted after a successful Run, so that audio doesn't pile up on disk.
12. As a CLI user, I want the downloaded Media kept after a failed Run, so that a rerun resumes the download.
13. As a CLI user, I want my own local media files never deleted or moved, so that the tool is safe on my recordings.
14. As a CLI user, I want `media-transcribe export <Source or Source key>` to write the Export without a Run, so that I can get a Transcript again anywhere.
15. As a CLI user, I want `export --json` to also write the segments, title, model and language, so that I have timings for other tools.
16. As a CLI user, I want `-o` to choose the Export folder, with `./transcripts` by default, so that files land where I work.
17. As a CLI user, I want Export files named after the title plus a short id or content hash, flat in the folder, so that they're readable and never collide.
18. As a CLI user, I want a repeated Export to overwrite the earlier file, so that the folder holds one file per Transcript.
19. As a CLI user, I want `media-transcribe list` to show every Transcript with its Source key, title, date, duration and model, so that I know what my Library holds.
20. As a CLI user, I want `media-transcribe import transcripts/` to move my existing Transcript folders into the Library, so that I keep what I already transcribed.
21. As a CLI user, I want import to work out each URL's Source key from yt-dlp metadata without downloading audio, so that importing is quick.
22. As a CLI user, I want import to identify a local file by its content when the file still exists, and by its path otherwise, so that old local Transcripts are kept too.
23. As a CLI user, I want import to leave the old folders in place, so that I can check the result before deleting them myself.
24. As a CLI user, I want import to skip a folder whose Transcript is already in the Library and say so, so that importing twice is harmless.
25. As a CLI user, I want a clear error when the Library can't be found, so that I don't end up with a second, hidden Library.
26. As an operator of a Linux server, I want `MEDIA_TRANSCRIBE_DB` to set the Library path, so that I can keep it in a server folder such as `/var/lib/media-transcribe`.
27. As a developer, I want the Library in `transcripts/library.db` of the project checkout when the variable is unset, so that it's gitignored and covered by the agents' deny rules.
28. As a user with several terminals and agents, I want only one Run to use the GPU at a time on the machine, so that Runs don't slow each other down or run out of memory.
29. As a user whose Run waits for another, I want a line on stderr saying it's waiting for another Run, so that a pause has an explanation.
30. As a user, I want a Run that waited to return the Transcript another process just stored for the same Source key, so that waiting never ends in duplicate work.
31. As a user, I want the lock released by the OS when a process dies, so that a crash never leaves the GPU locked.
32. As a Codex or ChatGPT app user, I want the `transcribe` tool to work with the default sandbox once the project is trusted, so that I don't need full access.
33. As an agent, I want the `transcribe` tool to return the absolute path of the Export `.txt` in the `out` folder I pass, so that I can read it from my workspace.
34. As an agent, I want a sandbox without Metal to produce an error that says the MCP server must run outside the sandbox in a trusted project, so that I can tell the user what to do.
35. As an agent, I want progress notifications for the download and Whisper when I pass a progress token, so that a long call isn't silent.
36. As an agent, I want a retried call for a Run already in progress to wait for that Run, so that a retry after a timeout doesn't start a second Run.
37. As an agent, I want `force` on a call that matches a Run in progress to join that Run, so that `force` never means doing it twice.
38. As an agent, I want a cancelled call to stop its Run when no other call waits for it, so that cancelled work doesn't hold the GPU.
39. As an agent, I want a Run that crashed without a result to come back as an error with the exit code and the last lines of its log, so that I can see why.
40. As an agent, I want the tool description to say that a Run takes minutes, that Runs queue one at a time and that a retry joins an earlier Run, so that I call it sensibly.
41. As a user of the agent app, I want the MCP server to use little memory between Runs, so that leaving it running costs nothing.
42. As a user of the agent app, I want no Run process left behind when the app closes or kills the MCP server, so that no orphan keeps 3.5 GB.
43. As a user of the agent app, I want a crash inside Whisper to fail only that Run, so that the tool keeps working for the next call.
44. As a Claude Code user, I want the `transcribe` skill to keep copying the Export to the clipboard and reporting its path, so that my habit doesn't change.
45. As a future maintainer, I want segments stored as separate rows with their times, so that vector search can be added later without migrating the Library.
46. As a future maintainer, I want Library access behind one narrow module, so that moving to Postgres for a multi-host deployment changes one module.

## Implementation Decisions

**Layers**, checked by import-linter: `cli | mcp_server | child` (the child-process entry is an entry point like `cli`) → `pipeline` → `sources | transcribe | library | export` → `errors` and the Transcript value type. yt-dlp only in `sources`, mlx-whisper only in `transcribe`, sqlite only in `library`, `mcp` and `mcp_types` only in `mcp_server`.

**Source module.** The interface becomes two steps. Resolve a Source without downloading: Source key, title and what is needed to fetch it; for a URL from yt-dlp metadata (extractor, media id, Item), for a local file from a content hash (SHA-256, the key carrying a short prefix that says it's a file). Then fetch the Media for a resolved Source into a work folder, or use the local file in place. `SourceError` stays the user-facing error. Download progress comes from yt-dlp's progress hooks.

**Transcript module.** Runs Whisper on a Media file and returns the Transcript value (segments with start, end and text, detected language, model), without writing files. Without Metal it raises `TranscribeError` saying the MCP server must run outside the sandbox, which Codex does only for a trusted project. The remembered-Metal flag and the import lock go: each Run is a fresh process. Whisper progress is taken from its progress bar where possible, otherwise reported per stage.

**Library module.** One SQLite database. Path: `MEDIA_TRANSCRIBE_DB`, else `transcripts/library.db` in the project checkout found from the package's location (everything runs through `uv` from a checkout); neither found is a `UserError`. WAL mode and a busy timeout for writes from several processes. Interface: find a Transcript by Source key with the model/language rule, store a Transcript (replacing one with the same Source key and model), list Transcripts, and the machine-wide Run lock. Schema at the level of decisions: one row per Transcript (Source key, Source as passed, title, model, language, duration, created at), one row per segment (Transcript, index, start, end, text). The Run lock is `flock` on a lock file next to the database, which code never deletes and whose content is unused.

**Export module.** Writes `<out>/<slug>.txt` from a Transcript as `[HH:MM:SS] text` lines, and with JSON also `<slug>.json` with the metadata and segments. The slug is the title cut to 80 characters plus a short media id or content hash. A repeated Export overwrites.

**Pipeline.** One Run: resolve the Source; look up the Library (unless forced); if missing, take the Run lock, printing "waiting for another Run" to stderr while it waits; look up again; fetch the Media, run Whisper, store, delete downloaded Media on success only (never a user's local file); write the Export; return its path. A reused Transcript prints the reuse line to stderr. Progress goes to a callback (stage and fraction). The ffmpeg check stays. Import is part of the Pipeline: read each old folder's `transcript.json`, resolve its Source key (yt-dlp metadata for URLs, content hash when a local file exists, else the path), store unless present, leave the folder.

**Child-process entry.** Runs one Pipeline Run given its options. Its stdout is JSON Lines: progress events, then exactly one result line, `{"ok": true, "path": …}` or `{"ok": false, "error": …}` for a `UserError`. Its stderr is a log. It exits when its stdin reaches EOF, which happens when the MCP server dies.

**CLI.** `media-transcribe <Source> [-m] [-l] [--item] [--browser] [-o] [--json] [--force]` prints the Export path to stdout; `export <Source or Source key> [--json] [-o]`, `list`, `import <folder>`. A progress bar on stderr. `UserError` goes to stderr with exit 1. Commands that need no Whisper never import it.

**MCP server.** One tool, `transcribe(source, model, language, item, browser, out, force)`, returning the Export path. Each Run is a child process in its own process group, started with a pipe on stdin. Calls with the same key (Source, model, language, Item, browser, absolute `out`) share one Run, and a forced call joins a Run in progress. A cancelled or timed-out call kills the child's process group only when no other call waits on it. A child that ends without a result line gives a tool error with its exit code and the last 20 lines of its stderr. Progress events become MCP progress notifications when the client sent a progress token. The server never imports Whisper. The command that starts the child is a seam the tests can replace.

**Codex.** `.codex/config.toml` keeps `command = "uv"`, a 120 s start timeout and a 3600 s tool timeout; the README keeps the absolute-path fallback. The project is marked trusted in the user's Codex config.

**Decision records.** `docs/adr/0001-mcp-server-for-sandboxed-agents.md` and `docs/adr/0002-sqlite-library.md`.

## Testing Decisions

A good test goes through a module's interface and checks what a caller sees: the returned path, the Export's content, stdout and stderr, the Library's answers, tool results. Only two external adapters are faked: `mlx_whisper` and yt-dlp's `YoutubeDL`, fed by results recorded from real yt-dlp. The Library is a real SQLite file in a temporary folder, and the lock is a real `flock`.

- **Pipeline**, in process, is the main seam: reuse by Source key, model and language; URL forms resolving to one key (from recorded results); `force`; content-hash keys for local files, renamed and edited files; feed Items; Export text and JSON; Media deleted on success and kept on failure, local files untouched; the missing-Library error; import of folders shaped like today's `transcripts/` (fixtures built from a real `transcript.json`), including a second import and a vanished local file.
- **CLI**, through its entry function: the commands, stdout carrying only the Export path, the reuse and waiting lines, the progress bar on stderr, exit codes.
- **MCP server**, through an in-memory MCP client, with the child command replaced by a stub script that waits, prints progress and a result, crashes, or ignores signals: joining calls, `force` joining, cancel killing only without waiters, the error tail, progress notifications, the Metal error text. One test kills a real server process during a stub Run and checks the child is gone.
- **End to end**: a real MCP server process starts a real child Pipeline on a local file, with a fake `mlx_whisper` package on the child's import path, and returns an Export path.
- **Lock across processes**: two real Pipeline processes on one Library and Source; the second waits, then returns the stored Transcript without calling Whisper.
- Prior art: the recorded-fixture `ytdlp` fixture, the `sys.modules` Whisper fake, the in-memory MCP client tests and the subprocess `initialize` test already in the suite.
- `manual`: a real Run with yt-dlp and Whisper on `https://www.youtube.com/watch?v=nBVuemyrMgE`, a real import of the existing `transcripts/` folders, and the `transcribe` tool from the Codex app in a trusted project with the default sandbox, including whether Codex shows progress.

## Out of Scope

- The remote, stateless HTTP MCP server, start/get tools, authentication, returning text instead of a path, uploading audio, and `faster-whisper` on Linux.
- Vector search and "similar podcasts", beyond storing segments as rows.
- Postgres, and sharing one Library across hosts.
- Changing the `transcribe` skill, unless the real run shows it needs it.

## Further Notes

- Grilling refined the child's result from one JSON line to JSON Lines with progress events first, because progress has to reach the MCP server.
- The Item stays in the Source key by the user's decision (2026-11-19, ticket 04 review): a video taken from a playlist and by its watch URL get separate Transcripts, and a feed episode gets a new Source key when newer episodes push it down. The Item is yt-dlp's `playlist_index` (the position in the original list), `1` for a single video.
- One Export file per Source (user's decision, ticket 05 review): `<slug>.txt` holds the latest Run whatever the model, and `export -m` brings back another model's Transcript. User stories 17 and 18 mean one file per Source in a folder.
- An explicit `-l` that differs from the stored language replaces the Transcript for that Source key and model (user's decision, ticket 05 review). `-l` is lowercased so `RU` matches `ru`.
- `browser` is part of the MCP join key (user's decision, ticket 11 review), so a call with cookies never inherits a login error from a Run without them.
- Whisper progress comes from capturing the tqdm bar mlx-whisper uses, inside the Transcript module only, and Whisper's own bar is hidden (user's decision, ticket 09). It depends on an mlx-whisper internal, so a test against the real package catches a change on upgrade.
- Source key normalisation relies on yt-dlp's extractor and id, so a site yt-dlp handles generically keys on what its generic extractor returns; record the feed fixture's shape when writing tests.
- The deny rules in `.claude/settings.json` cover `transcripts/`, which now holds the Library as well as Exports.
