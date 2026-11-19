# 13: Manual checks on the real machine

**What to build:** Confirm on the Mac what the tests can't: real yt-dlp and Whisper, the real Library import, and the MCP tool from the Codex app with the default sandbox.

**Blocked by:** 04, 05, 06, 07, 08, 09, 10, 11, 12

**Status:** ready-for-human

- [ ] `uv run media-transcribe 'https://www.youtube.com/watch?v=nBVuemyrMgE' -m tiny` prints an Export path; a second run reuses the Transcript.
- [ ] `uv run media-transcribe import transcripts/` imports the existing folders; `list` shows them.
- [ ] In the Codex app, with the project trusted and the default sandbox, the agent transcribes that video through the `transcribe` tool; note whether progress shows.
- [ ] The `transcribe` skill in Claude Code still copies the Export to the clipboard and reports its path.
