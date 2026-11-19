# An MCP server, not a sandbox rule or a CPU fallback, for agents in a sandbox

Codex and the ChatGPT app run shell commands in a seatbelt sandbox without the Metal GPU, where `import mlx.core` fails with `No Metal device available`, so mlx can't even fall back to the CPU. We give agents an MCP server instead, because Codex starts the MCP servers of a trusted project outside its sandbox (the `--trust` help of codex-cli 0.169: "including MCP commands outside the sandbox"), and the server runs each Run in a child process so that memory, cancellation and a crash in mlx stay out of the server.

## Considered Options

- A Codex `prefix_rule` with `decision = "allow"` for `uv run media-transcribe`: runs that one command unsandboxed, but only for Codex and only as a shell command, with no queue or progress.
- `faster-whisper` on the CPU when Metal is missing: works in any sandbox and on Linux, but adds a dependency and is several times slower. It stays the likely adapter for a Linux server.
