# 08: Import the old Transcript folders

**What to build:** `media-transcribe import <folder>` moves Transcript folders in today's shape (`transcript.json` with source, title, model and Whisper segments) into the Library, and leaves the folders in place. See the spec's Pipeline section on import.

**Blocked by:** 05

**Status:** ready-for-agent

- [ ] Test fixtures copy the shape of a real `transcript.json` from `transcripts/` with the text replaced, never real private content.
- [ ] For a URL Source the Source key comes from yt-dlp metadata without downloading; for a local Source from the content hash when the file exists, else from the path.
- [ ] A folder whose Transcript is already in the Library is skipped with a line saying so; importing twice adds nothing.
- [ ] A folder without `transcript.json`, or with one that can't be read, is reported on stderr and the import carries on.
- [ ] The import prints a summary (imported, skipped, failed) to stderr and touches no file in the folder.
- [ ] README documents the command.
