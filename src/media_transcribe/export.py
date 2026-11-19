"""Write a Transcript from the Library to files other tools can read."""

import json
from pathlib import Path

from media_transcribe.transcript import Stored


def stamp(seconds: float) -> str:
    total = int(seconds)
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def write(stored: Stored, out: Path, slug: str, *, with_json: bool) -> Path:
    """Write `<out>/<slug>.txt`, and `<slug>.json` too when asked; return the .txt path."""
    out.mkdir(parents=True, exist_ok=True)
    text_path = out / f"{slug}.txt"
    segments = stored.transcript.segments
    text_path.write_text(
        "".join(f"[{stamp(s.start)}] {s.text.strip()}\n" for s in segments), encoding="utf-8"
    )
    if with_json:
        saved = {
            "key": stored.key,
            "source": stored.source,
            "title": stored.title,
            "model": stored.transcript.model,
            "language": stored.transcript.language,
            "duration": stored.duration,
            "created_at": stored.created_at,
            "segments": [{"start": s.start, "end": s.end, "text": s.text} for s in segments],
        }
        (out / f"{slug}.json").write_text(
            json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    return text_path
