# 10: After the MVP

**What to build:** Nothing yet. These are minor review findings the user's choice of an MVP leaves for later. Each was confirmed on made-up input unless it says otherwise.

**Blocked by:** 09

**Status:** needs-triage

Text of a Transcript:

- [ ] When one letter of the answer's `text` differs from its words, as with a note such as `[crowd talking noise]` from `fish-audio`, the whole Chunk loses the punctuation and spacing that only the text has. Align the two instead.
- [ ] A word cut at the end of the overlap comes twice (`tomor tomorrow`) when the next Chunk times it after the overlap.
- [ ] Silence before a late audio track or in a gap is kept. Preparing the audio in two passes (one fixed format first, then `aresample`) worked on 25 files; `aresample` alone lost speech or added false silence.

Paying twice for one recording:

- [ ] Codes of languages on neither provider's list count as one too (`eu`/`eus`/`baq` and about 85 more ISO 639 pairs).
- [ ] A detected language reported by a name outside Qwen's 30, such as `ukrainian`, is stored as its code.
- [ ] `cmn` counts as `zh`, `jw` as `jv`, `iw` as `he`, `in` as `id`, and a region such as `en-US` is dropped.

Failures:

- [ ] A connection dropped in an answer without `Content-Length` is retried.
- [ ] A TLS certificate failure is not retried.
- [ ] A negative or past `Retry-After` gives the growing pause, not none.
- [ ] A malformed 200 answer (very deep JSON, a cost of 400 digits) is a `CloudError`, not a traceback.
- [ ] Media with a video track only gets the clear "no audio" error; now it shows ffmpeg's own message.
- [ ] A 402 answered before a large upload ends is shown as such; now it can look like a broken connection and be retried.
- [ ] Ctrl-C prints the cost already paid.
- [ ] A `marker` in the MCP child's answer that is a list or an object no longer hides the error text.

Tidying:

- [ ] `test_the_cloud_lock_is_no_other_librarys_whisper_lock` ends with an assertion that can never fail by itself.
- [ ] The docstring of `tests/stub_child.py` lists the modes `keycyrillic` and `mentions`, and says that `slow` also writes `out`.
- [ ] The `Progress` type says that a progress object may have `close`.

For the user to decide: in the MCP server, a call with `force` that joins a running call without it can get the old stored Transcript, and is not told. The README documents that they share a Run, and it was so before the Cloud models.

Known and left alone: two Libraries in one folder that differ only in extension (`library.db`, `library.sqlite`) share their Media folders. It was so before the Cloud Runs, and changing it would rename the documented `library-media/`.
