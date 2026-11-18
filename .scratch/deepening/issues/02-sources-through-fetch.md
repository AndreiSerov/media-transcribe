# 02 Test sources through fetch with recorded yt-dlp results

Status: ready-for-agent
Spec: `.scratch/deepening/spec.md`

## What to build

The interface of `sources` becomes `fetch`, `Media` and `SourceError`. Rename `slugify`, `build_options`, `pick_entry` and `pick_title` with a leading underscore; behaviour stays the same. Update `scripts/record-fixture` to the new name of `build_options`.

Rewrite `tests/test_sources.py` so every test goes through `sources.fetch`. Fake `sources.YoutubeDL` with one class whose `extract_info` returns a given result (deep-copied per call) and records the options it was built with, and whose `download` writes `source.m4a` from `outtmpl`. Load recorded results from `tests/fixtures/`:

- `youtube-video.json`: `https://www.youtube.com/watch?v=nBVuemyrMgE`, a single video, recorded with item 1.
- `podcast-feed-item-2.json`: `https://feeds.npr.org/510318/podcast.xml`, recorded with item 2: a playlist with `playlist_count` 500 and one entry.

Boosty keeps hand-written results in the shape already in the tests (one video not wrapped in a playlist; several videos with `entries`), now passed through `fetch`.

## Acceptance checks

Write these as tests first, all through `fetch`:

- YouTube fixture: `media.title` is the fixture's `title`; the folder name is the slug of that title, cut to 80 characters, then `-nBVuemyrMgE`; `media.path` is `<folder>/source.m4a`; no "items" warning on stderr.
- Feed fixture with `item=2`: the title is the entry's title, not `Up First from NPR`; the folder ends with the first 12 id characters with only word characters and `-` kept; stderr says `500 items; using item 2`; the options passed to `YoutubeDL` have `playlist_items == "2"`.
- Boosty single and several videos: the title comes from `alt_title`, and the folder doesn't start with `Video`.
- A Cyrillic title keeps its letters in the folder name; a title of only punctuation gives a folder starting with `untitled` or the id alone (current behaviour of the slug: write down what it does today and keep it).
- A title of 200 characters gives a slug of 80 before the id.
- A playlist with only `None` entries raises `SourceError`.
- Cookies: options carry `cookiesfrombrowser == ("firefox",)` only when `browser="firefox"` is passed, and no such key otherwise.
- The existing local-file, not-a-URL and paid-content error tests still pass through `fetch`.
- No test imports a name starting with `_` from `sources`, except the fake's monkeypatch of `sources.YoutubeDL`.

## Out of scope

`transcribe`, `cli`, the pipeline module and the MCP server.
