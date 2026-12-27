# 02: A short recording through a named Cloud model

**What to build:** `-m openrouter/<author>/<model>` transcribes a recording that fits in one Chunk (up to 15 minutes) and ends as every Run does: a Transcript in the Library and an Export. The cost is shown on stderr. See the spec's Model names, Cloud module, Request, Segments, Answers without word times, Key and Cost.

**Blocked by:** 01

**Status:** ready-for-agent

- [ ] Real responses of `microsoft/mai-transcribe-2.5` and `x-ai/grok-stt-2.0` to a short public clip are recorded as fixtures by a script, without `user_id` or anything else about the account. If the implementer has no key, the user or the main session records them before the build.
- [ ] The two fakes the spec names, the HTTP call and the ffmpeg call, are the only new ones. Tests need no key, network or ffmpeg.
- [ ] The request carries the model without the `openrouter/` prefix, mono MP3 as base64, `verbose_json`, word and segment times, and the language only when `-l` is given. It has no `provider` field.
- [ ] A name is accepted as a local model, `openrouter`, or `openrouter/<author>/<model>` with an optional suffix such as `:free`. Anything else is an error listing the accepted forms. Bare `openrouter` uses the default model until ticket 04.
- [ ] The Transcript is stored under the full name. A second Run with that name returns it without a key or a request; `--force` transcribes again.
- [ ] Segments are built from words. A segment ends after `.`, `?`, `!` or `…`, at a pause of 1 second or more, or before it would exceed 15 seconds. No word is lost or repeated.
- [ ] Text without words is an error naming the model. No text and no words gives an empty Transcript without an error.
- [ ] A missing `OPENROUTER_API_KEY` fails after the Library lookup and before the download. An HTTP error shows the status and OpenRouter's message. The key and the request body never appear in output, checked by a test.
- [ ] stderr shows the cost of the Run; stdout holds only the Export path.
- [ ] Only the cloud module may import the HTTP client, checked by an import-linter contract.
- [ ] README covers `-m openrouter/...`, the key, the cost and that the audio goes to OpenRouter and a provider that may keep it. The claim that audio never leaves the machine now names local models only.

## Comments

- 2026-12-27: the fixtures `mai-transcribe-2.5.json` and `grok-stt-2.0.json` were recorded by hand before the build, not by `scripts/record-openrouter-fixture`, which has run only against the fakes. They were not recorded again.
