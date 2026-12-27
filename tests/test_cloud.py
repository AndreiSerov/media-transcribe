"""A Run through a Cloud model, seen through the Pipeline and the CLI."""

import base64
from http.client import BadStatusLine, RemoteDisconnected
from pathlib import Path
from urllib.error import URLError

import pytest
from conftest import KEY, MP3
from support import RESULT, fake_whisper, load

from media_transcribe import cli, cloud, pipeline, transcribe

MAI = "openrouter/microsoft/mai-transcribe-2.5"


def local(tmp_path, name="call.mp3"):
    path = tmp_path / name
    path.write_bytes(b"x")
    return path


def test_a_cloud_run_prints_the_export_path_on_stdout_and_the_cost_on_stderr(
    openrouter, ffmpeg, tmp_path, capsys
):
    audio = local(tmp_path)
    assert cli.main([str(audio), "-o", str(tmp_path / "out"), "-m", MAI]) == 0
    captured = capsys.readouterr()
    path = Path(captured.out.strip())
    assert captured.out == f"{path}\n"
    assert path.read_text(encoding="utf-8").startswith(
        "[00:00:01] All right, so here we are in front of the elephants.\n"
    )
    assert "Cost: $0.0006" in captured.err
    (stored,) = pipeline.list_transcripts()
    assert (stored.transcript.model, stored.transcript.language) == (MAI, "en")


def test_the_request_holds_the_audio_as_mono_mp3_and_asks_for_word_times(
    openrouter, ffmpeg, tmp_path
):
    pipeline.run(str(local(tmp_path)), tmp_path / "out", model=MAI)
    (request,) = openrouter.requests
    assert request.full_url == "https://openrouter.ai/api/v1/audio/transcriptions"
    assert request.get_method() == "POST"
    assert request.get_header("Authorization") == f"Bearer {KEY}"
    assert request.get_header("Content-type") == "application/json"
    assert openrouter.sent() == [
        {
            "model": "microsoft/mai-transcribe-2.5",
            "input_audio": {"data": base64.b64encode(MP3).decode(), "format": "mp3"},
            "response_format": "verbose_json",
            "timestamp_granularities": ["word", "segment"],
        }
    ]
    assert openrouter.timeouts[0] > 60
    (command,) = ffmpeg.commands
    assert command[0] == "ffmpeg"
    assert str(local(tmp_path)) in command
    for option, value in (("-ac", "1"), ("-ar", "16000"), ("-b:a", "64k")):
        assert command[command.index(option) + 1] == value
    assert command[-1].endswith(".mp3")
    assert not Path(command[-1]).exists()


def test_the_language_is_sent_and_stored_when_given(openrouter, ffmpeg, tmp_path):
    pipeline.run(str(local(tmp_path)), tmp_path / "out", model=MAI, language="RU")
    assert openrouter.sent()[0]["language"] == "ru"
    assert pipeline.list_transcripts()[0].transcript.language == "ru"


@pytest.mark.parametrize(
    ("name", "sent"),
    [
        ("openrouter", "moondream/parakeet-ultra"),
        ("openrouter/x-ai/grok-stt-2.0", "x-ai/grok-stt-2.0"),
        ("openrouter/fish-audio/transcribe-2-pro:free", "fish-audio/transcribe-2-pro:free"),
    ],
)
def test_the_model_is_sent_without_the_prefix_and_stored_with_it(
    openrouter, ffmpeg, tmp_path, name, sent
):
    assert cli.main([str(local(tmp_path)), "-o", str(tmp_path / "out"), "-m", name]) == 0
    assert openrouter.sent()[0]["model"] == sent
    assert "provider" not in openrouter.sent()[0]
    assert pipeline.list_transcripts()[0].transcript.model == f"openrouter/{sent}"


@pytest.mark.parametrize(
    "name",
    ["huge", "openrouter/", "openrouter/x-ai", "openrouter/a/b/c", "openrouter/a/b:", "x-ai/grok"],
)
@pytest.mark.parametrize("command", [[], ["export"]])
def test_another_name_is_an_error_listing_the_accepted_forms(tmp_path, capsys, command, name):
    with pytest.raises(SystemExit) as caught:
        cli.main([*command, str(local(tmp_path)), "-m", name])
    assert caught.value.code == 2
    err = capsys.readouterr().err
    for form in ("tiny", "turbo", "large-v3", "openrouter/<author>/<model>", ":free"):
        assert form in err


def test_a_stored_cloud_transcript_is_returned_without_a_key_or_a_request(
    openrouter, ffmpeg, tmp_path, monkeypatch, capsys
):
    audio = local(tmp_path)
    first = pipeline.run(str(audio), tmp_path / "out", model=MAI)
    monkeypatch.delenv("OPENROUTER_API_KEY")
    capsys.readouterr()
    assert pipeline.run(str(audio), tmp_path / "out", model=MAI) == first
    assert len(openrouter.requests) == 1
    err = capsys.readouterr().err
    assert MAI in err
    assert "Cost" not in err


def test_bare_openrouter_reuses_and_exports_the_default_models_transcript(
    openrouter, ffmpeg, tmp_path, capsys
):
    audio = local(tmp_path)
    first = pipeline.run(str(audio), tmp_path / "out", model=MAI)
    assert pipeline.run(str(audio), tmp_path / "out", model="openrouter") == first
    assert len(openrouter.requests) == 1
    for name in ("openrouter", MAI):
        capsys.readouterr()
        assert cli.main(["export", str(audio), "-o", str(tmp_path / "out"), "-m", name]) == 0
        assert capsys.readouterr().out == f"{first}\n"


def test_force_sends_the_audio_again(openrouter, ffmpeg, tmp_path):
    audio = local(tmp_path)
    pipeline.run(str(audio), tmp_path / "out", model=MAI)
    pipeline.run(str(audio), tmp_path / "out", model=MAI, force=True)
    assert len(openrouter.requests) == 2


def test_a_local_transcript_is_not_returned_for_a_cloud_model(
    openrouter, ffmpeg, tmp_path, monkeypatch
):
    fake_whisper(monkeypatch, lambda path, **options: RESULT)
    audio = local(tmp_path)
    pipeline.run(str(audio), tmp_path / "out", model="tiny")
    pipeline.run(str(audio), tmp_path / "out", model=MAI)
    assert len(openrouter.requests) == 1


def test_a_cloud_run_needs_no_apple_silicon(openrouter, ffmpeg, tmp_path, monkeypatch):
    monkeypatch.setattr(transcribe, "on_apple_silicon", lambda: False)
    assert pipeline.run(str(local(tmp_path)), tmp_path / "out", model=MAI).exists()


def test_a_url_is_downloaded_and_the_media_deleted_after_the_run(
    openrouter, ffmpeg, ytdlp, library_db, tmp_path
):
    ytdlp.result = load("youtube-video.json")
    url = "https://youtu.be/nBVuemyrMgE"
    stages = []
    pipeline.run(url, tmp_path, model=MAI, progress=lambda *event: stages.append(event))
    assert stages[-2:] == [("transcribe", None), ("transcribe", 1.0)]
    assert not list((library_db.with_name("library-media") / "cloud").iterdir())


@pytest.mark.parametrize("first", ["tiny", MAI])
def test_a_local_and_a_cloud_run_of_one_url_keep_their_own_media(
    openrouter, ffmpeg, ytdlp, monkeypatch, library_db, tmp_path, first
):
    """One Run is made while the other is inside its model, holding its downloaded Media."""
    ytdlp.result = load("youtube-video.json")
    url = "https://youtu.be/nBVuemyrMgE"
    second = MAI if first == "tiny" else "tiny"
    kept = []

    def run_the_other():
        (media,) = library_db.parent.rglob("source.m4a")
        pipeline.run(url, tmp_path / "other", model=second)
        kept.append(media.exists())

    def whisper(path, **options):
        if first == "tiny":
            run_the_other()
        return RESULT

    def answer(request, timeout=None):
        if first == MAI:
            run_the_other()
        return openrouter.open(request, timeout)

    fake_whisper(monkeypatch, whisper)
    monkeypatch.setattr(cloud, "urlopen", answer)
    pipeline.run(url, tmp_path / "out", model=first)
    assert kept == [True]
    assert not list(library_db.parent.rglob("source.m4a"))


def test_a_failed_cloud_run_keeps_its_media_for_the_rerun(
    openrouter, ffmpeg, ytdlp, library_db, tmp_path
):
    ytdlp.result = load("youtube-video.json")
    url = "https://youtu.be/nBVuemyrMgE"
    openrouter.status = 402
    assert cli.main([url, "-o", str(tmp_path), "-m", MAI]) == 1
    (kept,) = library_db.parent.rglob("source.m4a")
    assert kept.relative_to(library_db.parent).parts[:2] == ("library-media", "cloud")
    openrouter.status = 200
    assert cli.main([url, "-o", str(tmp_path), "-m", MAI]) == 0
    assert not kept.exists()


def test_a_cloud_run_leaves_another_librarys_local_media_alone(
    openrouter, ffmpeg, ytdlp, monkeypatch, library_db, tmp_path
):
    """A Library may be named like another one plus `-cloud`."""
    ytdlp.result = load("youtube-video.json")
    url = "https://youtu.be/nBVuemyrMgE"
    kept = []

    def whisper(path, **options):
        monkeypatch.setenv("MEDIA_TRANSCRIBE_DB", str(library_db))
        pipeline.run(url, tmp_path / "other", model=MAI)
        kept.append(Path(path).exists())
        return RESULT

    fake_whisper(monkeypatch, whisper)
    monkeypatch.setenv("MEDIA_TRANSCRIBE_DB", str(library_db.with_name("library-cloud.db")))
    pipeline.run(url, tmp_path / "out", model="tiny")
    assert kept == [True]


@pytest.mark.parametrize("title", ["cloud", "Cloud"])
def test_a_local_runs_media_folder_is_never_the_cloud_folder(
    openrouter, ffmpeg, ytdlp, monkeypatch, library_db, tmp_path, title
):
    """A Source can be named `cloud`; macOS folds the case of folder names."""
    ytdlp.result = load("youtube-video.json")
    openrouter.status = 402
    assert cli.main(["https://youtu.be/nBVuemyrMgE", "-o", str(tmp_path), "-m", MAI]) == 1
    (cloud_media,) = library_db.parent.rglob("source.m4a")
    # An id with nothing fit for a file name leaves the title as the whole folder name.
    ytdlp.result = {**ytdlp.result, "title": title, "id": "..."}
    folders = []

    def whisper(path, **options):
        folders.append(Path(path).parent)
        return RESULT

    fake_whisper(monkeypatch, whisper)
    pipeline.run("https://youtu.be/other", tmp_path / "out", model="tiny")
    assert folders[0].name.casefold() != "cloud"
    assert cloud_media.exists()


def test_a_missing_key_fails_before_the_download(ffmpeg, ytdlp, tmp_path, capsys):
    ytdlp.result = load("youtube-video.json")
    url = "https://youtu.be/nBVuemyrMgE"
    assert cli.main([url, "-o", str(tmp_path), "-m", MAI]) == 1
    captured = capsys.readouterr()
    assert "OPENROUTER_API_KEY" in captured.err
    assert captured.out == ""
    assert ytdlp.processed == []


@pytest.mark.parametrize("key", [f"{KEY}\nx", f"{KEY}\u00e9"])
def test_a_key_that_cannot_be_sent_is_not_shown(
    openrouter, ffmpeg, tmp_path, monkeypatch, capsys, key
):
    monkeypatch.setenv("OPENROUTER_API_KEY", key)
    assert cli.main([str(local(tmp_path)), "-o", str(tmp_path / "out"), "-m", MAI]) == 1
    captured = capsys.readouterr()
    assert KEY not in captured.out + captured.err
    assert openrouter.requests == []


def assert_fails(tmp_path, capsys, model=MAI):
    """Run the CLI, expect a failure that leaks nothing, and return what it said."""
    assert cli.main([str(local(tmp_path)), "-o", str(tmp_path / "out"), "-m", model]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    for secret in (KEY, "user_2", "input_audio", base64.b64encode(MP3).decode()):
        assert secret not in captured.err
    assert pipeline.list_transcripts() == []
    return captured.err


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (402, "This request would exceed your available credits"),
        (400, "The selected model does not support word-level timestamps."),
        (500, f"Upstream rejected the key {KEY}"),
    ],
)
def test_an_http_error_shows_the_status_and_openrouters_message_only(
    openrouter, ffmpeg, tmp_path, capsys, status, message
):
    openrouter.status = status
    error = {"message": message, "code": status, "metadata": {"raw": "input_audio"}}
    openrouter.answer = {"error": error, "user_id": "user_2abc"}
    err = assert_fails(tmp_path, capsys)
    assert str(status) in err
    assert message.replace(KEY, "***") in err


@pytest.mark.parametrize(
    "failure", [TimeoutError("timed out"), URLError("no route"), RemoteDisconnected("closed")]
)
def test_a_failed_connection_is_an_error_without_a_traceback(
    openrouter, ffmpeg, tmp_path, capsys, failure
):
    openrouter.error = failure
    assert "Can't reach OpenRouter" in assert_fails(tmp_path, capsys)


def test_an_error_sent_with_status_200_fails_the_run(openrouter, ffmpeg, tmp_path, capsys):
    openrouter.answer = {"error": {"message": "provider gave up"}, "user_id": "user_2abc"}
    assert "provider gave up" in assert_fails(tmp_path, capsys)


@pytest.mark.parametrize(
    "words", [None, [], [{"word": "Hello"}], [{"word": "Hello", "start": None, "end": None}]]
)
def test_text_without_word_times_is_an_error_naming_the_model_after_the_cost(
    openrouter, ffmpeg, tmp_path, capsys, words
):
    openrouter.answer = {"text": "Hello.", "words": words, "usage": {"cost": 0.25}}
    err = assert_fails(tmp_path, capsys)
    assert MAI in err
    assert "word times" in err
    assert "Cost: $0.2500" in err


def test_silence_gives_an_empty_transcript(openrouter, ffmpeg, tmp_path, capsys):
    openrouter.answer = {"text": "", "words": [], "segments": [], "usage": {"cost": 0.001}}
    path = pipeline.run(str(local(tmp_path)), tmp_path / "out", model=MAI)
    assert path.read_text(encoding="utf-8") == ""
    assert "Cost: $0.0010" in capsys.readouterr().err


def test_words_with_a_leading_space_read_like_any_other(openrouter, ffmpeg, tmp_path):
    openrouter.answer = {
        "language": "en",
        "text": " Hello there.",
        "words": [
            {"word": " Hello", "start": 0.0, "end": 0.4},
            {"word": " there.", "start": 0.5, "end": 0.9},
        ],
    }
    path = pipeline.run(str(local(tmp_path)), tmp_path / "out", model=MAI)
    assert path.read_text(encoding="utf-8") == "[00:00:00] Hello there.\n"


def test_audio_that_ffmpeg_cannot_read_fails_without_a_request(
    openrouter, ffmpeg, tmp_path, capsys
):
    ffmpeg.returncode = 1
    err = assert_fails(tmp_path, capsys)
    assert "call.mp3" in err
    assert "Invalid data found" in err
    assert openrouter.requests == []
    assert (tmp_path / "call.mp3").read_bytes() == b"x"


def exported(openrouter, tmp_path, *words, said=None):
    """The Export of an answer made of `(word, start, end)`, with `said` as its text."""
    openrouter.answer = {
        "text": "".join(word for word, _, _ in words) if said is None else said,
        "words": [{"word": word, "start": start, "end": end} for word, start, end in words],
    }
    path = pipeline.run(str(local(tmp_path)), tmp_path / "out", model=MAI)
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("said", "words", "text"),
    [
        ("Ну, да. «Кто-то» ушёл…", "Ну да Кто то ушёл", "Ну, да.|«Кто-то» ушёл…"),
        ("Он — врач (новый).", "Он — врач новый .", "Он — врач (новый)."),
        ("<|speaker:0|> Hi.\nBye!", "Hi Bye", "Hi.|Bye!"),
        ("<|speaker:0|> Hi.", "<|speaker:0|> Hi", "Hi."),
        ("Oui ! » Il part.", "Oui Il part", "Oui ! »|Il part."),
        ("Нет, 3.5 %. Да", "Нет 3 5 Да", "Нет, 3.5 %.|Да"),
        ("在2024年，好。", "在 20 24 年 好", "在2024年，好。"),
        ("「好」！我是", "「 好 」 ！ 我 是", "「好」！|我是"),
        ("हिन्दी में।", "हिन्दी में", "हिन्दी में।"),
        # Letters that differ: the words stay as they are.
        ("Something else.", "Ну да", "Ну да"),
    ],
)
def test_words_are_written_as_in_the_text(openrouter, ffmpeg, tmp_path, said, words, text):
    timed = [(word, n * 0.1, n * 0.1 + 0.1) for n, word in enumerate(words.split())]
    lines = exported(openrouter, tmp_path, *timed, said=said).splitlines()
    assert "|".join(line.split("] ", 1)[1] for line in lines) == text


@pytest.mark.parametrize(
    ("said", "words", "lines"),
    [
        # Words without a space between them still part at a pause.
        ("你好,我是王", [("你好", 0, 1), ("我是王", 61, 62)], [(0, 1), (61, 62)]),
        (
            "一共20个",
            [("一共", 0, 1), ("20", 30, 31), ("个", 61, 62)],
            [(0, 1), (30, 31), (61, 62)],
        ),
        ("Wait—what now", [("Wait", 0, 1), ("what", 40, 41), ("now", 41, 42)], [(0, 1), (40, 42)]),
        # But a wrong time inside a word doesn't split it.
        ("Кто-то", [(" Кто", 0, 1), ("-то", 3, 4)], [(0, 4)]),
        ("3.5", [(" 3", 0, 1), (".5", 2.5, 3)], [(0, 3)]),
        # A mark doesn't hide a pause, nor does an entry with no text.
        (
            "Hi, there",
            [("Hi", 0, 0.5), (",", 0.5, 60), ("there", 60, 60.5)],
            [(0, 0.5), (60, 60.5)],
        ),
        ("Hi there", [("Hi", 0, 0.5), ("", 0.5, 60), ("there", 60, 60.5)], [(0, 0.5), (60, 60.5)]),
        ("Hi there", [("Hi", 0, 0.5), ("", None, None), ("there", 0.5, 1)], [(0, 1)]),
    ],
)
def test_a_line_keeps_the_times_of_its_words(said, words, lines):
    answer = {"text": said, "words": [{"word": w, "start": s, "end": e} for w, s, e in words]}
    built = cloud.segments(cloud._words(answer, "openrouter/a/b"))
    assert [(line.start, line.end) for line in built] == lines


@pytest.mark.parametrize("stop", [".", ",", "…", "—"])
def test_unspaced_text_with_other_marks_keeps_the_length_limit(stop):
    words = [{"word": "你好", "start": n * 4, "end": n * 4 + 3.9} for n in range(200)]
    answer = {"text": f"你好{stop}" * 200, "words": words}
    built = cloud.segments(cloud._words(answer, "openrouter/a/b"))
    assert max(line.end - line.start for line in built) <= 15
    assert "".join(line.text for line in built) == answer["text"]


def test_an_answer_of_only_a_tag_is_silence():
    assert cloud._words({"text": "<|speaker:0|>", "words": []}, "openrouter/a/b") == []


def test_words_returned_in_pieces_are_put_back_together(openrouter, ffmpeg, tmp_path):
    # The shape openai/whisper-large-v3 returns: a leading space marks a new word.
    text = exported(
        openrouter,
        tmp_path,
        (" Кто", 0.0, 0.2),
        ("-то", 0.2, 0.4),
        (" из", 0.5, 0.6),
        ("-за", 0.6, 0.8),
        (" real", 0.9, 1.0),
        ("-life", 1.0, 1.2),
        (" A", 1.3, 1.4),
        ("+", 1.4, 1.5),
        (".", 1.5, 1.6),
    )
    assert text == "[00:00:00] Кто-то из-за real-life A+.\n"
    (stored,) = pipeline.list_transcripts()
    assert stored.duration == 1.6


# No real answer in a script written without spaces was seen; these words are made up.
@pytest.mark.parametrize(
    ("words", "text"),
    [
        (["今天", "天气", "很", "好"], "今天天气很好"),
        (["これ", "は", "テスト", "です"], "これはテストです"),
        (["สวัสดี", "ครับ"], "สวัสดีครับ"),
        (["ສະບາຍ", "ດີ"], "ສະບາຍດີ"),
        (["សួស្តី", "បង"], "សួស្តីបង"),
        (["မင်္ဂလာ", "ပါ"], "မင်္ဂလာပါ"),
        (["好", "，", "的"], "好，的"),
        (["안녕", "하세요"], "안녕 하세요"),
        (["用", "iPhone", "拍"], "用 iPhone 拍"),
    ],
)
def test_no_space_is_put_between_words_of_a_script_written_without_them(
    openrouter, ffmpeg, tmp_path, words, text
):
    timed = [(word, n * 0.1, n * 0.1 + 0.1) for n, word in enumerate(words)]
    # The text differs from the words, so it can't show where the spaces go.
    assert exported(openrouter, tmp_path, *timed, said="x") == f"[00:00:00] {text}\n"


@pytest.mark.parametrize("end", ["。", "？", "！", "。」"])
def test_a_full_width_mark_ends_a_sentence(openrouter, ffmpeg, tmp_path, end):
    text = exported(openrouter, tmp_path, (f"好{end}", 0.0, 0.5), ("的", 0.6, 1.0))
    assert text == f"[00:00:00] 好{end}\n[00:00:00] 的\n"


def test_unspaced_words_stay_apart_in_an_answer_that_marks_words_with_spaces(
    openrouter, ffmpeg, tmp_path
):
    # Made up too: were they pieces of one word, no line could end inside it.
    text = exported(openrouter, tmp_path, (" Hi.", 0.0, 0.5), (" 今天", 1.0, 2.0), ("好", 4.0, 5.0))
    assert text == "[00:00:00] Hi.\n[00:00:01] 今天\n[00:00:04] 好\n"


def test_the_mp3_carries_no_tags_or_chapters(openrouter, ffmpeg, tmp_path):
    pipeline.run(str(local(tmp_path)), tmp_path / "out", model=MAI)
    (command,) = ffmpeg.commands
    for option in ("-map_metadata", "-map_chapters"):
        assert command[command.index(option) + 1] == "-1"


def test_the_key_is_not_shown_when_openrouter_cannot_be_reached(
    openrouter, ffmpeg, tmp_path, capsys
):
    openrouter.error = BadStatusLine(f"Bearer {KEY}")
    assert "Can't reach OpenRouter" in assert_fails(tmp_path, capsys)


@pytest.mark.parametrize("status", [200, 400])
@pytest.mark.parametrize("quoted", [base64.b64encode(MP3).decode(), "SUQzBAAAAAAA" * 20])
def test_an_error_that_quotes_the_request_shows_neither_the_audio_nor_much_else(
    openrouter, ffmpeg, tmp_path, capsys, status, quoted
):
    openrouter.status = status
    openrouter.answer = {"error": {"message": f"Invalid input: {quoted} " + "so it is. " * 500}}
    err = assert_fails(tmp_path, capsys)
    assert "Invalid input:" in err
    assert quoted[:40] not in err
    assert len(err) < 1000


def test_a_null_error_is_not_an_error(openrouter, ffmpeg, tmp_path):
    openrouter.answer = {**load("mai-transcribe-2.5.json"), "error": None}
    assert pipeline.run(str(local(tmp_path)), tmp_path / "out", model=MAI).exists()


def test_an_error_with_status_200_reports_the_cost_it_carries(openrouter, ffmpeg, tmp_path, capsys):
    openrouter.answer = {"error": {"message": "gave up"}, "usage": {"cost": 0.1}}
    assert "Cost: $0.1000" in assert_fails(tmp_path, capsys)


@pytest.mark.parametrize("usage", [None, {}, {"cost": None}, {"cost": float("nan")}])
def test_an_answer_without_a_cost_says_it_is_unknown(openrouter, ffmpeg, tmp_path, capsys, usage):
    openrouter.answer = {**load("mai-transcribe-2.5.json"), "usage": usage}
    pipeline.run(str(local(tmp_path)), tmp_path / "out", model=MAI)
    err = capsys.readouterr().err
    assert "Cost: unknown" in err
    assert "$" not in err


def test_blank_words_with_an_empty_text_are_silence(openrouter, ffmpeg, tmp_path):
    openrouter.answer = {"text": "", "words": [{"word": " ", "start": 0, "end": 1}]}
    path = pipeline.run(str(local(tmp_path)), tmp_path / "out", model=MAI)
    assert path.read_text(encoding="utf-8") == ""


@pytest.mark.parametrize("time", [float("nan"), float("inf")])
def test_a_time_that_is_no_number_counts_as_no_word_times(
    openrouter, ffmpeg, tmp_path, capsys, time
):
    openrouter.answer = {"text": "Hi.", "words": [{"word": "Hi.", "start": time, "end": 1}]}
    assert "word times" in assert_fails(tmp_path, capsys)
