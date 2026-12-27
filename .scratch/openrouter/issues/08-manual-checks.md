# 08: Manual checks

**What to build:** Confirm with real requests what the tests can't. It needs `ffmpeg` (`sudo apt install ffmpeg`) and the key, and costs a few cents. Use public recordings only.

**Blocked by:** 03, 04, 05, 06, 07, 09

**Status:** ready-for-human

- [ ] `uv run --env-file .env media-transcribe 'https://www.youtube.com/watch?v=jNQXAC9IVRw' -m openrouter` prints an Export path and the cost; a second run reuses the Transcript.
- [ ] A public recording longer than 15 minutes reads correctly for a minute on both sides of each Seam, and the times there match the recording.
- [ ] A public conversation between two people is checked at a Seam in the same way.
- [ ] The time and cost for the long recording are written down in this ticket.
- [ ] On the server, a Run without `-m` gives the message that names `-m openrouter`.
- [ ] On the Mac, a local Run still works, and a Cloud Run finishes while it is going.
- [ ] An agent transcribes a clip through the MCP tool with `openrouter`.
- [ ] A short public Chinese or Japanese clip through MAI and Whisper has no spaces inside sentences.
