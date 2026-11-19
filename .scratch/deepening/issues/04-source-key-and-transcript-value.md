# 04: Prefactor: Source key and the Transcript as a value

**What to build:** The Source module resolves a Source without downloading anything, giving its Source key and title, and then fetches the Media for a resolved Source as a second step. The Transcript module runs Whisper and returns the Transcript as a value (segments with start, end and text; detected language; model) instead of writing files. The Pipeline keeps writing today's Transcript folders from that value, so the CLI and the MCP server behave exactly as now. This makes tickets 05 onwards small. See `.scratch/deepening/spec.md` (Source module, Transcript module).

**Blocked by:** None (can start immediately).

**Status:** ready-for-agent

- [ ] Resolving a URL calls yt-dlp for metadata only (no download) and gives a Source key from the extractor, media id and Item; the recorded YouTube and feed fixtures give stable keys, and the feed's Item 2 and Item 3 give different keys.
- [ ] Resolving a local file gives a Source key from the SHA-256 of its content, with a prefix that marks it as a file; a renamed copy gives the same key, an edited copy a different one.
- [ ] Fetching a resolved URL downloads into a given work folder and returns the Media; fetching a local file returns it in place and never copies, moves or deletes it.
- [ ] The Transcript module returns the value and writes nothing; its Metal error and the stdout redirect still hold.
- [ ] Every existing CLI, Pipeline and MCP test still passes unchanged in what it checks (helpers may move); the Transcript folders and their files look the same as before.
- [ ] import-linter contracts stay kept.
