import sqlite3

import pytest

from media_transcribe import library
from media_transcribe.errors import UserError
from media_transcribe.transcript import Segment, Transcript


def transcript(model="tiny", language="ru", text="Привет"):
    return Transcript((Segment(0.0, 2.5, text), Segment(2.5, 9.0, "Пока")), language, model)


def store(lib, key="YouTube:abc:1", **overrides):
    values = {"source": "https://youtu.be/abc", "title": "Title", "transcript": transcript()}
    lib.store(key, **{**values, **overrides})


def test_a_stored_transcript_is_found_with_its_metadata_and_segments(library_db):
    lib = library.open_library()
    store(lib)
    found = lib.find("YouTube:abc:1", model="tiny", language=None)
    assert found.key == "YouTube:abc:1"
    assert (found.source, found.title) == ("https://youtu.be/abc", "Title")
    assert found.duration == 9.0
    assert found.created_at
    assert found.transcript == transcript()


def test_the_library_survives_being_reopened(library_db):
    store(library.open_library())
    assert library.open_library().find("YouTube:abc:1", model="tiny", language=None)


def test_an_unknown_key_or_a_different_model_is_not_found(library_db):
    lib = library.open_library()
    store(lib)
    assert lib.find("YouTube:zzz:1", model="tiny", language=None) is None
    assert lib.find("YouTube:abc:1", model="turbo", language=None) is None


def test_a_language_is_reused_only_when_none_was_asked_for_or_it_matches(library_db):
    lib = library.open_library()
    store(lib)
    assert lib.find("YouTube:abc:1", model="tiny", language="ru")
    assert lib.find("YouTube:abc:1", model="tiny", language="en") is None


def test_storing_the_same_key_and_model_replaces_and_other_models_stay(library_db):
    lib = library.open_library()
    store(lib)
    store(lib, transcript=transcript(model="turbo"))
    store(lib, transcript=transcript(text="Новый"), title="Newer")
    found = lib.find("YouTube:abc:1", model="tiny", language=None)
    assert found.title == "Newer"
    assert found.transcript.segments[0].text == "Новый"
    assert len(found.transcript.segments) == 2
    assert sorted(item.transcript.model for item in lib.list()) == ["tiny", "turbo"]


def test_list_returns_every_transcript(library_db):
    lib = library.open_library()
    store(lib, key="a:1:1")
    store(lib, key="b:2:1")
    assert sorted(item.key for item in lib.list()) == ["a:1:1", "b:2:1"]


def test_segments_are_rows_with_their_index_and_times(library_db):
    store(library.open_library())
    with sqlite3.connect(library_db) as raw:
        rows = raw.execute("select idx, start, end, text from segments order by idx").fetchall()
        mode = raw.execute("pragma journal_mode").fetchone()[0]
    assert rows == [(0, 0.0, 2.5, "Привет"), (1, 2.5, 9.0, "Пока")]
    assert mode == "wal"


def test_the_environment_variable_names_the_library(tmp_path, monkeypatch):
    path = tmp_path / "server" / "lib.db"
    path.parent.mkdir()
    monkeypatch.setenv("MEDIA_TRANSCRIBE_DB", str(path))
    store(library.open_library())
    assert path.exists()


def test_without_the_variable_the_library_is_in_the_project_checkout(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text("")
    monkeypatch.delenv("MEDIA_TRANSCRIBE_DB")
    store(library.open_library(checkout=tmp_path))
    assert (tmp_path / "transcripts" / "library.db").exists()


def test_the_default_checkout_is_the_repository_root():
    root = library.DEFAULT_CHECKOUT
    assert (root / "pyproject.toml").is_file()
    assert (root / "src" / "media_transcribe" / "library.py").is_file()


def test_with_neither_the_error_names_the_variable(tmp_path, monkeypatch):
    monkeypatch.delenv("MEDIA_TRANSCRIBE_DB")
    with pytest.raises(UserError, match="MEDIA_TRANSCRIBE_DB"):
        library.open_library(checkout=tmp_path)  # no pyproject.toml: not a checkout


def test_a_variable_pointing_into_a_missing_folder_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIA_TRANSCRIBE_DB", str(tmp_path / "nope" / "lib.db"))
    with pytest.raises(UserError, match="MEDIA_TRANSCRIBE_DB"):
        library.open_library()


def test_a_variable_naming_a_folder_is_a_user_error(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIA_TRANSCRIBE_DB", str(tmp_path))
    with pytest.raises(UserError, match="MEDIA_TRANSCRIBE_DB"):
        library.open_library()


def test_a_second_connection_waits_for_a_write_instead_of_failing(library_db):
    first = library.open_library()
    second = library.open_library()
    store(first, key="a:1:1")
    store(second, key="b:2:1")
    assert len(first.list()) == 2


HOLDER = (
    "import time; from media_transcribe import library\n"
    "import sys\n"
    "with library.open_library().run_lock(lambda: None, cloud=sys.argv[1] == 'cloud'):\n"
    "    print('held', flush=True); time.sleep(60)\n"
)


def start_holder(cloud=False):
    import subprocess
    import sys

    holder = subprocess.Popen(
        [sys.executable, "-c", HOLDER, "cloud" if cloud else "local"],
        stdout=subprocess.PIPE,
        text=True,
    )
    assert holder.stdout.readline().strip() == "held"
    return holder


def stop(holder):
    holder.kill()
    holder.wait()
    holder.stdout.close()


@pytest.mark.parametrize("cloud", [False, True])
def test_the_run_lock_is_free_after_its_holder_is_killed(library_db, cloud):
    holder = start_holder(cloud)
    stop(holder)
    waits = []
    with library.open_library().run_lock(lambda: waits.append(1), cloud=cloud):
        pass
    assert waits == []  # the dead holder's lock was free, so nothing was waited for


def test_a_live_holder_blocks_another_process(library_db):
    import fcntl

    holder = start_holder()
    try:
        with (
            library_db.with_name(library_db.name + ".lock").open("a") as f,
            pytest.raises(BlockingIOError),
        ):
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally:
        stop(holder)


def test_a_filesystem_without_flock_is_a_user_error(library_db, monkeypatch):
    import errno
    import fcntl

    def nolock(fd, op):
        raise OSError(errno.ENOTSUP, "Operation not supported")

    monkeypatch.setattr(fcntl, "flock", nolock)
    with (
        pytest.raises(UserError, match="MEDIA_TRANSCRIBE_DB"),
        library.open_library().run_lock(lambda: None),
    ):
        pass


def test_the_run_lock_file_sits_next_to_the_database_and_stays(library_db):
    lib = library.open_library()
    with lib.run_lock(lambda: None):
        pass
    assert [p.name for p in library_db.parent.iterdir() if "lock" in p.name] == [
        f"{library_db.name}.lock"
    ]


def test_the_cloud_lock_is_a_second_file_next_to_the_database_and_stays(library_db):
    lib = library.open_library()
    with lib.run_lock(lambda: None), lib.run_lock(lambda: None, cloud=True):
        pass
    assert sorted(p.name for p in library_db.parent.iterdir() if "lock" in p.name) == [
        f"{library_db.name}.lock",
        f"{library_db.name}.lock.cloud",
    ]


def test_the_cloud_lock_is_no_other_librarys_whisper_lock(library_db, monkeypatch):
    lib = library.open_library()
    monkeypatch.setenv("MEDIA_TRANSCRIBE_DB", str(library_db.with_name("library.db.cloud")))
    other = library.open_library()
    waits = []

    def waited():
        waits.append(1)
        pytest.fail("waited for another Library's lock")

    with lib.run_lock(lambda: None, cloud=True), other.run_lock(waited):
        pass
    assert waits == []
