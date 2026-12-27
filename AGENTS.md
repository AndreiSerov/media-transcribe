# media-transcribe

A CLI that downloads media through `yt-dlp` and transcribes it locally with `mlx-whisper`, or through OpenRouter when a Cloud model is named. See `README.md` for usage and options.

Before feature work, read [`docs/agents/workflow.md`](docs/agents/workflow.md). Before any change, follow [`docs/agents/agreements.md`](docs/agents/agreements.md). Before naming anything, read [`GLOSSARY.md`](GLOSSARY.md).

## Agent skills

Install them with `scripts/sync-skills`. They come from the sources pinned in `.claude/skills.toml`.

### Issue tracker

Issues and specs live as local markdown files under `.scratch/<feature>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

The default five role names. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

## Done means

`scripts/check` passes. Work needing real hardware, permissions or accounts is marked `manual`, and the user runs it. Report it as not run.

Tests fake `yt-dlp`, Whisper, ffmpeg and OpenRouter, so a change to downloading or transcription also needs a real run on a short public clip, such as `uv run media-transcribe 'https://www.youtube.com/watch?v=jNQXAC9IVRw' -m tiny`. Build fakes from what `yt-dlp` really returns: a guessed result shape once let the tests pass while Boosty folders were named `Video-...`. Report anything you could not run as not run.

## Running on a Linux VPS

`mlx-whisper` and its Metal GPU exist only on a Mac with Apple Silicon, so local models don't run on Linux. A Run that needs one stops before the download and says to pass `-m openrouter`, which uploads the audio to OpenRouter and costs money (ADR 0003). The real run in "Done means" of a local model therefore needs a Mac.

1. **Install:** `uv sync --frozen`. The platform markers in `pyproject.toml` leave out `mlx-whisper` and `huggingface-hub`.
2. **System tools:** `ffmpeg` (`sudo apt install ffmpeg`) and Node.js. `yt-dlp` uses Node for YouTube.
3. **Check:** `scripts/check` needs neither `ffmpeg` nor Metal. CI runs it on Linux and macOS.
4. **YouTube:** datacenter IPs are often challenged for sign-in. Report that error as it stands.

## Paid content

Boosty posts need a logged-in session, and `--browser` is the only way to pass cookies. On the VPS, log in through a headless browser that `yt-dlp` can read:

- **Browser:** use Chromium or Firefox. `--browser` takes only a name from `yt_dlp.cookies.SUPPORTED_BROWSERS`, which leaves out PhantomJS.
- **Profile:** use that browser's default profile, for example `--browser chromium`. Profile paths such as `firefox:/path` are rejected, and a temporary automation profile is never read. To use a custom profile, add support in `sources`.

This flow is untested. Confirm it on a Boosty post the account can access, and report a captcha or login challenge to the user. Credentials stay out of the repository, logs and command-line arguments.

## Library

Every Transcript is stored in the Library, one SQLite database at `MEDIA_TRANSCRIBE_DB`, else `transcripts/library.db` in the checkout (see ADR 0002). An Export, the `.txt` (and `.json`) a Run returns, is written from it. Only `library` imports `sqlite3`, which `scripts/check` enforces, so keep new queries in that module. Tests point the variable at a temporary file (an autouse fixture in `tests/conftest.py`) and never read the real `transcripts/` folder.

## Private data

This repository is public. Audio, Transcripts and the Library stay in the gitignored `transcripts/` folder, because they can hold paid content and private conversations. Before each commit, check that `git status` lists only code and docs.

## Conventions

- The Export path is the only thing on stdout, so scripts can capture it. Everything else goes to stderr.
- The MCP server's stdout is the protocol, so nothing else may print there.
- Commit messages end at the body, with no `Co-Authored-By` line.
