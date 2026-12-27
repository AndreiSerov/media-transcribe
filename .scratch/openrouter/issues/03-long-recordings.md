# 03: Long recordings: Chunks and Seams

**What to build:** A recording of any length works. It is cut into Chunks that are sent one after another and joined so that the text reads as one recording. See the spec's Chunks, Joining, Language and Progress.

**Blocked by:** 02

**Status:** ready-for-agent

- [x] Chunks are 15 minutes long and each starts 10 seconds before the previous one ends. A recording that fits in one Chunk sends one request, and no Chunk holds only the overlap.
- [x] Joining is a pure function following the spec's rule: equal words at most 0.7 s apart, runs of two or more first, then the nearest to the middle; with no candidate, the middle by time.
- [x] Joining tests: a word cut at the edge of either Chunk, different wording in the overlap, silence in the overlap, repeats ("да-да-да") at the Seam, no match, three Chunks. Word times never go backwards in the result.
- [x] A segment may run across a Seam; its times are right for the whole recording.
- [x] A silent Chunk between two with speech gives no text and no error.
- [x] `-l` goes with every Chunk and is stored. Without it, the Transcript records the language covering the most time.
- [x] The `transcribe` progress is the share of Chunks done, ending at 1.0 once.
- [x] The cost is the sum over all Chunks.
- [x] Temporary Chunk files are removed after success and after failure, and a local Source is never changed.
