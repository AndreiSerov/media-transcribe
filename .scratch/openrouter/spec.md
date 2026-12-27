# Transcribe through OpenRouter

Status: ready-for-agent

Grilled with the user on 2026-12-27. The user confirmed the test seams and the items marked *(spec)*, which were added while writing this spec.

## Problem Statement

- On my Linux server I can't transcribe at all: Whisper runs through `mlx-whisper`, which needs the Metal GPU of a Mac.
- On the Mac a long recording keeps the GPU busy, and the next Run waits for it.
- My recordings are in various languages, and Whisper is weak on some of them: in the probe its hosted version dropped whole Russian sentences.

## Solution

I add `-m openrouter` to a Run, and its audio is transcribed by a Cloud model through OpenRouter. The result is the same as today: a Transcript in the Library and an Export whose path is printed. An hour of audio should take well under a minute after the download and cost about $0.10. I can name any other model on OpenRouter without a code change. Audio leaves the machine only when I name the cloud.

## User Stories

1. As a CLI user, I want `-m openrouter` to transcribe with the recommended Cloud model, so that I needn't know model names.
2. As a CLI user, I want `-m openrouter -l <code>` to use the best Cloud model for that language, so that I get good text without comparing models.
3. As a CLI user, I want `-m openrouter/<author>/<model>` to use exactly that model, so that I can try a new or a free one without a code change.
4. As a CLI user, I want the local `turbo` to stay the default, so that audio never leaves the machine unless I ask.
5. As a user of the Linux server, I want a Run with a local model to fail before any download and tell me to pass `-m openrouter`, so that I know what to do.
6. As a user of the Linux server, I want the package to install without `mlx-whisper`, so that setup doesn't depend on Apple libraries.
7. As a Linux user, I want the missing-ffmpeg message to fit my system, so that it doesn't send me to `brew`.
8. As a CLI user, I want a Cloud Transcript stored in the Library under its full model name, so that I can see what made it.
9. As a CLI user, I want a repeated Run with the same full model name to return the stored Transcript, so that I don't pay twice.
10. As a CLI user, I want bare `-m openrouter` to return the newest Transcript of any Cloud model, so that a changed default doesn't make me pay again.
11. As a CLI user, I want that reuse to respect `-l`, so that I never get another language than I asked for.
12. As a CLI user, I want stderr to name the model of a reused Transcript, so that I know which one I got.
13. As a CLI user, I want `--force` to transcribe again in the cloud, so that I can redo a bad result.
14. As a CLI user, I want a stored Transcript returned without a key or a network request to OpenRouter, so that reuse always works.
15. As a CLI user, I want `export -m` to accept Cloud model names, so that I can get such a Transcript again.
16. As a CLI user, I want `list` to show the full Cloud model name, so that I can tell Transcripts apart.
17. As a CLI user, I want recordings of any length to work, so that I needn't split them myself.
18. As a reader, I want no doubled or missing words where two Chunks meet, so that the text reads as one recording.
19. As a reader, I want `.txt` lines of readable length with correct times, so that I can find a place in the recording.
20. As a CLI user, I want a recording that changes language to be transcribed in each of them, so that no part is lost.
21. As a CLI user, I want a stretch of music or silence to give no text and no error, so that it doesn't break the Run.
22. As a CLI user, I want a progress bar while Chunks are processed, so that I can see how far the Run is.
23. As a CLI user, I want the cost of the Run on stderr, so that I know what I spend.
24. As a CLI user, I want short outages and rate limits retried, so that they don't fail a Run.
25. As a CLI user, I want a clear message when my credit has run out, so that I know to top it up.
26. As a CLI user, I want a missing key reported before the download, so that I don't wait for nothing.
27. As a CLI user, I want a clear error when a model returns no word times or doesn't exist, so that I can pick another.
28. As a CLI user, I want downloaded Media kept after a failed Run, so that a rerun doesn't download it again.
29. As a CLI user, I want my local files never changed or deleted, so that the tool stays safe.
30. As a Mac user, I want a Cloud Run to start while a local Run uses the GPU, so that I don't wait for it.
31. As a user with several terminals and agents, I want two Cloud Runs of one Source to end in one payment, so that I don't pay twice.
32. As a user, I want a local and a Cloud Run of one Source at the same time not to delete each other's Media, so that both succeed.
33. As an agent, I want the `transcribe` tool to accept Cloud model names, so that I can work on a machine without Metal.
34. As a user of agents, I want the tool's default to stay local and its description to say that `openrouter` uploads the audio and costs money, so that an agent doesn't choose it unasked.
35. As an owner of a public repository, I want the key never printed, logged, stored or passed as an argument, so that it can't leak.
36. As a reader of the README, I want it to say which audio leaves the machine and that a provider may keep it, so that I can decide.
37. As a developer, I want the tests and `scripts/check` to need no key, network, ffmpeg or Metal, so that they run on the Mac, on Linux and in CI.

## Implementation Decisions

**Model names.** A model is a local name (`turbo`, `large-v3`, `tiny`), `openrouter`, or `openrouter/<author>/<model>`, where the last part may carry a suffix such as `:free`. Anything else is rejected with the accepted forms. The CLI, `export` and the MCP server share one check, so they agree.

**Choosing for bare `openrouter`.** With `-l`, a table in code from language to model; without `-l`, `moondream/parakeet-ultra`. It also takes the 25 European languages it knows; the others go to `microsoft/mai-transcribe-2.5`, or to Scribe when only that lists them. The default was MAI until the user asked for a cheaper one.

**Cloud module.** A new worker module next to `transcribe`, the only one that talks to OpenRouter (an import-linter contract checks it for the HTTP client it uses). Its interface mirrors `transcribe`: a Media file, a model, a language and a progress callback in, a Transcript and its cost out. Cutting, requests, retries, joining and segment building stay inside. The Pipeline picks the module by the model name. HTTP goes through the standard library *(spec)*.

**Request.** `POST /api/v1/audio/transcriptions` as JSON with base64 `input_audio`, `verbose_json`, word and segment times, and the language when given. No `provider` restriction. The client waits longer than the documented 60 s provider timeout.

**Chunks.** ffmpeg makes mono MP3 at 16 kHz and 64 kbit/s, 15 minutes long, each starting 10 seconds before the previous one ends. They are sent one after another. Silence before a late audio track or in a gap inside it is not kept, so in such Media the times after it are early by its length. An ffmpeg filter that kept it lost speech or added false silence on other files, so the user chose the simple way.

**Joining.** A pure function over `difflib.SequenceMatcher`. Times of the later Chunk are shifted by its start. In the overlap, equal words (ignoring case, punctuation and `ё`/`е`) whose times differ by at most 0.7 s are candidates; runs of two or more are preferred, then the one nearest the middle, and the Seam goes there. With no candidate the Seam is the middle by time, and a word both Chunks heard there under different wording is taken once; but when one Chunk has no words in the overlap, all of the other's are kept. Equal words are paired by the nearest time, or by their order alone when that pairs more and leaves fewer unpaired in between. A word whose time breaks the order goes between its neighbours, which keep theirs.

**Segments.** Built from words, by pauses and sentence ends with an upper length, because MAI and Grok often return five minutes as one segment. Pieces of a word that a model returns separately (Whisper does) are put together first. Words that meet in a script written without spaces (Han, Kana, Thai, Lao, Khmer, Burmese) are joined without one, and 。？！ end a sentence too.

**Language.** `-l` goes with every Chunk and is stored. Without it each Chunk detects its own, and the Transcript records the one that covers the most time.

**Spelling.** Words are written as in the answer's `text`, which may alone have the punctuation, when its letters are those of the words. Tags such as `<|speaker:0|>` are dropped.

**Answers without word times.** Text without words is an error naming the model. No text and no words is silence and gives nothing *(spec)*. The catalogue is not consulted, because it was wrong for Voxtral.

**Failures.** 429, 5xx and timeouts are retried up to 3 times with a growing pause, honouring `Retry-After` *(spec)*. Then the Run fails; finished Chunks are dropped and downloaded Media is kept. 402 says the OpenRouter credit has run out. Other errors show the status and OpenRouter's message, never the request or the key.

**Key.** Only from `OPENROUTER_API_KEY`. It is checked when a Cloud Run is really needed: after the Library lookup, before the download. The same point checks that a local model can run on this machine.

**Cost.** Summed from `usage.cost` and printed on stderr when the Run ends, also when it fails after paid Chunks *(spec)*.

**Library.** No schema change. One new lookup: the newest Transcript of a Source key from any Cloud model, in the asked language when one is given. Bare `openrouter` uses it for a Run and for `export`; full names use the existing exact lookup. A local Transcript is never returned for a Cloud model.

**Locks and Media.** Cloud Runs take their own `flock` next to the Library's, with the same second lookup after waiting, so they queue among themselves and not behind Whisper. Media of a Cloud Run is downloaded to a folder separate from a local Run's.

**Progress.** The existing `transcribe` stage, by the share of Chunks done.

**MCP server.** Same model check, same join key and child process. The child inherits the server's environment, so the key must be set there. The tool description carries the warning of story 34.

**Packaging.** `mlx-whisper`, and `huggingface-hub`, which only it needs, get an Apple Silicon marker.

**Documents.** README (requirements, `-m`, key, cost, what leaves the machine), AGENTS.md (Linux section), ADR 0003 and the glossary terms Cloud model, Chunk and Seam (the last two documents are written).

## Testing Decisions

Tests go through an interface and check what a caller sees: the Export, stdout and stderr, the Library's answers, the requests sent. **Seams, confirmed by the user:**

- **Pipeline and CLI**, the existing main seam. Most stories are tested here, with a real SQLite Library and real locks, as today.
- **Two new fakes** beneath it, both at the edge of the cloud module:
  1. **The HTTP call to OpenRouter**, answering from recorded real responses of MAI and Grok, and with 402, 429, 5xx and timeouts.
  2. **The ffmpeg call** that measures and cuts audio, because tests may not rely on the machine's ffmpeg.
- **Joining and segment building** tested directly as pure functions, because their edge cases are too many for whole Runs: a word cut at the edge, different wording in the overlap, silence, repeats ("да-да-да") at the Seam, no match, audio shorter than one Chunk, three Chunks, the main language of a mixed recording.
- **MCP server**, through the existing in-memory client and stub child: accepted and rejected names, the default, the description.

Prior art: the `ytdlp` fixture fed by recorded results, the Whisper fake, the Pipeline tests and the lock test across processes. Recorded responses come from a public clip and are checked for the account's `user_id` before they are committed.

`manual`, reported as not run until done: a real Cloud Run on a short public clip, and one on a public recording longer than 15 minutes, checking the text around the Seam; the install on Linux.

## Out of Scope

- Live text while a Run goes on, live broadcasts and microphones.
- Sending Chunks in parallel, and resuming from a finished Chunk.
- Speaker labels.
- A spending limit in the program; the user's key has its own.
- Synchronising Libraries between machines.
- Limiting providers by data retention.
- `faster-whisper` on the server.

## Further Notes

### What the probe showed (2026-12-27)

Four models on four 5-minute cuts of public talks and an interview, scored against YouTube's manual subtitles with fillers removed. Total cost about $0.17.

| Model | WER Russian (2 clips) | WER English (2 clips) | Time per 5 min | $/hour | Word times |
|---|---|---|---|---|---|
| `microsoft/mai-transcribe-2.5` | 9.4, 13.5 | 1.6, 5.1 | about 2 s | 0.10 | yes |
| `x-ai/grok-stt-2.0` | 9.4, 13.7 | 1.6, 5.4 | about 2 s | 0.10 | yes |
| `mistralai/voxtral-mini-transcribe-3-1` | 8.9, 11.9 | 1.1, 6.2 | 7-9 s | 0.21 | no |
| `openai/whisper-large-v3` | 20.1, 19.7 | 3.0, 6.3 | 5-6 s | 0.027 | yes |

- The subtitles are edited, so much of the Russian "error" of the first three is speech the subtitles leave out. Their order is not settled by two clips per language. Whisper dropped whole Russian sentences.
- DAIS-2 (David AI, 2026-12-21), mean WER over each model's own languages: MAI 7.7, Voxtral Mini 9.0, Scribe v3 14.1, Whisper large-v3 37.6. https://research.withdavid.ai/blog/dais
- MAI took 16.5 minutes in one request in 6.7 s. Longer requests are untried. The documented provider timeout is 60 s.
- The joiner was simulated on the saved answers: 71 seam positions in one Russian talk, the full recording against a 5-minute cut of it. MAI with MAI and MAI with Grok matched 71 of 71 with no doubled word or gap. Against Whisper 6 of 71 found no match, all where Whisper had dropped speech. Seams at a real chunk edge, other languages and overlapping speakers are untried.
- Voxtral answers 400 to `timestamp_granularities: ["word"]`, although the catalogue lists it.
- With little credit left, concurrent requests got 402 `in_flight_budget_exhausted`; the same requests succeeded one at a time.
- Requests were JSON with base64 `input_audio`. The multipart form is limited to 25 MB.
- Guide: https://openrouter.ai/docs/guides/overview/multimodal/stt.md

### To check while building

- Which languages MAI supports, and what serves the rest. Scribe v3 (`elevenlabs/scribe-v3`, 90+ languages) is the candidate and is untested. Until then the table may be empty.
- Whether `fish-audio/transcribe-2-pro:free` returns word times; the user may move to free models later.

### Linux server on 2026-12-27

`uv` and Node are installed; `ffmpeg` is missing. YouTube audio downloaded without a sign-in in the morning; later the same day it answered "Sign in to confirm you're not a bot". The key is in the gitignored `.env`, which the program doesn't load: `uv run --env-file .env media-transcribe ...`. Don't print or read the file. `uv sync` and `scripts/check` have not been run here.

### Cheaper models, 2026-12-27

Asked for after a 13-hour course cost $1.35 with MAI. Words missed or wrong, in % of the reference captions, on the probe's four five-minute clips (fillers a model adds are not counted), and the price of an hour:

| Model | Russian | English | $ per hour | Note |
|---|---|---|---|---|
| `microsoft/mai-transcribe-2.5` | 4.5, 3.1 | 0.9, 2.6 | 0.10 | |
| `fish-audio/transcribe-2-pro:free` | 4.5, not run | not run | 0 | about 50 requests a day; may be withdrawn |
| `moondream/parakeet-ultra` | 7.3, 5.8 | 1.1, 3.7 | 0.06 | the default; 25 European languages, nonsense for Chinese |
| `qwen/qwen3-asr-1.7b` | 10.0, 4.8 | 0.9, 3.7 | 0.027 | loses punctuation on long recordings; garbled part of a Chinese clip |
| `nvidia/nemotron-3.5-transcribe` | 5.5, 4.4 | 1.8, 5.1 | 0.06 | translated a Russian lecture into English |
| `nvidia/nemotron-3.5-asr-streaming-multilingual-0.6b` | 11.1, 7.3 | 1.9, 8.6 | 0.012 | |
| `openai/whisper-large-v3-turbo` | 13.5, 13.0 | 0.8, 5.2 | 0.012 | |

`cohere/transcribe-2` and `-nano` returned nonsense for Russian. Qwen was the default for a few hours. On a 16-minute Russian talk it had 12.8 punctuation marks per 100 words against 19.7 for `parakeet-ultra` and 22.7 for MAI and `fish-audio`, left whole minutes without any, and added a word at the Seam; `parakeet-ultra` joined there cleanly.
