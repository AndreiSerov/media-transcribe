# 09: Review leftovers

**What to build:** Minor findings of the reviews, collected so that they don't hold up the tickets. None gives a wrong result on an answer seen so far.

**Blocked by:** 03, 04, 05, 06, 07

**Status:** ready-for-agent

From the review of 02 (all confirmed on made-up input):

- [ ] Take the spacing between words from the answer's own `text` when its characters match the words. Without it, an answer where no word starts with a space splits numbers and Latin pieces in Chinese text (`在 20 24 年`), and one stray leading space glues a whole answer together (`Hellotheremyfriend`).
- [ ] A closing mark returned as its own word (`」`, a second `！`) stays on the line it closes.
- [ ] Curly quotes and `…` get no spaces around them inside Chinese text.
- [ ] An empty MP3 no longer garbles the error message (the base64 removal replaces an empty string).

From the review of 04 (all confirmed, each pays twice for one recording):

- [ ] Codes of languages on neither provider's list count as one too (`eu`/`eus`/`baq`, `sq`/`alb`, `bo`/`tib` and about 85 more ISO 639 pairs), because a full name can use a model that knows them. The README sentence about this limit goes.
- [ ] Other codes in real use: `cmn` counts as `zh`, `jw` as `jv`, `iw` as `he`, `in` as `id`, and a region such as `en-US` is dropped.
- [ ] A detected language reported by name (`english`) is stored as its code.

From the review of 06:

- [ ] `test_the_cloud_lock_is_no_other_librarys_whisper_lock` has a final assertion that can never fail by itself; drop it.

From the review of 07 (all confirmed):

- [ ] A key variable holding a byte that is not valid UTF-8 no longer fails every Run, local ones included. `read_stderr` measures it with `os.fsencode`.
- [ ] A `marker` in the child's answer that is a list or an object no longer hides the error text.
- [ ] The docstring of `tests/stub_child.py` lists the modes `keycyrillic` and `mentions`, and says that `slow` also writes `out`.

For the user to decide: in the MCP server, a call with `force` that joins a running call without it can get the old stored Transcript, and is not told. The README documents that they share a Run, and it was so before the Cloud models.

Known and left alone: two Libraries in one folder that differ only in extension (`library.db`, `library.sqlite`) share their Media folders. It was so before the Cloud Runs, and changing it would rename the documented `library-media/`.
