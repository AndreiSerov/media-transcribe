# 04: Bare `openrouter`: choosing a model and reusing Transcripts

**What to build:** `-m openrouter` picks the model by language and returns an already stored Cloud Transcript whatever Cloud model made it. See the spec's Choosing for bare `openrouter` and Library.

**Blocked by:** 02

**Status:** ready-for-agent

- [x] Without `-l`, or for a language not in the table, the model is `microsoft/mai-transcribe-2.5`. With `-l`, the table decides.
- [x] Which languages MAI supports is checked in its provider's documentation. Languages it lacks go to `elevenlabs/scribe-v3` only if that model's documentation lists them. The table's comment names the sources. Scribe's word times are untested, so the ticket's report says so.
- [x] Bare `openrouter` returns the newest stored Cloud Transcript of the Source key, and with `-l` the newest in that language. A local Transcript is never returned. `--force` transcribes again.
- [x] The second lookup, after waiting for the lock, follows the same rule.
- [x] stderr names the full model of the reused Transcript.
- [x] `export -m` accepts `openrouter` and full names by the same rules, and `list` shows the full name.
- [x] README explains the choice and the reuse.
