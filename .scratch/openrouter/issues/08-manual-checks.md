# 08: Manual checks

**What to build:** Confirm with real requests what the tests can't. It needs `ffmpeg` (`sudo apt install ffmpeg`) and the key, and costs a few cents. Use public recordings only.

**Blocked by:** 03, 04, 05, 06, 07, 09

**Status:** ready-for-human

- [x] `uv run --env-file .env media-transcribe 'https://www.youtube.com/watch?v=jNQXAC9IVRw' -m openrouter` prints an Export path and the cost; a second run reuses the Transcript.
- [ ] A public recording longer than 15 minutes reads correctly for a minute on both sides of each Seam, and the times there match the recording.
- [ ] A public conversation between two people is checked at a Seam in the same way.
- [x] The time and cost for the long recording are written down in this ticket.
- [x] On the server, a Run without `-m` gives the message that names `-m openrouter`.
- [ ] On the Mac, a local Run still works, and a Cloud Run finishes while it is going.
- [ ] An agent transcribes a clip through the MCP tool with `openrouter`.
- [x] A short public Chinese or Japanese clip through MAI and Whisper has no spaces inside sentences.

### Linux server on 2026-12-27

Every Seam reads correctly as text. Nobody has listened to one next to its recording, so the two checks of times above stay open. About $0.40 was spent in all.

| Recording | Length | Time | Cost |
|---|---|---|---|
| Russian talk, 2 Chunks | 16.5 min | 12 s | $0.0279 |
| English interview of two people, 4 Chunks | 47 min | 26 s | $0.0794 |
| Chinese encyclopedia article, 2 Chunks | 17 min | 9 s | $0.0284 |
| Chinese encyclopedia article | 87 s | 2 s | $0.0024 |

- MAI and Whisper put no spaces inside Chinese sentences. Whisper (`openai/whisper-large-v3-turbo`) heard the short article badly, with invented English; MAI heard it well.
- The first check ran on another YouTube video (40 s, $0.0011, reused the second time). YouTube answers this server unevenly: earlier it asked to sign in, and later some downloads of a playlist failed with HTTP 403.
- The MCP tool was called with `openrouter` by a test client, not yet by Codex or Claude Code.
