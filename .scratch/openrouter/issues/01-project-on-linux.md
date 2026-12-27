# 01: The project on Linux

**What to build:** The package installs and `scripts/check` passes on a Linux machine, where `mlx-whisper` isn't installed. A Run that would need a local model there fails before any download and says to pass `-m openrouter`. Nothing changes on Apple Silicon. See the spec's Packaging, Key and Testing Decisions.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] `mlx-whisper` and `huggingface-hub` are installed only on Apple Silicon, through platform markers, and the lock file is updated.
- [ ] On other machines a Run with a local model fails after the Library lookup and before the download. The message names `-m openrouter`. A stored local Transcript is still returned there.
- [ ] The check for the machine can be replaced in tests, so both cases are tested on both systems.
- [ ] On a Mac without Metal (an agent's sandbox) the existing message about the MCP server is unchanged.
- [ ] The missing-ffmpeg message suggests `brew` only on macOS and names the package on Linux.
- [ ] The test that reads the installed `mlx-whisper` is skipped with a reason where the package isn't installed.
- [ ] `scripts/check` passes on this Linux server, and CI runs it on Linux as well as macOS.
- [ ] README and the Linux section of AGENTS.md match.
