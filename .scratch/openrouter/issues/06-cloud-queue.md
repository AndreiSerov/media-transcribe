# 06: A separate queue for Cloud Runs

**What to build:** A Cloud Run doesn't wait for a local Whisper Run, and two Cloud Runs of one Source are paid for once. See the spec's Locks and Media.

**Blocked by:** 02

**Status:** ready-for-agent

- [x] Cloud Runs take their own `flock` file next to the Library's lock, with the same rules: never deleted, freed by the OS when the process dies.
- [x] A Cloud Run finishes while another process holds the Whisper lock, tested with real processes.
- [x] Two Cloud Runs of one Source in two processes: one sends requests, and the other waits, says so on stderr, and returns the stored Transcript.
- [x] A local and a Cloud Run of one URL at the same time use separate Media folders, and neither deletes the other's.
- [x] README's description of the lock and of the Media folder matches.
