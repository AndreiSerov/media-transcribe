# Deepening and the MCP server

Status: ready-for-agent

## Problem

1. `transcribe` is a shallow module. `cli.main` carries the raw Whisper result from `transcribe.run` to `transcribe.write_outputs` and builds the json metadata itself, so `cli` knows the Whisper result shape, and the cli tests fake that shape.
2. `sources` makes `slugify`, `build_options`, `pick_entry` and `pick_title` public only for tests. The Boosty `Video-...` bug lived in how they were called with the real yt-dlp result. The tests build yt-dlp results by hand.
3. Codex and the ChatGPT desktop app run shell commands in a seatbelt sandbox without the Metal GPU. There `import mlx.core` fails with `ImportError: [metal::load_device] No Metal device available`, so the project only works with full access. Codex runs MCP servers of a trusted project outside the sandbox (the `codex --trust` help: "Save trust for this project and future chats, including MCP commands outside the sandbox").

## Solution

- **Transcript module** (`transcribe`): one call turns a Media file into a Transcript and returns the path of `transcript.txt`. The Whisper result shape, the stdout redirect and the file layout stay inside.
- **Source module** (`sources`): the interface is `fetch`, `Media` and `SourceError`. Tests go through `fetch`, with a fake `YoutubeDL` fed by results recorded from real yt-dlp (`tests/fixtures/`, re-recorded with `scripts/record-fixture`).
- **Pipeline** (`pipeline`): one call from a Source to a Transcript path, with the ffmpeg check. `cli` and the new MCP server both call it.
- **MCP server** (`mcp_server`, entry point `media-transcribe-mcp`): one `transcribe` tool. `.codex/config.toml` registers it for Codex with a long tool timeout. Without Metal, the Transcript module raises a user-facing error that names the MCP server, instead of a traceback.

## Implementation Decisions

- Layers, checked by import-linter: `cli | mcp_server` → `pipeline` → `sources | transcribe` → `errors`. yt-dlp only in `sources`, mlx-whisper only in `transcribe`, `mcp` only in `mcp_server`.
- `errors.UserError` is the one exception whose message is meant for the user. `SourceError` and the Transcript module's error subclass it. `cli` prints it to stderr and exits 1; the MCP server returns it as a tool error.
- stdout carries only the Transcript path for `cli`, and only the MCP protocol for the server. Everything else goes to stderr.
- MCP SDK: the official `mcp` package (`mcp.server.fastmcp.FastMCP`), stdio transport. The tool runs the pipeline in a worker thread so the server keeps answering while Whisper runs.
- Boosty stays covered by the hand-written results that match the real shape; there is no recorded Boosty fixture.

## Testing Decisions

- Test each module through its interface. Fake only the two external adapters: `mlx_whisper` (a stand-in module in `sys.modules`) and `yt_dlp.YoutubeDL` (fed by recorded results).
- The MCP server is tested through an in-memory MCP client session.
- `manual`: a real run on `https://www.youtube.com/watch?v=nBVuemyrMgE` (5 min) through the CLI, and through the MCP server from the Codex app in a trusted project.
