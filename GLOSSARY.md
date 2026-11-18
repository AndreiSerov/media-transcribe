# media-transcribe glossary

Code, docs and logs use these terms. `/grill-with-docs` adds to this file as terms get settled.

| Term | Meaning | Avoid |
|---|---|---|
| Source | What the user passes: a URL (a page, a podcast RSS feed) or a local file path | input, link |
| Item | One media entry of a Source that holds several, chosen with `--item`, counted from 1 | entry (in docs), episode index |
| Media | The audio or video file on disk that a Source resolved to, with its title and output folder | download, file |
| Transcript | The `transcript.txt` and `transcript.json` written for one Media. The path of `transcript.txt` is the result of a run | transcription (for the files), output |
| Whisper | The speech-to-text model, currently run through `mlx-whisper` on Apple Silicon | ASR, engine |
| MCP server | The `media-transcribe-mcp` process that lets an agent run a Transcript outside the agent's sandbox | server, daemon |
