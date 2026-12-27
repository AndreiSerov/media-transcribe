# media-transcribe

Transcribes a Boosty post, YouTube video, podcast episode or local file. Downloads go through [yt-dlp](https://github.com/yt-dlp/yt-dlp), which covers many more sites. Transcription runs locally with `mlx-whisper`, or, only when you name it, on a Cloud model through [OpenRouter](https://openrouter.ai/).

## Requirements

- `ffmpeg`: `brew install ffmpeg` on macOS, `sudo apt install ffmpeg` on Debian or Ubuntu.
- A Mac with Apple Silicon for the local models. `mlx-whisper` needs Metal and is installed only there.
- An OpenRouter key and credit for Cloud models (see below).

On Linux and other machines the package installs without `mlx-whisper`. A stored Transcript is still returned there, and `export`, `list` and `import` work. A Run that would need a local model stops before the download and says to pass `-m openrouter`. That option transcribes in the cloud, which uploads the audio (see [Cloud models](#cloud-models)).

## Usage

```sh
uv run media-transcribe 'https://www.youtube.com/watch?v=jNQXAC9IVRw'
uv run media-transcribe 'https://boosty.to/<blog>/posts/<id>' --browser firefox -l ru
uv run media-transcribe 'https://example.com/podcast/feed.xml' --item 2
uv run media-transcribe ~/Downloads/call.m4a -m large-v3
```

To run it from any folder, install it with `uv tool install --editable .`.

| Option | Meaning |
|---|---|
| `-o`, `--out` | Export folder, `./transcripts` by default |
| `--json` | Also write the segments with timings as `.json` |
| `--force` | Transcribe again even when the Library holds this Transcript |
| `-m`, `--model` | Local: `turbo` (default), `large-v3` (slower) or `tiny` (for quick checks). Cloud: `openrouter` or `openrouter/<author>/<model>` |
| `-l`, `--language` | Language code such as `ru`; detected if omitted |
| `--browser` | Browser to read cookies from, needed for paid content |
| `--item` | Item number in a multi-video post or feed, `1` by default |

Every Transcript is stored in the Library, one SQLite database, keyed by what the Source is: the extractor, media id and item for a URL, and the content hash for a local file. `watch?v=X`, `youtu.be/X` and `&t=30` are one Source, and a renamed file is too. A second Run of a Source with the same model, and the same language or none asked for, returns the stored Transcript without transcribing (bare `openrouter` takes any Cloud model's, see [Cloud models](#cloud-models)). A different model or explicit language transcribes again, and `--force` redoes it.

The Library is at `$MEDIA_TRANSCRIBE_DB`, else `transcripts/library.db` in this checkout. Set the variable on a server, for example to a file in `/var/lib/media-transcribe`; the folder must exist. Back it up with the `.db` file (and its `-wal` file while a Run is going). Next to it sit the two files the Runs lock to take turns (named after the database): `library.db.lock` for local Runs and `library.db.lock.cloud` for Cloud Runs. They are never deleted, so leave them be. Only one Run uses Whisper at a time on the machine, and only one Run at a time uses a Cloud model; neither kind waits for the other. A Run that has to wait says on stderr that it is `waiting for another Run` and which kind of Run that is, then usually finds the Transcript ready if it was for the same Source.

A Run then writes an Export, flat in the `-o` folder:

- `<title>-<id>.txt`: the text with timestamps, `[HH:MM:SS] text` per line.
- `<title>-<id>.json` with `--json`: the segments with timings, plus the source, title, model and language.

Downloaded media goes next to the Library, to `<library name>-media/` for a local Run and `<library name>-media/cloud/` for a Cloud Run (`library-media/` and `library-media/cloud/` for `library.db`), so a local and a Cloud Run of one Source don't touch each other's files. It is deleted when the Run succeeds; a failed Run keeps it so a rerun of the same kind resumes. Local files are used in place and never touched.

A progress bar on stderr follows the download, then the transcription (Whisper by the share of the audio done; a Cloud model by the share of 15-minute Chunks done). A reused Transcript shows no bar. The Export path goes to stdout and everything else to stderr, so `less "$(uv run media-transcribe <url>)"` works.

### Cloud models

```sh
export OPENROUTER_API_KEY=...
uv run media-transcribe ~/Downloads/call.m4a -m openrouter/x-ai/grok-stt-2.0
```

`-m openrouter/<author>/<model>` sends the audio to that speech-to-text model on OpenRouter; the last part may carry a suffix such as `:free`. The default stays local, and nothing is uploaded unless you name a Cloud model.

`-m openrouter` alone picks the model for you:

- **Choice:** `openrouter/moondream/parakeet-ultra`, the most reliable of the paid models cheaper than MAI in our comparison (see [the spec](.scratch/openrouter/spec.md#cheaper-models-2026-12-27)). It knows [25 European languages](https://huggingface.co/moondream/parakeet-ultra): `bg cs da de el en es et fi fr hr hu it lt lv mt nl pl pt ro ru sk sl sv uk`. With `-l` naming any other language, such as `zh`, the Run takes `openrouter/microsoft/mai-transcribe-2.5`, or `openrouter/elevenlabs/scribe-v3` for one that only Scribe lists, such as `ka` (Georgian). Both cost more. For the fewest errors, name MAI yourself. The table is in `cloud.py`. Scribe returned word times in a real Run, but is untested on speech in the table's languages.
- **Give `-l` for a language outside those 25.** Without it the default model writes nonsense for Chinese, for example, and reports no error. It never says which language it heard, so without `-l` its Transcript records `unknown`, and a later Run with `-l` transcribes again.
- **Language codes:** a Cloud Run takes the two-letter and three-letter codes of a language as one, and keeps the two-letter one, also for the language a model detects: `ka`, `kat` and `KA` are the same. `nor`, `nb` and `nn` count as `no`. This covers the languages that MAI or Scribe lists; any other code is used as given. A detected language that a model reports by name, such as `russian`, is kept as its code for the 30 names Qwen uses; any other name stays as it is. A local Run keeps the code as you give it.
- **Reuse:** the newest stored Transcript from any Cloud model is returned, and with `-l` the newest in that language. stderr names its model. A local Transcript is never returned, and `--force` transcribes again with the model chosen as above.

A full name reuses only that model's Transcript.

- **What leaves the machine:** the audio of the whole recording, as mono MP3 without the file's tags and chapters, with the language code if you give `-l`. It goes to OpenRouter and to a provider that may keep it. Don't use a Cloud model for audio you can't share, such as private conversations or paid content you may not pass on.
- **Key:** read only from the `OPENROUTER_API_KEY` environment variable. The program doesn't load `.env`; `uv run --env-file .env media-transcribe ...` does. A stored Transcript is returned without a key or a request.
- **Cost:** OpenRouter charges your credit, about $0.06 per hour of audio for the default model, $0.10 for MAI and $0.20 for Scribe. Each Run prints what it cost on stderr.
- **Models:** the model must return word times. One that doesn't, such as `mistralai/voxtral-mini-transcribe-3-1`, gives an error after the request has been paid for.
- **Length:** any. A recording longer than 15 minutes is cut into Chunks of 15 minutes that overlap by 10 seconds. They are sent one after another and joined into one text. Without `-l` each Chunk detects its own language, and the Transcript records the one with the most speech. Silence before a late audio track, or a gap inside it, is left out, so the times after it are early by its length.
- **Failures:** a rate limit (429), a server error (5xx), a timeout (also 408) and a dropped connection are retried up to 3 times per Chunk, after 2, 4 and 8 seconds, or after what `Retry-After` asks for, at most 60. Each retry prints a line on stderr. A request that has no whole answer after 10 minutes is closed and counts as timed out. A retry after a timeout or a dropped connection may pay twice for one Chunk, because the provider may have finished the first try. When the request of such a try had been sent, the cost line says `at least`, such as `Cost: at least $0.0200`. Other errors end the Run at once; a 402 means the OpenRouter credit has run out or is too low ([add credit](https://openrouter.ai/settings/credits)). After a failure nothing is stored, downloaded media is kept, and a rerun sends every Chunk again. stderr still says what the Run had paid.

The Transcript is stored under the full name, which `list` shows. `export -m` takes a full name, or `openrouter` for the newest Cloud Transcript. The MCP tool takes the same names (see [Agents in a sandbox](#agents-in-a-sandbox)).

### `export` and `list`

```sh
uv run media-transcribe list
uv run media-transcribe export 'https://youtu.be/jNQXAC9IVRw' --json -o ~/notes
uv run media-transcribe export file:<sha256> -m tiny
```

`export <Source or Source key>` writes the Export of a stored Transcript without a Run and prints its path. A Source is resolved for its key from yt-dlp metadata only (no download; `--browser` and `--item` work as in a Run); a Source key such as `file:<sha256>` or `Youtube:jNQXAC9IVRw:1` needs no network. When several models hold a Transcript for the key, `-m` picks one and otherwise the newest is used. A key with no Transcript is an error that names the Run to do first. It takes `-o` and `--json` like a Run, and the `.txt` holds one Transcript per Source, so exporting another model overwrites the earlier file. A Source named `export`, `list` or `import` must be passed as `./name`. The date in `list` is the local date.

`list` prints one tab-separated line per Transcript to stdout, newest first: Source key, title, date, duration and model. Neither command loads Whisper.

### `import`

```sh
uv run media-transcribe import transcripts/
```

Moves the old Transcript folders (`<name>/transcript.json`, from before the Library) into the Library and leaves them in place, so you can check the result before deleting them. Each folder is reported on stderr, followed by a summary of imported, skipped and failed folders; nothing goes to stdout, and the exit code is 1 when any folder failed. Folders that always fail (a deleted video, a leftover media folder without `transcript.json`) keep it at 1 on every run.

- A URL Source gets its Source key from yt-dlp metadata, without downloading. The old folders didn't record `--item`, so the Item is found from the folder name, which ends with the media id: the entry of the link with that id is used, wherever it sits in the list today. A folder whose id matches no entry, or several, fails and is reported, so a feed episode is never keyed as another one. Pass `--browser NAME` to read cookies for paid posts; cookies are used only with the flag.
- A local Source recorded as an absolute path gets the content-hash key when the file still exists, else `path:<path>:1`. A relative recorded path is never hashed, because it would match whatever file sits in the current folder: it is keyed `path:<as recorded>:1`, with a warning on stderr.
- Imported dates come from the modification time of the old `transcript.json`.
- A folder whose Transcript is already in the Library (same Source key and model) is skipped with a line saying so, so importing twice adds nothing.
- A folder without a readable `transcript.json` is reported and the import carries on.

## Agents in a sandbox

Whisper needs the Metal GPU, and the sandbox of the Codex app and the ChatGPT app has none, so running the CLI from inside it fails. The MCP server `media-transcribe-mcp` runs on your machine outside the sandbox and does the work for the agent.

- Codex: `.codex/config.toml` registers the server. Trust this project in Codex once, which is what lets Codex start the server outside its sandbox. Then ask the agent to use the `media-transcribe` MCP tool, for example "transcribe https://... with the media-transcribe tool".
- If Codex reports that the server failed to start, set `command` in `.codex/config.toml` to the absolute path from `which uv`: an app launched from the Dock may not have `~/.local/bin` on its PATH.
- Claude Code, if you want it there too: `claude mcp add media-transcribe -- uv run --directory <repo> media-transcribe-mcp`.

For Cloud models the server needs `OPENROUTER_API_KEY` in its own environment, which its Runs inherit; setting it in the agent's shell does nothing. Keep the key out of the repository and off command lines. A variable already set in the client's environment, even an empty one, wins over `--env-file`, so unset a stale `OPENROUTER_API_KEY` there:

- From a file, for either client: keep a line `OPENROUTER_API_KEY=...` in a file that git ignores, such as `.env`, and let `uv` load it. In `.codex/config.toml` that is `args = ["run", "--env-file", "<absolute path to the file>", "media-transcribe-mcp"]`. For Claude Code it is `claude mcp add media-transcribe -- uv run --directory <repo> --env-file <absolute path to the file> media-transcribe-mcp` (if you added the server before, run `claude mcp remove media-transcribe` first). `uv` refuses to start the server when the file is missing, so don't commit this change to `.codex/config.toml`.
- From Codex's environment: add `env_vars = ["OPENROUTER_API_KEY"]` under `[mcp_servers.media-transcribe]` in `.codex/config.toml`. It names the variable and holds no key. It works only if Codex itself has the variable, which an app launched from the Dock may not.

The tool is `transcribe(source, model, language, item, browser, out, force)` and returns the path of the Export `.txt`. `model` takes the same names as `-m` and defaults to the local `turbo`. A Cloud model uploads the audio and costs money (see [Cloud models](#cloud-models)), so the tool's description tells the agent to use one only when you ask for it. A run takes minutes, in a child process of the server that ends with it. Runs of each kind, local or Cloud, go one at a time across the machine, and a retry of a call for the same Source, model, language, Item, `browser` and `out` (with or without `force`) joins the Run in progress instead of starting another. For a Cloud model, two codes of one language count as the same, and so do `openrouter` and the full name it stands for when both calls pass `force`. A cancelled call stops the Run only when no other call waits for it. The child's temporary files, the copy of the recording among them, go to a folder of their own, which the server deletes when the child has ended; a server that is itself killed leaves it behind. When the client sends a progress token, the call reports progress on a 0 to 1 scale with a message naming the stage: the download (a URL only) covers 0 to 0.29 and the transcription 0.3 to 1. Calls that joined one Run each get the notifications on their own token, from the moment they joined. `out` defaults to `transcripts` in the MCP server's working folder; an agent that needs the files in its workspace passes an absolute `out` there.

## Limits

- There are no speaker labels.
- `--browser` makes yt-dlp read that browser's cookie store and send the matching cookies to the site. Without the flag, no cookies are read.
- Spotify's own shows use DRM and can't be downloaded. Use the show's RSS feed when it has one.
- Models download from Hugging Face on first use. With a local model, audio and Transcripts never leave the machine; a Cloud model receives the audio (see [Cloud models](#cloud-models)).

## Development

`scripts/check` runs everything CI does. It needs ripgrep (`rg`): `brew install ripgrep` on macOS, `sudo apt install ripgrep` on Debian or Ubuntu.

```sh
uv run pytest && uv run ruff check && uv run ruff format --check
```
