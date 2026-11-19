# 11: MCP joins repeated calls and cancels Runs

**What to build:** Calls for the same Run share it, `force` joins a Run in progress, and a cancelled call stops its Run when no other call waits for it. See the spec's MCP server section.

**Blocked by:** 10

**Status:** ready-for-agent

- [ ] Calls with the same Source, model, language, Item and absolute `out` share one child; the second gets the same path; a stub child counts one start.
- [ ] A forced call that matches a Run in progress joins it rather than starting another.
- [ ] Cancelling one of two waiting calls leaves the child running and the other call gets its result; cancelling the last one kills the child's process group.
- [ ] A finished Run is forgotten, so a later identical call goes to the Pipeline (which reuses the stored Transcript).
- [ ] The server's `CapacityLimiter(1)` goes: the Library's Run lock already queues Whisper across processes, and the limiter makes a call whose Transcript is stored wait behind another call's whole Run without saying why (ticket 10 review). A test shows a reused call returns while another Run is in progress.
- [ ] The tool description says a Run takes minutes, Runs queue one at a time, and a retry joins an earlier Run.
