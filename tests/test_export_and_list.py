import copy
import hashlib
import time
from pathlib import Path

import pytest
from support import RESULT, fail_import, fake_whisper, load

from media_transcribe import cli, library, pipeline, sources

WATCH = "https://www.youtube.com/watch?v=nBVuemyrMgE"


def make_file(tmp_path, content=b"x"):
    audio = tmp_path / "in" / "call.mp3"
    audio.parent.mkdir(exist_ok=True)
    audio.write_bytes(content)
    return audio, "file:" + hashlib.sha256(content).hexdigest()


def seed(tmp_path, monkeypatch, audio, model="tiny"):
    """A real Run through the pipeline, so the Library holds a Transcript."""
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    return pipeline.run(str(audio), tmp_path / "seed", model=model)


def forbid_whisper(monkeypatch):
    return fail_import(monkeypatch, "Whisper must not be imported")


def test_export_with_a_source_key_needs_no_network_and_prints_the_export_path(
    has_ffmpeg, tmp_path, monkeypatch, capsys, ytdlp
):
    audio, key = make_file(tmp_path)
    seeded = seed(tmp_path, monkeypatch, audio)
    capsys.readouterr()
    asked = forbid_whisper(monkeypatch)
    code = cli.main(["export", key, "-o", str(tmp_path / "out")])
    assert code == 0
    printed = Path(capsys.readouterr().out.strip())
    assert printed == tmp_path / "out" / seeded.name
    assert printed.read_text(encoding="utf-8") == "[01:02:05] Привет.\n"
    assert ytdlp.extractions == []
    assert asked == []


def test_export_with_a_url_resolves_the_key_without_downloading(
    has_ffmpeg, tmp_path, monkeypatch, capsys, ytdlp
):
    ytdlp.result = load("youtube-video.json")
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    seeded = pipeline.run(WATCH, tmp_path / "seed", model="tiny")
    ytdlp.extractions.clear()
    ytdlp.processed.clear()
    capsys.readouterr()
    code = cli.main(["export", WATCH + "&t=30", "-o", str(tmp_path / "out"), "--json"])
    assert code == 0
    printed = Path(capsys.readouterr().out.strip())
    assert printed == tmp_path / "out" / seeded.name
    assert printed.with_suffix(".json").is_file()
    assert ytdlp.extractions == [False]
    assert ytdlp.processed == []


def test_export_without_json_removes_a_json_left_by_an_earlier_export(
    has_ffmpeg, tmp_path, monkeypatch, capsys
):
    audio, key = make_file(tmp_path)
    seed(tmp_path, monkeypatch, audio)
    out = str(tmp_path / "out")
    cli.main(["export", key, "-o", out, "--json"])
    path = Path(capsys.readouterr().out.strip())
    cli.main(["export", key, "-o", out])
    assert not path.with_suffix(".json").exists()


def test_export_of_an_unknown_source_key_suggests_running_the_source(capsys, tmp_path):
    code = cli.main(["export", "file:" + "0" * 64, "-o", str(tmp_path)])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert "media-transcribe <Source>" in captured.err


def test_export_takes_the_newest_model_unless_asked_for_one(
    has_ffmpeg, tmp_path, monkeypatch, capsys
):
    audio, key = make_file(tmp_path)
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    pipeline.run(str(audio), tmp_path / "seed", model="tiny")
    fake_whisper(
        monkeypatch,
        lambda path, **options: {
            "language": "ru",
            "segments": [{"start": 1.0, "end": 2.0, "text": "Другой"}],
        },
    )
    pipeline.run(str(audio), tmp_path / "seed", model="large-v3")
    capsys.readouterr()
    out = str(tmp_path / "out")
    cli.main(["export", key, "-o", out])
    newest = Path(capsys.readouterr().out.strip())
    assert newest.read_text(encoding="utf-8") == "[00:00:01] Другой\n"
    cli.main(["export", key, "-o", out, "-m", "tiny"])
    older = Path(capsys.readouterr().out.strip())
    assert older == newest
    assert older.read_text(encoding="utf-8") == "[01:02:05] Привет.\n"
    code = cli.main(["export", key, "-o", out, "-m", "turbo"])
    assert code == 1
    assert "turbo" in capsys.readouterr().err


def test_list_prints_one_line_per_transcript_newest_first_to_stdout(
    has_ffmpeg, tmp_path, monkeypatch, capsys
):
    first, first_key = make_file(tmp_path, b"one")
    second = tmp_path / "in" / "memo.mp3"
    second.write_bytes(b"two")
    seed(tmp_path, monkeypatch, first)
    seed(tmp_path, monkeypatch, second)
    capsys.readouterr()
    asked = forbid_whisper(monkeypatch)
    assert cli.main(["list"]) == 0
    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert len(lines) == 2
    assert "memo" in lines[0] and "call" in lines[1]
    key, title, date, duration, model = lines[1].split("\t")
    assert (key, title, duration, model) == (first_key, "call", "01:02:07", "tiny")
    assert date == library.open_library().list()[1].created_at[:10]
    assert captured.err == ""
    assert asked == []


def test_list_of_an_empty_library_prints_nothing(capsys):
    assert cli.main(["list"]) == 0
    assert capsys.readouterr().out == ""


def test_a_source_called_list_is_still_a_source_when_given_as_a_path(
    has_ffmpeg, tmp_path, monkeypatch, capsys
):
    audio = tmp_path / "list"
    audio.write_bytes(b"x")
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    assert cli.main([str(audio), "-o", str(tmp_path / "out")]) == 0
    assert Path(capsys.readouterr().out.strip()).suffix == ".txt"


@pytest.mark.parametrize("key", ["YoutubeWeb:ab:cd:2", "Generic:https://x.org/a.mp3:1"])
def test_export_tells_a_url_key_from_a_source(key, capsys, tmp_path):
    code = cli.main(["export", key, "-o", str(tmp_path)])
    assert code == 1
    assert "media-transcribe <Source>" in capsys.readouterr().err


def test_a_key_made_by_resolve_is_what_export_accepts(has_ffmpeg, tmp_path, monkeypatch, ytdlp):
    ytdlp.result = load("youtube-video.json")
    key = sources.resolve(WATCH).key
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    pipeline.run(WATCH, tmp_path / "seed", model="tiny")
    path = pipeline.export_stored(key, tmp_path / "out", with_json=False)
    assert path.name.endswith("-nBVuemyrMgE.txt")


def test_export_of_a_source_uses_todays_slug_so_one_source_keeps_one_export(
    has_ffmpeg, tmp_path, monkeypatch, capsys, ytdlp
):
    ytdlp.result = load("youtube-video.json")
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    pipeline.run(WATCH, tmp_path / "seed", model="tiny")
    renamed = copy.deepcopy(ytdlp.result)
    renamed["title"] = "A new title"
    ytdlp.result = renamed
    turbo = pipeline.run(WATCH, tmp_path / "out", model="turbo")
    capsys.readouterr()
    assert cli.main(["export", WATCH, "-m", "tiny", "-o", str(tmp_path / "out")]) == 0
    assert Path(capsys.readouterr().out.strip()) == turbo
    key = sources.resolve(WATCH).key
    assert cli.main(["export", key, "-m", "tiny", "-o", str(tmp_path / "out")]) == 0
    assert Path(capsys.readouterr().out.strip()) == turbo


def test_list_shows_the_local_date(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    try:
        lib = library.open_library()
        lib.store(
            "path:/a.mp3:1",
            source="/a.mp3",
            title="a",
            transcript=library.Transcript((), "en", "tiny"),
            created_at="2026-01-01T23:30:00+00:00",
        )
        lib.close()
        cli.main(["list"])
        assert capsys.readouterr().out.split("\t")[2] == "2026-01-02"
    finally:
        monkeypatch.undo()
        time.tzset()


def test_help_names_the_other_commands(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    out = capsys.readouterr().out
    for command in ("export", "list", "import"):
        assert command in out
