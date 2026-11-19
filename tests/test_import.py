import json
from pathlib import Path

from support import RESULT, fail_import, fake_whisper, load

from media_transcribe import cli, library, pipeline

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
    old_folder(old, "salt", old_whisper_json(WATCH, "Is salt", model="turbo"))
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
    old_folder(old, "gone", slim_json(WATCH))
    old_folder(old, "kept", slim_json("/gone/call.mp3"))
    assert cli.main(["import", str(old)]) == 1
    err = capsys.readouterr().err
    assert "gone: Video unavailable" in err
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


def test_the_librarys_own_media_folder_is_not_reported(tmp_path, capsys, library_db):
    old = library_db.parent
    (old / "library-media" / "some-video").mkdir(parents=True)
    old_folder(old, "call", slim_json("/gone/call.mp3"))
    assert cli.main(["import", str(old)]) == 0
    assert "1 imported, 0 skipped, 0 failed" in capsys.readouterr().err
