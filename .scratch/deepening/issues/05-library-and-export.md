# 05: Library and Export for a Run from the CLI

**What to build:** A Run stores its Transcript in the Library and writes a flat Export, and a second Run of the same Source returns the stored Transcript without Whisper. `media-transcribe <Source>` prints the Export path. The MCP tool returns the Export path too. See the spec's Library, Export and Pipeline sections and ADR 0002.

**Blocked by:** 04

**Status:** ready-for-agent

- [ ] The Library is SQLite at `MEDIA_TRANSCRIBE_DB`, else `transcripts/library.db` in the project checkout found from the package location; neither gives a `UserError` naming the variable. WAL mode and a busy timeout are on.
- [ ] One row per Transcript (Source key, Source as passed, title, model, language, duration, created at) and one row per segment (index, start, end, text).
- [ ] A Run writes `<out>/<slug>.txt` with `[HH:MM:SS] text` lines and prints its path; `--json` also writes `<slug>.json` with metadata and segments; `-o` sets `out`, `./transcripts` by default; the slug is the title cut to 80 characters plus a short media id or content hash; a repeated Export overwrites.
- [ ] A second Run with the same Source key and model, and the same language or none requested, makes no Whisper call, prints the reuse line to stderr and the Export path to stdout; a different explicit language or model runs Whisper.
- [ ] `--force` runs Whisper again and replaces the stored Transcript for that Source key and model.
- [ ] `watch?v=X`, `youtu.be/X` and a URL with `&t=30` reach one Source key (fake yt-dlp returning the recorded result for each form).
- [ ] Downloaded Media is deleted after a successful Run and kept after a failed one; a local Source file is never touched.
- [ ] Two local files with one name in different folders get two Transcripts and two Exports.
- [ ] The MCP tool returns the Export path; its existing tests are updated to that.
- [ ] README and AGENTS.md describe the Library, `MEDIA_TRANSCRIBE_DB` and the Export; the `sqlite only in library` contract is added and kept.
