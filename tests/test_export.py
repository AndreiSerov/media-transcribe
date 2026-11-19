import json
import os

import pytest

from media_transcribe import export, library
from media_transcribe.transcript import Segment, Transcript


def stored():
    lib = library.open_library()
    lib.store(
        "YouTube:abc:1",
        source="https://youtu.be/abc",
        title="Title",
        transcript=Transcript((Segment(3725.9, 3727.0, "  Привет. "),), "ru", "tiny"),
    )
    return lib.find("YouTube:abc:1", model="tiny", language=None)


def test_the_text_export_has_one_timestamped_line_per_segment(tmp_path):
    path = export.write(stored(), tmp_path / "out", "title-abc", with_json=False)
    assert path == tmp_path / "out" / "title-abc.txt"
    assert path.read_text(encoding="utf-8") == "[01:02:05] Привет.\n"
    assert [p.name for p in path.parent.iterdir()] == ["title-abc.txt"]


def test_the_json_export_has_metadata_and_segments_beside_the_text(tmp_path):
    path = export.write(stored(), tmp_path, "title-abc", with_json=True)
    raw = (tmp_path / "title-abc.json").read_text(encoding="utf-8")
    assert "Привет" in raw
    saved = json.loads(raw)
    assert saved["source"] == "https://youtu.be/abc"
    assert saved["key"] == "YouTube:abc:1"
    assert (saved["title"], saved["model"], saved["language"]) == ("Title", "tiny", "ru")
    assert saved["duration"] == 3727.0
    assert saved["segments"] == [{"start": 3725.9, "end": 3727.0, "text": "  Привет. "}]
    assert path.suffix == ".txt"


def test_a_repeated_export_overwrites(tmp_path):
    first = stored()
    export.write(first, tmp_path, "s", with_json=False)
    (tmp_path / "s.txt").write_text("stale")
    export.write(first, tmp_path, "s", with_json=False)
    assert (tmp_path / "s.txt").read_text(encoding="utf-8") == "[01:02:05] Привет.\n"


def test_a_failed_write_leaves_the_earlier_export_intact(tmp_path, monkeypatch):
    good = stored()
    path = export.write(good, tmp_path, "s", with_json=False)
    before = path.read_text(encoding="utf-8")

    def fail(*args):
        raise OSError("interrupted")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="interrupted"):
        export.write(good, tmp_path, "s", with_json=True)
    assert path.read_text(encoding="utf-8") == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["s.txt"]
