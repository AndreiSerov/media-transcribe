# 12: MCP progress notifications

**What to build:** When the client passes a progress token, the MCP server turns the child's progress events into MCP progress notifications, so an agent sees how far a long Run is. See the spec's MCP server section.

**Blocked by:** 09, 10

**Status:** ready-for-agent

- [ ] With a progress token, the client receives progress notifications for the download and then Whisper, with increasing values, before the result.
- [ ] Without a token none are sent and the result is unchanged.
- [ ] Calls that joined one Run (ticket 11, if done) each get the notifications on their own token.
- [ ] Tested through the in-memory client with a stub child printing progress events.
