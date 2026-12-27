# 09: Review leftovers

**What to build:** The review findings that touch privacy, money or a misleading message. The other minor findings wait in ticket 10.

**Blocked by:** 03, 04, 05, 06, 07

**Status:** ready-for-agent

- [x] Cancelling a Cloud Run through the MCP server leaves no copy of the recording in the temporary folder. Now the child is killed, so its `recording.mp3` stays.
- [x] A request that runs over the overall limit is closed before its retry is sent, so one Chunk never has two requests open.
- [x] When a try that timed out may have been paid for, the cost line says "at least", because the sum may be short.
- [x] Media without any audio samples gives a clear error before anything is sent. Now ffmpeg writes an empty MP3 and an empty request goes out.
- [x] An `OPENROUTER_API_KEY` holding a byte that is not valid UTF-8 no longer fails every Run through the MCP server, local ones included. `read_stderr` measures it with `os.fsencode`.
