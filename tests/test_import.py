import copy
import json
from pathlib import Path

import pytest
from support import RESULT, fail_import, fake_whisper, load

from media_transcribe import cli, library, pipeline, sources

WATCH = "https://www.youtube.com/watch?v=nBVuemyrMgE"

# The shape of a Whisper result before ticket 04: everything Whisper returned, plus ours.
# The text is invented; only the fields copy a real transcript.json.
WHISPER_SEGMENT = {
    "id": 0,
    "seek": 0,
    "start": 0.0,
    "end": 4.5,
    "text": " Выдуманная первая фраза.",
    "tokens": [50364, 1234, 5678],
    "temperature": 0.0,
    "avg_logprob": -0.21,
    "compression_ratio": 1.3,
    "no_speech_prob": 0.01,
}


def old_whisper_json(source, title="Выдуманный заголовок", model="turbo"):
    return {
        "text": " Выдуманная первая фраза. Вторая фраза.",
        "segments": [
            WHISPER_SEGMENT,
            {**WHISPER_SEGMENT, "id": 1, "seek": 450, "start": 4.5, "end": 9.0, "text": " Вторая."},
        ],
        "language": "ru",
        "source": source,
        "title": title,
        "model": model,
    }


def slim_json(source, title="Short title", model="tiny"):
    return {
        "source": source,
        "title": title,
        "model": model,
        "language": "en",
        "segments": [{"start": 1.0, "end": 2.0, "text": " Invented line."}],
    }


def old_folder(root, name, data):
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "transcript.txt").write_text("[00:00:00] old text\n", encoding="utf-8")
    if data is not None:
        (folder / "transcript.json").write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )
    return folder


def snapshot(root):
    return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.rglob("*") if p.is_file()}


def test_an_old_url_folder_is_imported_by_its_metadata_key_and_a_later_run_reuses_it(
    has_ffmpeg, tmp_path, monkeypatch, capsys, ytdlp
):
    ytdlp.result = load("youtube-video.json")
    old = tmp_path / "old"
    old_folder(old, "Is-salt-nBVuemyrMgE", old_whisper_json(WATCH, "Is salt", model="turbo"))
    asked = fail_import(monkeypatch, "Whisper must not be imported")
    assert cli.main(["import", str(old)]) == 0
    err = capsys.readouterr().err
    assert "1 imported, 0 skipped, 0 failed" in err
    assert ytdlp.extractions == [False]
    assert ytdlp.processed == []
    assert asked == []
    calls = []
    fake_whisper(monkeypatch, lambda path, **options: calls.append(path) or RESULT)
    path = pipeline.run("https://youtu.be/nBVuemyrMgE", tmp_path / "out", model="turbo")
    assert calls == []
    assert path.read_text(encoding="utf-8") == (
        "[00:00:00] Выдуманная первая фраза.\n[00:00:04] Вторая.\n"
    )


def test_an_old_local_folder_gets_the_content_hash_key_when_the_file_exists(
    has_ffmpeg, tmp_path, monkeypatch, capsys
):
    audio = tmp_path / "in" / "call.mp3"
    audio.parent.mkdir()
    audio.write_bytes(b"x")
    old = tmp_path / "old"
    old_folder(old, "call", slim_json(str(audio)))
    assert cli.main(["import", str(old)]) == 0
    capsys.readouterr()
    moved = tmp_path / "elsewhere.mp3"
    audio.rename(moved)
    calls = []
    fake_whisper(monkeypatch, lambda path, **options: calls.append(path) or RESULT)
    path = pipeline.run(str(moved), tmp_path / "out", model="tiny")
    assert calls == []
    assert path.read_text(encoding="utf-8") == "[00:00:01] Invented line.\n"


def test_an_old_local_folder_whose_file_is_gone_is_keyed_by_its_path(tmp_path, capsys):
    old = tmp_path / "old"
    old_folder(old, "call", slim_json("/gone/call.mp3"))
    assert cli.main(["import", str(old)]) == 0
    capsys.readouterr()
    [stored] = library.open_library().list()
    assert stored.key == "path:/gone/call.mp3:1"
    assert cli.main(["export", stored.key, "-o", str(tmp_path / "out")]) == 0
    assert Path(capsys.readouterr().out.strip()).read_text(encoding="utf-8") == (
        "[00:00:01] Invented line.\n"
    )


def test_importing_twice_skips_with_a_line_and_adds_nothing(tmp_path, capsys):
    old = tmp_path / "old"
    old_folder(old, "call", slim_json("/gone/call.mp3"))
    cli.main(["import", str(old)])
    capsys.readouterr()
    assert cli.main(["import", str(old)]) == 0
    err = capsys.readouterr().err
    assert "call: already in the Library, skipped" in err
    assert "0 imported, 1 skipped, 0 failed" in err
    assert len(library.open_library().list()) == 1


def test_a_bad_folder_is_reported_and_the_import_carries_on(tmp_path, capsys):
    old = tmp_path / "old"
    old_folder(old, "a-missing", None)
    old_folder(old, "b-broken", None)
    (old / "b-broken" / "transcript.json").write_text("{not json", encoding="utf-8")
    old_folder(old, "c-no-segments", {"source": "/x.mp3", "title": "t", "model": "tiny"})
    old_folder(old, "d-good", slim_json("/gone/call.mp3"))
    (old / "stray.txt").write_text("an export", encoding="utf-8")
    code = cli.main(["import", str(old)])
    err = capsys.readouterr().err
    assert code == 1
    assert "a-missing: no transcript.json" in err
    assert "b-broken: can't read transcript.json" in err
    assert "c-no-segments" in err
    assert "1 imported, 0 skipped, 3 failed" in err
    assert len(library.open_library().list()) == 1


def test_a_source_that_yt_dlp_cannot_resolve_fails_only_its_folder(tmp_path, capsys, ytdlp):
    from yt_dlp.utils import DownloadError

    ytdlp.error = DownloadError("ERROR: Video unavailable")
    old = tmp_path / "old"
    old_folder(old, "gone-nBVuemyrMgE", slim_json(WATCH))
    old_folder(old, "kept", slim_json("/gone/call.mp3"))
    assert cli.main(["import", str(old)]) == 1
    err = capsys.readouterr().err
    assert "gone-nBVuemyrMgE: Video unavailable" in err
    assert "1 imported, 0 skipped, 1 failed" in err


def test_import_touches_no_file_in_the_folder_and_prints_nothing_on_stdout(tmp_path, capsys):
    old = tmp_path / "old"
    old_folder(old, "call", slim_json("/gone/call.mp3"))
    old_folder(old, "broken", None)
    before = snapshot(old)
    cli.main(["import", str(old)])
    assert capsys.readouterr().out == ""
    assert snapshot(old) == before


def test_importing_a_missing_folder_is_an_error(tmp_path, capsys):
    assert cli.main(["import", str(tmp_path / "nope")]) == 1
    assert "nope" in capsys.readouterr().err


def test_the_librarys_own_media_folders_are_not_reported(tmp_path, capsys, library_db):
    old = library_db.parent
    for name in ("library-media", "library-media/cloud"):
        (old / name / "some-video").mkdir(parents=True)
    old_folder(old, "call", slim_json("/gone/call.mp3"))
    assert cli.main(["import", str(old)]) == 0
    assert "1 imported, 0 skipped, 0 failed" in capsys.readouterr().err


FEED = "https://feeds.npr.org/510318/podcast.xml"


def feed_with(*newer_ids):
    """Today's feed: new episodes first, then the recorded one at the position it has now."""
    feed = load("podcast-feed-item-2.json")
    ep2 = feed["entries"][0]
    entries = []
    for number, id_ in enumerate(newer_ids, start=1):
        newer = copy.deepcopy(ep2)
        newer.update(id=id_, title=f"Newer {number}", playlist_index=number)
        entries.append(newer)
    ep2["playlist_index"] = len(entries) + 1
    feed["entries"] = [*entries, ep2]
    return feed, ep2


def old_ep2_folder(old):
    ep2 = load("podcast-feed-item-2.json")["entries"][0]
    return old_folder(
        old,
        sources._slugify(ep2["title"], ep2["id"]),
        {
            "source": FEED,
            "title": ep2["title"],
            "model": "turbo",
            "language": "en",
            "segments": [{"start": 0.0, "end": 1.0, "text": " Episode two."}],
        },
    )


def test_an_old_feed_folder_of_item_2_is_not_keyed_as_todays_item_1(
    has_ffmpeg, tmp_path, monkeypatch, capsys, ytdlp
):
    old = tmp_path / "old"
    old_ep2_folder(old)
    feed = load("podcast-feed-item-2.json")
    newer = copy.deepcopy(feed["entries"][0])
    newer.update(id="0a1b2c3d-newer-episode", title="A newer episode", playlist_index=1)
    feed["entries"] = [newer]
    ytdlp.result = feed
    assert cli.main(["import", str(old)]) == 1
    assert "1 imported" not in capsys.readouterr().err
    assert library.open_library().list() == []
    calls = []
    fake_whisper(monkeypatch, lambda path, **o: calls.append(path) or RESULT)
    pipeline.run(FEED, tmp_path / "out", model="turbo")
    assert calls != []


def test_an_old_feed_folder_is_stored_under_the_entry_that_matches_its_id(tmp_path, capsys, ytdlp):
    old = tmp_path / "old"
    old_ep2_folder(old)
    ytdlp.result, ep2 = feed_with("0a1b2c3d-newer-episode")
    assert cli.main(["import", str(old)]) == 0
    [stored] = library.open_library().list()
    assert stored.key == f"Generic:{ep2['id']}:2"


def test_an_old_folder_whose_id_matches_two_entries_fails(tmp_path, capsys, ytdlp):
    old = tmp_path / "old"
    old_ep2_folder(old)
    ytdlp.result, ep2 = feed_with("x-newer")
    twin = copy.deepcopy(ep2)
    twin["playlist_index"] = 3
    ytdlp.result["entries"].append(twin)
    assert cli.main(["import", str(old)]) == 1
    assert "more than one" in capsys.readouterr().err
    assert library.open_library().list() == []


def test_null_segment_times_fail_only_that_folder(tmp_path, capsys):
    old = tmp_path / "old"
    bad = {"start": None, "end": None, "text": "x"}
    old_folder(old, "a", {**slim_json("/gone/a.mp3"), "segments": [bad]})
    old_folder(old, "b", slim_json("/gone/b.mp3"))
    assert cli.main(["import", str(old)]) == 1
    err = capsys.readouterr().err
    assert "a: can't read transcript.json" in err
    assert "1 imported, 0 skipped, 1 failed" in err


@pytest.mark.parametrize(
    "segment",
    [
        {"start": True, "end": 1.0, "text": "x"},
        {"start": 0.0, "end": 1.0, "text": None},
        {"start": 0.0, "end": float("nan"), "text": "x"},
        "text",
    ],
)
def test_malformed_segments_fail_their_folder(segment, tmp_path, capsys):
    old = tmp_path / "old"
    old_folder(old, "a", {**slim_json("/gone/a.mp3"), "segments": [segment]})
    assert cli.main(["import", str(old)]) == 1
    assert "0 imported, 0 skipped, 1 failed" in capsys.readouterr().err


def test_a_relative_recorded_source_is_never_hashed(tmp_path, monkeypatch, capsys):
    here = tmp_path / "cwd"
    here.mkdir()
    (here / "call.mp3").write_bytes(b"x")
    monkeypatch.chdir(here)
    old = tmp_path / "old"
    old_folder(old, "call", slim_json("call.mp3"))
    assert cli.main(["import", str(old)]) == 0
    err = capsys.readouterr().err
    assert "relative" in err
    [stored] = library.open_library().list()
    assert stored.key == "path:call.mp3:1"


def test_cookies_reach_yt_dlp_only_with_the_browser_flag(tmp_path, capsys, ytdlp):
    ytdlp.result = load("youtube-video.json")
    old = tmp_path / "old"
    old_folder(old, "Is-salt-nBVuemyrMgE", slim_json(WATCH))
    cli.main(["import", str(old)])
    assert not any("cookiesfrombrowser" in o for o in ytdlp.built)
    ytdlp.built.clear()
    cli.main(["import", str(old), "--browser", "firefox"])
    assert ytdlp.built
    assert all(o.get("cookiesfrombrowser") == ("firefox",) for o in ytdlp.built)
