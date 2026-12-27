# 10: After the MVP

**What to build:** Nothing yet. These are minor review findings the user's choice of an MVP leaves for later. Each was confirmed on made-up input unless it says otherwise.

**Blocked by:** 09

**Status:** needs-triage

Text of a Transcript:

- [ ] Take the spacing between words from the answer's own `text` when its characters match the words. Without it, an answer where no word starts with a space splits numbers and Latin pieces in Chinese text (`在 20 24 年`), and one stray leading space glues a whole answer together.
- [ ] A closing mark returned as its own word (`」`, a second `！`) stays on the line it closes. Seen in a real answer: a `。` after a line cut at 15 seconds opened the next line.
- [ ] Curly quotes and `…` get no spaces around them inside Chinese text.
- [ ] A word cut at the end of the overlap comes twice (`tomor tomorrow`) when the next Chunk times it after the overlap.
- [ ] Silence before a late audio track or in a gap is kept. Preparing the audio in two passes (one fixed format first, then `aresample`) worked on 25 files; `aresample` alone lost speech or added false silence.

Paying twice for one recording:

- [ ] Codes of languages on neither provider's list count as one too (`eu`/`eus`/`baq` and about 85 more ISO 639 pairs).
- [ ] `cmn` counts as `zh`, `jw` as `jv`, `iw` as `he`, `in` as `id`, and a region such as `en-US` is dropped.
- [ ] A detected language reported by name (`english`) is stored as its code.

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
