# 10: MCP server runs each Run in a child process

**What to build:** The MCP server starts every Run as a child process, so the server stays small when idle, never imports Whisper, survives a crash inside a Run, and leaves no child behind when it dies. See the spec's child-process entry and MCP server sections and ADR 0001.

**Blocked by:** 05

**Status:** ready-for-agent

- [ ] A child-process entry runs one Pipeline Run; its stdout is JSON Lines (progress events, then exactly one result line `{"ok": true, "path": …}` or `{"ok": false, "error": …}` for a `UserError`); its stderr is a log; it exits when its stdin reaches EOF.
- [ ] The server starts the child in its own process group with a pipe on stdin, and returns the result line's path or error.
- [ ] A child that ends without a result line gives a tool error with the exit code and the last 20 lines of its stderr.
- [ ] The tool takes `out` and `force`; the Metal error says the MCP server must run outside the sandbox, which Codex does only for a trusted project.
- [ ] The remembered-Metal flag and the import lock in the Transcript module are gone, with their tests; the "no Metal gives a clear error" test stays.
- [ ] The command that starts the child is a seam the tests replace with a stub script (waits, prints a result, crashes, ignores signals).
- [ ] A test kills a real server process during a stub Run and checks the child is gone.
- [ ] An end-to-end test: a real server process starts a real child Pipeline on a local file, with a fake `mlx_whisper` package on the child's import path, and gets an Export path.
- [ ] The server process doesn't import `mlx_whisper` (checked in a test).
