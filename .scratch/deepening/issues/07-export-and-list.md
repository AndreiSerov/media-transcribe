# 07: `export` and `list` commands

**What to build:** `media-transcribe export <Source or Source key> [--json] [-o]` writes the Export of a stored Transcript without a Run, and `media-transcribe list` shows what the Library holds. See the spec's CLI section.

**Blocked by:** 05

**Status:** ready-for-agent

- [ ] `export` with a Source resolves its Source key (yt-dlp metadata only, no download) and writes the Export of the stored Transcript; with a Source key it needs no network; it prints the Export path.
- [ ] `export` for a Source key with no Transcript is a `UserError` that suggests running `media-transcribe <Source>`.
- [ ] When one Source key has Transcripts from several models, `export` takes `-m` and otherwise the newest.
- [ ] `list` prints one line per Transcript with Source key, title, date, duration and model, newest first, to stdout.
- [ ] Neither command imports Whisper.
- [ ] README documents both.
