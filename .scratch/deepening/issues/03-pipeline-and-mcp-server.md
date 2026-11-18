# 03 Pipeline and the MCP server

Status: ready-for-agent
Blocked by: 01, 02
Spec: `.scratch/deepening/spec.md`

## What to build

1. **Pipeline** `media_transcribe.pipeline.run(source: str, out: Path, *, model: str = "turbo", language: str | None = None, browser: str | None = None, item: int = 1) -> Path`. It checks ffmpeg (`UserError` "ffmpeg is required: brew install ffmpeg"), calls `sources.fetch`, prints `Transcribing with <model>: <file name>` to stderr, calls `transcribe.run`, and returns the Transcript path. `cli.main` keeps argument parsing and becomes: parse, call `pipeline.run`, print the path, or print a `UserError` to stderr and return 1.
2. **MCP server** `media_transcribe.mcp_server` with `main()` and the script `media-transcribe-mcp = "media_transcribe.mcp_server:main"` in `pyproject.toml`. Add the dependency `mcp` with `uv add mcp`. Use `mcp.server.fastmcp.FastMCP("media-transcribe")` over stdio, with one tool:
   - `transcribe(source: str, model: str = "turbo", language: str | None = None, item: int = 1, browser: str | None = None, out: str | None = None) -> str`. It returns the absolute path of `transcript.txt`. `out` defaults to `transcripts` in the server's working folder. The tool description tells the agent to pass an absolute `out` inside its workspace if it needs the files there, and that a run takes minutes.
   - The tool is `async` and runs `pipeline.run` with `anyio.to_thread.run_sync`, so the server keeps answering while Whisper runs.
   - A `UserError` becomes a tool error with the same message. An unknown model is a tool error naming `MODELS`.
3. **Codex config** `.codex/config.toml`:
   ```toml
   [mcp_servers.media-transcribe]
   command = "uv"
   args = ["run", "media-transcribe-mcp"]
   startup_timeout_sec = 120
   tool_timeout_sec = 3600
   ```
   with a comment that it loads only in a trusted project, which is what makes Codex start it outside its sandbox.
4. **import-linter**: layers become `cli | mcp_server` → `pipeline` → `sources | transcribe` → `errors`, and a new forbidden contract keeps `mcp` inside `mcp_server`.
5. **Docs**: README gets a section on agents in a sandbox: why (no Metal in the Codex/ChatGPT sandbox), trust the project in Codex once, then ask the agent to use the `media-transcribe` MCP tool; and how to register the same server for Claude Code if wanted (`claude mcp add media-transcribe -- uv run --directory <repo> media-transcribe-mcp`). AGENTS.md: one line under Conventions that the MCP server's stdout is the protocol, so nothing else may print there.

## Acceptance checks

Write these as tests first. Fake only `mlx_whisper` (in `sys.modules`) and `sources.YoutubeDL`; give the pipeline a local audio file or the recorded YouTube fixture.

- `pipeline.run` on a local file returns `<out>/<slug>/transcript.txt`; without ffmpeg it raises `UserError` and doesn't call `sources.fetch`.
- `cli.main` still prints only the Transcript path to stdout, and returns 1 with the message on stderr for a `SourceError`, a missing ffmpeg and a `TranscribeError`.
- Through an in-memory MCP client (`mcp.shared.memory.create_connected_server_and_client_session`):
  - `list_tools` shows exactly one tool, `transcribe`, with `source` required.
  - Calling it on a local file returns the Transcript path as text, and the file exists.
  - A `SourceError` (not a file and not a URL) gives a result with `isError` true and the message in the text.
  - A fake `mlx_whisper` that raises the Metal `ImportError` gives a tool error mentioning Metal.
  - An unknown model gives a tool error.
- The process-level check: start `media-transcribe-mcp` as a subprocess, send `initialize` over stdin, and the first line on stdout is valid JSON-RPC (nothing else printed first).
- `uv run lint-imports` keeps all contracts, including `mcp` only in `mcp_server`.

## Manual

- Real run of the CLI on `https://www.youtube.com/watch?v=nBVuemyrMgE` with `-m tiny`.
- From the Codex app with the project trusted: ask the agent to transcribe that video through the MCP tool, with workspace-write sandbox.
