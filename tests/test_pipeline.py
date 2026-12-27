import json
import shutil
import sys

import pytest
from support import RESULT, fake_whisper, load

from media_transcribe import library, pipeline, sources, transcribe
from media_transcribe.errors import UserError

WATCH = "https://www.youtube.com/watch?v=nBVuemyrMgE"
SHORT = "https://youtu.be/nBVuemyrMgE"
WITH_TIME = "https://www.youtube.com/watch?v=nBVuemyrMgE&t=30"


def counting_whisper(monkeypatch):
    calls = []

    def whisper(path, **options):
        calls.append(options)
        return RESULT

    fake_whisper(monkeypatch, whisper)
    return calls


def local(tmp_path, name="call.mp3", content=b"x", folder="in"):
    path = tmp_path / folder / name
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(content)
    return path


def test_a_run_on_a_local_file_returns_a_flat_export_named_with_the_title_and_hash(
    has_ffmpeg, tmp_path, monkeypatch, capsys
):
    audio = local(tmp_path)
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    path = pipeline.run(str(audio), tmp_path / "out", model="tiny")
    assert path.parent == tmp_path / "out"
    assert path.name.startswith("call-") and path.suffix == ".txt"
    assert path.read_text(encoding="utf-8") == "[01:02:05] Привет.\n"
    assert "Transcribing with tiny: call.mp3" in capsys.readouterr().err
    assert audio.read_bytes() == b"x"


def test_the_json_is_written_only_on_request(has_ffmpeg, tmp_path, monkeypatch):
    audio = local(tmp_path)
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    path = pipeline.run(str(audio), tmp_path / "out", model="tiny")
    assert [p.suffix for p in path.parent.iterdir()] == [".txt"]
    path = pipeline.run(str(audio), tmp_path / "out", model="tiny", with_json=True)
    saved = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    assert (saved["source"], saved["title"], saved["model"], saved["language"]) == (
        str(audio),
        "call",
        "tiny",
        "ru",
    )
    assert saved["segments"] == RESULT["segments"]


@pytest.mark.parametrize(
    ("system", "said", "not_said"),
    [
        ("darwin", "brew install ffmpeg", "apt"),
        ("linux", "install the ffmpeg package", "brew"),
    ],
)
def test_run_without_ffmpeg_raises_before_fetching(tmp_path, monkeypatch, system, said, not_said):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(sys, "platform", system)

    def resolve(*args):
        raise AssertionError("resolve must not run")

    monkeypatch.setattr(sources, "resolve", resolve)
    with pytest.raises(UserError) as caught:
        pipeline.run("x.mp3", tmp_path)
    assert said in str(caught.value)
    assert not_said not in str(caught.value)


def test_pipeline_passes_every_option_through(has_ffmpeg, tmp_path, monkeypatch, ytdlp):
    ytdlp.result = load("youtube-video.json")
    seen = {}
    fake_whisper(monkeypatch, lambda path, **options: seen.update(options) or RESULT)
    path = pipeline.run(
        WATCH, tmp_path, model="large-v3", language="ru", browser="firefox", item=2, with_json=True
    )
    assert seen["path_or_hf_repo"] == transcribe.MODELS["large-v3"]
    assert seen["language"] == "ru"
    assert ytdlp.built[0]["cookiesfrombrowser"] == ("firefox",)
    assert ytdlp.built[0]["playlist_items"] == "2"
    saved = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    assert saved["title"] == ytdlp.result["title"]
    assert saved["model"] == "large-v3"
    assert (
        path.name
        == "Is-salt-the-most-important-ingredient-in-history-Carolyn-Beans-nBVuemyrMgE.txt"
    )


def test_a_second_run_reuses_the_transcript_without_whisper_or_a_download(
    has_ffmpeg, tmp_path, monkeypatch, ytdlp, capsys
):
    ytdlp.result = load("youtube-video.json")
    calls = counting_whisper(monkeypatch)
    first = pipeline.run(WATCH, tmp_path, model="tiny")
    capsys.readouterr()
    second = pipeline.run(WATCH, tmp_path, model="tiny")
    assert second == first
    assert len(calls) == 1
    assert len(ytdlp.processed) == 1
    err = capsys.readouterr().err
    assert "--force" in err
    assert "Transcribing" not in err


def test_a_reused_run_rewrites_a_deleted_export(has_ffmpeg, tmp_path, monkeypatch, ytdlp):
    ytdlp.result = load("youtube-video.json")
    counting_whisper(monkeypatch)
    first = pipeline.run(WATCH, tmp_path, model="tiny")
    first.unlink()
    assert pipeline.run(WATCH, tmp_path, model="tiny").exists()


@pytest.mark.parametrize("other", [SHORT, WITH_TIME])
def test_url_forms_of_one_video_share_a_transcript(has_ffmpeg, tmp_path, monkeypatch, ytdlp, other):
    ytdlp.result = load("youtube-video.json")
    calls = counting_whisper(monkeypatch)
    first = pipeline.run(WATCH, tmp_path, model="tiny")
    assert pipeline.run(other, tmp_path, model="tiny") == first
    assert len(calls) == 1


def test_a_different_model_runs_whisper(has_ffmpeg, tmp_path, monkeypatch, ytdlp):
    ytdlp.result = load("youtube-video.json")
    calls = counting_whisper(monkeypatch)
    pipeline.run(WATCH, tmp_path, model="tiny")
    pipeline.run(WATCH, tmp_path, model="turbo")
    assert len(calls) == 2


def test_a_different_explicit_language_runs_whisper_but_the_same_or_none_reuses(
    has_ffmpeg, tmp_path, monkeypatch, ytdlp
):
    ytdlp.result = load("youtube-video.json")
    calls = counting_whisper(monkeypatch)  # detects "ru"
    pipeline.run(WATCH, tmp_path, model="tiny")
    pipeline.run(WATCH, tmp_path, model="tiny", language="ru")
    pipeline.run(WATCH, tmp_path, model="tiny")
    assert len(calls) == 1
    pipeline.run(WATCH, tmp_path, model="tiny", language="en")
    assert len(calls) == 2


def test_force_runs_whisper_again_and_replaces_the_stored_transcript(
    has_ffmpeg, tmp_path, monkeypatch, ytdlp
):
    ytdlp.result = load("youtube-video.json")
    calls = counting_whisper(monkeypatch)
    pipeline.run(WATCH, tmp_path, model="tiny")
    better = {"language": "ru", "segments": [{"start": 0.0, "end": 1.0, "text": "Лучше"}]}
    fake_whisper(monkeypatch, lambda path, **options: calls.append(options) or better)
    path = pipeline.run(WATCH, tmp_path, model="tiny", force=True)
    assert len(calls) == 2
    assert path.read_text(encoding="utf-8") == "[00:00:00] Лучше\n"
    assert len(library.open_library().list()) == 1
    # And the replacement is what a later Run reuses.
    assert (
        pipeline.run(WATCH, tmp_path, model="tiny").read_text(encoding="utf-8").endswith("Лучше\n")
    )
    assert len(calls) == 2


def test_downloaded_media_is_deleted_after_success(
    has_ffmpeg, tmp_path, monkeypatch, ytdlp, library_db
):
    ytdlp.result = load("youtube-video.json")
    counting_whisper(monkeypatch)
    pipeline.run(WATCH, tmp_path / "out", model="tiny")
    assert [p for p in library_db.parent.rglob("source.*")] == []
    assert [p for p in tmp_path.rglob("source.*")] == []
    assert len(ytdlp.processed) == 1


def test_downloaded_media_is_kept_after_a_failed_run(
    has_ffmpeg, tmp_path, monkeypatch, ytdlp, library_db
):
    ytdlp.result = load("youtube-video.json")

    def broken(path, **options):
        raise RuntimeError("whisper died")

    fake_whisper(monkeypatch, broken)
    with pytest.raises(RuntimeError):
        pipeline.run(WATCH, tmp_path / "out", model="tiny")
    kept = [p for p in library_db.parent.rglob("source.m4a") if p.is_file()]
    assert len(kept) == 1
    assert library.open_library().list() == []


def test_a_local_file_is_never_deleted_even_after_a_failed_run(has_ffmpeg, tmp_path, monkeypatch):
    audio = local(tmp_path)

    def broken(path, **options):
        raise RuntimeError("whisper died")

    fake_whisper(monkeypatch, broken)
    with pytest.raises(RuntimeError):
        pipeline.run(str(audio), tmp_path / "out", model="tiny")
    assert audio.read_bytes() == b"x"


def test_two_local_files_with_one_name_get_two_transcripts_and_exports(
    has_ffmpeg, tmp_path, monkeypatch
):
    first = local(tmp_path, folder="a", content=b"one")
    second = local(tmp_path, folder="b", content=b"two")
    calls = counting_whisper(monkeypatch)
    one = pipeline.run(str(first), tmp_path / "out", model="tiny")
    two = pipeline.run(str(second), tmp_path / "out", model="tiny")
    assert one != two
    assert one.exists() and two.exists()
    assert len(calls) == 2
    assert len(library.open_library().list()) == 2


def test_a_renamed_local_file_reuses_its_transcript(has_ffmpeg, tmp_path, monkeypatch):
    audio = local(tmp_path)
    calls = counting_whisper(monkeypatch)
    pipeline.run(str(audio), tmp_path / "out", model="tiny")
    moved = audio.rename(tmp_path / "in" / "renamed.mp3")
    pipeline.run(str(moved), tmp_path / "out", model="tiny")
    assert len(calls) == 1


def test_a_run_without_a_library_fails_with_a_user_error(has_ffmpeg, tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIA_TRANSCRIBE_DB", str(tmp_path / "missing" / "lib.db"))
    audio = local(tmp_path)
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    with pytest.raises(UserError, match="MEDIA_TRANSCRIBE_DB"):
        pipeline.run(str(audio), tmp_path / "out", model="tiny")


def test_a_forced_run_does_not_leave_a_stale_json(has_ffmpeg, tmp_path, monkeypatch, ytdlp):
    ytdlp.result = load("youtube-video.json")
    fake_whisper(monkeypatch, lambda p, **o: RESULT)
    path = pipeline.run(WATCH, tmp_path, model="tiny", with_json=True)
    new = {"language": "ru", "segments": [{"start": 0.0, "end": 1.0, "text": "Новое"}]}
    fake_whisper(monkeypatch, lambda p, **o: new)
    pipeline.run(WATCH, tmp_path, model="tiny", force=True)
    assert not path.with_suffix(".json").exists()


def test_the_language_is_lowercased(has_ffmpeg, tmp_path, monkeypatch, ytdlp):
    ytdlp.result = load("youtube-video.json")
    calls = counting_whisper(monkeypatch)
    pipeline.run(WATCH, tmp_path, model="tiny")
    pipeline.run(WATCH, tmp_path, model="tiny", language="RU")
    assert len(calls) == 1
    pipeline.run(WATCH, tmp_path, model="tiny", language="EN")
    assert calls[1]["language"] == "en"


def test_media_is_kept_when_storing_fails(has_ffmpeg, tmp_path, monkeypatch, ytdlp, library_db):
    ytdlp.result = load("youtube-video.json")
    counting_whisper(monkeypatch)

    def broken(self, *args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(library.Library, "store", broken)
    with pytest.raises(RuntimeError):
        pipeline.run(WATCH, tmp_path / "out", model="tiny")
    assert len(list(library_db.parent.rglob("source.m4a"))) == 1


def test_media_goes_to_a_folder_named_for_the_library_not_a_shared_media_folder(
    has_ffmpeg, tmp_path, monkeypatch, ytdlp, library_db
):
    ytdlp.result = load("youtube-video.json")
    fake_whisper(monkeypatch, lambda p, **o: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(RuntimeError):
        pipeline.run(WATCH, tmp_path / "out", model="tiny")
    kept = next(library_db.parent.rglob("source.m4a"))
    assert kept.relative_to(library_db.parent).parts[0] == "library-media"


def held_lock():
    return library.open_library().run_lock(lambda: None)


def run_in_thread(*args, **kwargs):
    import threading

    box = {}

    def target():
        try:
            box["path"] = pipeline.run(*args, **kwargs)
        except BaseException as error:  # noqa: BLE001 - handed back to the test thread
            box["error"] = error

    thread = threading.Thread(target=target)
    thread.start()
    return thread, box


def wait_for(capsys, text, seen=""):
    import time

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        seen += capsys.readouterr().err
        if text in seen:
            return seen
        time.sleep(0.02)
    raise AssertionError(f"never saw {text!r} in {seen!r}")


def test_a_stored_transcript_is_reused_without_taking_the_lock(
    has_ffmpeg, tmp_path, monkeypatch, capsys
):
    audio = local(tmp_path)
    counting = counting_whisper(monkeypatch)
    pipeline.run(str(audio), tmp_path / "out", model="tiny")
    with held_lock():  # another Run is busy; a reuse must not wait for it
        pipeline.run(str(audio), tmp_path / "out", model="tiny")
    assert len(counting) == 1
    assert "waiting for another Run" not in capsys.readouterr().err


def test_a_waiting_run_says_so_then_returns_what_the_other_run_stored(
    has_ffmpeg, tmp_path, monkeypatch, capsys
):
    audio = local(tmp_path)
    counting = counting_whisper(monkeypatch)
    with held_lock():
        thread, box = run_in_thread(str(audio), tmp_path / "out", model="tiny")
        seen = wait_for(capsys, "waiting for another Run")
        lib = library.open_library()
        key = sources.resolve(str(audio)).key
        lib.store(
            key,
            source=str(audio),
            title="call",
            transcript=transcribe.Transcript(
                (transcribe.Segment(0.0, 1.0, "Готово"),), "ru", "tiny"
            ),
        )
    thread.join(10)
    assert "error" not in box, box
    assert counting == []
    assert box["path"].read_text(encoding="utf-8") == "[00:00:00] Готово\n"
    assert "Using the stored Transcript" in seen + capsys.readouterr().err


def test_a_long_wait_resolves_the_source_again_and_says_when_its_key_changed(
    has_ffmpeg, tmp_path, monkeypatch, capsys, ytdlp
):
    monkeypatch.setattr(pipeline, "RERESOLVE_AFTER_SECONDS", 0)
    ytdlp.result = load("youtube-video.json")
    counting_whisper(monkeypatch)
    with held_lock():
        thread, box = run_in_thread(WATCH, tmp_path / "out", model="tiny")
        seen = wait_for(capsys, "waiting for another Run")
        ytdlp.result = {**ytdlp.result, "id": "newIdAfterWait"}
    thread.join(10)
    assert "error" not in box, box
    seen += capsys.readouterr().err
    assert "changed while waiting" in seen
    assert ytdlp.processed[-1]["id"] == "newIdAfterWait"
    assert library.open_library().find("Youtube:newIdAfterWait:1", model="tiny", language=None)


def test_a_short_wait_keeps_the_first_resolution(has_ffmpeg, tmp_path, monkeypatch, capsys, ytdlp):
    ytdlp.result = load("youtube-video.json")
    counting_whisper(monkeypatch)
    with held_lock():
        thread, box = run_in_thread(WATCH, tmp_path / "out", model="tiny")
        wait_for(capsys, "waiting for another Run")
        extractions = len(ytdlp.extractions)
    thread.join(10)
    assert "error" not in box, box
    assert len(ytdlp.extractions) == extractions


def test_after_a_re_resolve_the_lookup_uses_the_new_key(
    has_ffmpeg, tmp_path, monkeypatch, capsys, ytdlp
):
    monkeypatch.setattr(pipeline, "RERESOLVE_AFTER_SECONDS", 0)
    ytdlp.result = load("youtube-video.json")
    counting = counting_whisper(monkeypatch)
    library.open_library().store(
        "Youtube:newIdAfterWait:1",
        source=WATCH,
        title="Stored",
        transcript=transcribe.Transcript((transcribe.Segment(0.0, 1.0, "Готово"),), "ru", "tiny"),
    )
    with held_lock():
        thread, box = run_in_thread(WATCH, tmp_path / "out", model="tiny")
        wait_for(capsys, "waiting for another Run")
        ytdlp.result = {**ytdlp.result, "id": "newIdAfterWait"}
    thread.join(10)
    assert "error" not in box, box
    assert counting == []
    assert box["path"].read_text(encoding="utf-8") == "[00:00:00] Готово\n"


def test_progress_callback_gets_download_fractions_then_one_transcribe_stage(
    has_ffmpeg, tmp_path, monkeypatch, ytdlp
):
    ytdlp.result = load("youtube-video.json")
    ytdlp.progress = [
        {"status": "downloading", "downloaded_bytes": 50, "total_bytes": 200},
        {"status": "downloading", "downloaded_bytes": 100, "total_bytes_estimate": 200.0},
        {"status": "downloading", "downloaded_bytes": 100},
        {"status": "finished", "downloaded_bytes": 200, "total_bytes": 200},
    ]
    import types

    import tqdm as real_tqdm

    def whisper(path, **options):
        with module.tqdm.tqdm(total=200, unit="frames", disable=False) as pbar:
            pbar.update(50)
            pbar.update(150)
        return RESULT

    module = types.SimpleNamespace(tqdm=real_tqdm)
    monkeypatch.setitem(sys.modules, "mlx_whisper.transcribe", module)
    fake_whisper(monkeypatch, whisper)
    events = []
    pipeline.run(WATCH, tmp_path, progress=lambda stage, fraction: events.append((stage, fraction)))
    assert events == [
        ("download", None),
        ("download", 0.25),
        ("download", 0.5),
        ("download", None),
        ("download", 1.0),
        ("transcribe", None),
        ("transcribe", 0.25),
        ("transcribe", 1.0),
    ]


def test_progress_callback_skips_download_for_a_local_file_and_everything_when_reused(
    has_ffmpeg, tmp_path, monkeypatch
):
    counting_whisper(monkeypatch)
    audio = local(tmp_path)
    events = []
    pipeline.run(str(audio), tmp_path, progress=lambda *event: events.append(event))
    assert events == [("transcribe", None), ("transcribe", 1.0)]
    events.clear()
    pipeline.run(str(audio), tmp_path, progress=lambda *event: events.append(event))
    assert events == []


@pytest.mark.parametrize("model", ["turbo", "large-v3", "tiny"])
def test_a_local_model_off_apple_silicon_fails_before_the_download(
    has_ffmpeg, tmp_path, monkeypatch, ytdlp, model
):
    monkeypatch.setattr(transcribe, "on_apple_silicon", lambda: False)
    ytdlp.result = load("youtube-video.json")
    counting = counting_whisper(monkeypatch)
    with pytest.raises(UserError, match="-m openrouter"):
        pipeline.run(WATCH, tmp_path, model=model)
    assert ytdlp.processed == []  # nothing was downloaded
    assert counting == []


def test_a_stored_local_transcript_is_returned_off_apple_silicon(has_ffmpeg, tmp_path, monkeypatch):
    audio = local(tmp_path)
    counting_whisper(monkeypatch)
    first = pipeline.run(str(audio), tmp_path / "out", model="tiny")
    monkeypatch.setattr(transcribe, "on_apple_silicon", lambda: False)
    first.unlink()
    assert pipeline.run(str(audio), tmp_path / "out", model="tiny") == first
    assert first.read_text(encoding="utf-8") == "[01:02:05] Привет.\n"


def test_force_off_apple_silicon_fails_and_keeps_the_stored_transcript(
    has_ffmpeg, tmp_path, monkeypatch
):
    audio = local(tmp_path)
    counting_whisper(monkeypatch)
    pipeline.run(str(audio), tmp_path / "out", model="tiny")
    monkeypatch.setattr(transcribe, "on_apple_silicon", lambda: False)
    with pytest.raises(UserError, match="-m openrouter"):
        pipeline.run(str(audio), tmp_path / "out", model="tiny", force=True)
    assert len(library.open_library().list()) == 1
