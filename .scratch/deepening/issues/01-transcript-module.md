# 01 Transcript module behind one call

Status: ready-for-agent
Spec: `.scratch/deepening/spec.md`

## What to build

Make `transcribe` a deep module. Its interface becomes:

- `MODELS` (unchanged, `cli` uses it for `--model` choices)
- `run(audio: Path, folder: Path, *, model: str, language: str | None, source: str, title: str) -> Path`: runs Whisper, writes `transcript.txt` and `transcript.json` into `folder` (creating it), and returns the path of `transcript.txt`
- `TranscribeError(UserError)`, from `media_transcribe.errors`

`stamp`, `format_text` and `write_outputs` become private. `cli.main` calls `transcribe.run(media.path, media.folder, ...)` and prints the returned path; it no longer builds the metadata dict.

Without Metal, `import mlx_whisper` raises `ImportError` whose message contains `No Metal device`. `run` turns that into `TranscribeError`. The message says that Whisper needs the Metal GPU, which this process can't reach, and that an agent in a sandbox (Codex, the ChatGPT app) should call the `media-transcribe` MCP server instead (see README). Any other `ImportError` propagates unchanged. `cli.main` catches `UserError` (not only `SourceError`), prints it to stderr and returns 1.

Keep behaviour the same otherwise: the json holds `source`, `title`, `model` plus the Whisper result; text lines are `[HH:MM:SS] text`; Whisper's stdout goes to stderr; `condition_on_previous_text=False`; `mlx_whisper` is imported inside `run`.

## Acceptance checks

Write these as tests first, through `transcribe.run` and `cli.main`, faking only `mlx_whisper` in `sys.modules`:

- `run` returns `folder / "transcript.txt"`, creates a missing folder, and the text is `[01:02:05] Привет.\n` for a segment at 3725.9 s with text `"  Привет. "`.
- `transcript.json` holds `source`, `title`, `model`, `language` and `segments`, with Cyrillic unescaped.
- A Whisper `print` during transcription reaches stderr, never stdout.
- A fake `mlx_whisper` whose import raises `ImportError("[metal::load_device] No Metal device available. ...")` makes `run` raise `TranscribeError` mentioning the MCP server; `cli.main` then prints it to stderr, prints nothing to stdout and returns 1.
- An `ImportError` without `No Metal device` propagates as `ImportError`.
- `cli.main` on a local file prints only the Transcript path to stdout, and Whisper received the requested model repo and language.
- The existing ffmpeg and source-error tests still pass.

To make an import raise, put a module finder or a stand-in in `sys.modules` that raises on import; `monkeypatch.setitem(sys.modules, "mlx_whisper", None)` raises an `ImportError` with a fixed message, so it only covers the "other ImportError" case.

## Out of scope

`sources`, the pipeline module and the MCP server (tickets 02 and 03).
