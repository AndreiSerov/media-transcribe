# media-transcribe glossary

Code, docs and logs use these terms. `/grill-with-docs` adds to this file as terms get settled.

| Term | Meaning | Avoid |
|---|---|---|
| Source | What the user passes: a URL (a page, a podcast RSS feed) or a local file path | input, link |
| Item | One media entry of a Source that holds several (a feed's episode, one video of a post), chosen with `--item`, counted from 1 | entry (in docs), episode (as a separate term) |
| Source key | What makes two Sources the same: the extractor, media id and Item for a URL, the content hash for a local file (or, for an imported local file that no longer exists or was recorded relative, its path as `path:<path>:1`) | URL (as an identity), path (as an identity) |
| Media | The audio or video file on disk that a Source resolved to, with its title; kept only until its Run succeeds | download, file |
| Transcript | The timed text of one Source key with its title, model and language, stored in the Library | transcription (for the result), output |
| Library | The one store of every Transcript for a project checkout or a deployment | database (in docs), cache, archive |
| Export | A `.txt` (and with `--json` a `.json`) file written from the Library for one Transcript. Its path is what a Run returns | output file, dump |
| Whisper | The speech-to-text model, currently run through `mlx-whisper` on Apple Silicon | ASR, engine |
| Cloud model | A hosted speech-to-text model reached through OpenRouter, named `openrouter/<author>/<model>`; it takes the place of Whisper in a Run | remote Whisper, API |
| Chunk | A stretch of a Run's audio sent to a Cloud model in one request, overlapping the next one | part, piece |
| Seam | The place in the overlap of two Chunks where the Transcript passes from one to the other | join, cut |
| Run | One pass from a Source to its Transcript: Media, then Whisper or a Cloud model, then the Library and an Export | job, task |
| MCP server | The `media-transcribe-mcp` process through which an agent starts a Run outside the agent's sandbox | server, daemon |
