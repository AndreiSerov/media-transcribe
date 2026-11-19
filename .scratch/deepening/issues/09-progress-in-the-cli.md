# 09: Progress in the CLI

**What to build:** While a Run works, the CLI shows one progress bar on stderr: the download first, then Whisper. See the spec's Pipeline and CLI sections.

**Blocked by:** 05

**Status:** ready-for-agent

- [ ] The Pipeline reports progress through a callback as a stage and a fraction; download progress comes from yt-dlp's progress hooks; Whisper progress from its progress bar where possible, otherwise per stage.
- [ ] The CLI draws the bar on stderr only; stdout still carries only the Export path.
- [ ] A reused Transcript shows no bar.
- [ ] Tests drive the callback through the fakes (fake yt-dlp calling the hooks, fake Whisper reporting progress) and check what reaches stderr.
