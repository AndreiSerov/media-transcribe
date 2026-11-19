# 06: One Run at a time per machine

**What to build:** Only one Run uses Whisper at a time across every terminal and every MCP server on the machine. A Run that has to wait says so and, once it gets the lock, returns a Transcript another process stored meanwhile instead of running Whisper again. See the spec's Library and Pipeline sections.

**Blocked by:** 05

**Status:** ready-for-agent

- [ ] The lock is `flock` on a lock file next to the Library database; code never deletes the file and doesn't use its content.
- [ ] A Run that finds no stored Transcript takes the lock, prints "waiting for another Run" to stderr while it waits, and looks the Library up again once it holds the lock.
- [ ] Two real Pipeline processes on one Library and one Source: one runs the fake Whisper, the other waits and returns the stored Transcript without calling Whisper.
- [ ] A process killed while holding the lock leaves it free for the next Run.
- [ ] A reused Transcript (found before locking) never takes the lock.
- [ ] A Run that waited for the lock longer than 10 minutes resolves its Source again before fetching, because the media URLs in a resolved yt-dlp entry expire (YouTube's after a few hours, and a 403 was seen once). If the Source key changed in between, the Run says so on stderr and uses the new resolution.
