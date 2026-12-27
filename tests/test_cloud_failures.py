"""What a Cloud Run does when OpenRouter fails: what it retries, what it says and what stays."""

import base64
import io
import json
from email.message import Message
from http.client import IncompleteRead, RemoteDisconnected
from urllib.error import HTTPError, URLError

import pytest
from conftest import KEY, MP3
from support import load

from media_transcribe import cli, cloud, pipeline

MAI = "openrouter/microsoft/mai-transcribe-2.5"
ANSWER = load("mai-transcribe-2.5.json")


@pytest.fixture
def audio(tmp_path):
    path = tmp_path / "call.mp3"
    path.write_bytes(b"x")
    return path


@pytest.fixture
def run(audio, tmp_path, capsys):
    """Run the CLI on a local file and return its exit code and stderr."""

    def start(*options):
        code = cli.main([str(audio), "-o", str(tmp_path / "out"), "-m", MAI, *options])
        return code, capsys.readouterr().err

    return start


def refusal(status, message="slow down", headers=(), **body):
    """The error urllib raises for an HTTP status, with OpenRouter's shape of body."""
    sent = Message()
    for name, value in headers:
        sent[name] = value
    body = {"error": {"message": message, "code": status}, **body}
    return HTTPError(cloud.URL, status, "error", sent, io.BytesIO(json.dumps(body).encode()))


@pytest.mark.parametrize(
    "failure",
    [
        lambda: refusal(429),
        lambda: refusal(408),
        lambda: refusal(500),
        lambda: refusal(502),
        lambda: refusal(503),
        lambda: refusal(524),
        lambda: TimeoutError("timed out"),
        lambda: URLError(TimeoutError("timed out")),
        lambda: URLError(ConnectionResetError("reset")),
        lambda: RemoteDisconnected("closed"),
        lambda: ConnectionResetError("reset"),
        lambda: IncompleteRead(b"{"),
    ],
)
def test_a_short_outage_is_retried_and_one_line_says_so(openrouter, ffmpeg, run, failure):
    openrouter.answers = [failure(), ANSWER]
    code, err = run()
    assert code == 0
    assert len(openrouter.requests) == 2
    assert openrouter.pauses == [2]
    (line,) = [line for line in err.splitlines() if "retry" in line]
    assert "trying again in 2 s (retry 1 of 3)" in line
    assert len(pipeline.list_transcripts()) == 1


def test_after_three_retries_with_growing_pauses_the_run_fails(openrouter, ffmpeg, run):
    openrouter.answers = [refusal(503, "no provider") for _ in range(4)]
    code, err = run()
    assert code == 1
    assert len(openrouter.requests) == 4
    assert openrouter.pauses == [2, 4, 8]
    assert len([line for line in err.splitlines() if "trying again" in line]) == 3
    assert "OpenRouter answered 503: no provider; gave up after 3 retries" in err
    assert pipeline.list_transcripts() == []


@pytest.mark.parametrize("status", [400, 401, 402, 403, 404, 413, 422])
def test_another_4xx_is_not_retried(openrouter, ffmpeg, run, status):
    openrouter.answers = [refusal(status)]
    code, err = run()
    assert code == 1
    assert len(openrouter.requests) == 1
    assert openrouter.pauses == []
    assert "retr" not in err


def test_each_chunk_has_its_own_retries(openrouter, ffmpeg, run):
    ffmpeg.seconds = 1000
    refused = [refusal(429) for _ in range(6)]
    openrouter.answers = [*refused[:3], ANSWER, *refused[3:], ANSWER]
    code, err = run()
    assert code == 0, err
    assert openrouter.pauses == [2, 4, 8, 2, 4, 8]
    first, second = openrouter.sent()[:4], openrouter.sent()[4:]
    assert first == [first[0]] * 4
    assert second == [second[0]] * 4
    assert first[0] != second[0]


def test_the_client_waits_longer_than_the_provider_may_take(openrouter, ffmpeg, run):
    assert run()[0] == 0
    (timeout,) = openrouter.timeouts
    assert timeout > 60


# 2026-12-27 12:00:00 UTC
NOW = 1798372800.0


@pytest.mark.parametrize(
    ("asked", "pause"),
    [
        ("7", 7),
        ("0.5", 0.5),
        (" 30 ", 30),
        ("0", 0),
        ("-5", 0),
        ("60", 60),
        ("3600", 60),
        ("inf", 60),
        ("1" * 400, 60),
        ("Sun, 27 Dec 2026 12:00:20 GMT", 20),
        ("Sun, 27 Dec 2026 15:00:20 +0300", 20),
        ("Sun, 27 Dec 2026 12:00:20 -0000", 20),
        ("Sun, 27 Dec 2026 13:00:00 GMT", 60),
        ("Sun, 27 Dec 2026 11:00:00 GMT", 0),
        # Nonsense leaves the pause as it would be without the header.
        ("soon", 2),
        ("", 2),
        ("nan", 2),
        ("Sun, 99 Dec 2026 12:00:00 GMT", 2),
        ("Sun, 27 Dec 99999999999999999999 12:00:00 GMT", 2),
    ],
)
def test_the_pause_is_the_one_retry_after_asks_for_up_to_60_seconds(
    openrouter, ffmpeg, run, monkeypatch, asked, pause
):
    monkeypatch.setattr(cloud, "now", lambda: NOW)
    openrouter.answers = [refusal(429, headers=[("retry-after", asked)]), ANSWER]
    code, err = run()
    assert code == 0, err
    assert openrouter.pauses == [pytest.approx(pause)]


# The body of a real 402, which also came with credit left while other requests were in flight.
IN_FLIGHT = (
    "This request would exceed your available credits given your current in-flight requests. "
    "Retry after in-flight requests settle, or add credits."
)


@pytest.mark.parametrize("status", [200, 402])
def test_a_402_says_the_credit_ran_out_and_where_to_add_it(openrouter, ffmpeg, run, status):
    metadata = {"reason": "in_flight_budget_exhausted"}
    error = {"message": IN_FLIGHT, "code": 402, "metadata": metadata}
    openrouter.status = status
    openrouter.answer = {"error": error, "user_id": "user_2abc"}
    code, err = run()
    assert code == 1
    assert len(openrouter.requests) == 1
    assert "credit has run out or is too low" in err
    assert "https://openrouter.ai/settings/credits" in err
    assert IN_FLIGHT in err
    assert "user_2" not in err


@pytest.mark.parametrize("code", [429, "429", 500, 503, 408])
def test_an_error_code_in_an_answer_with_status_200_is_treated_like_a_status(
    openrouter, ffmpeg, run, code
):
    openrouter.answers = [{"error": {"message": "busy", "code": code}}, ANSWER]
    exit_code, err = run()
    assert exit_code == 0, err
    assert openrouter.pauses == [2]
    assert f"OpenRouter sent an error {code}: busy; trying again" in err


@pytest.mark.parametrize(
    "error",
    [
        {"message": "no", "code": 400},
        {"message": "no", "code": "server_error"},
        {"message": "no"},
        "no",
    ],
)
def test_another_error_code_with_status_200_is_not_retried(openrouter, ffmpeg, run, error):
    openrouter.answers = [{"error": error}]
    assert run()[0] == 1
    assert len(openrouter.requests) == 1


def paid(cost):
    return {"error": {"message": "gave up", "code": 502}, "usage": {"cost": cost}}


@pytest.mark.parametrize("status", [200, 502])
def test_a_retried_try_that_was_paid_for_counts_into_the_cost(openrouter, ffmpeg, run, status):
    openrouter.answers = [
        paid(0.1) if status == 200 else refusal(502, usage={"cost": 0.1}),
        {**ANSWER, "usage": {"cost": 0.02}},
    ]
    code, err = run()
    assert code == 0, err
    (line,) = [line for line in err.splitlines() if "trying again" in line]
    assert "that try cost $0.1000" in line
    assert "Cost: $0.1200\n" in err


def test_every_paid_try_counts_when_the_run_fails(openrouter, ffmpeg, run):
    ffmpeg.seconds = 1000
    first = {**ANSWER, "usage": {"cost": 0.2}}
    openrouter.answers = [first, *[paid(0.01) for _ in range(4)]]
    code, err = run()
    assert code == 1
    assert "Cost: $0.2400\n" in err


def test_a_paid_try_is_counted_when_the_last_one_cost_nothing(openrouter, ffmpeg, run):
    openrouter.answers = [paid(0.01), refusal(400)]
    code, err = run()
    assert code == 1
    assert "Cost: $0.0100\n" in err


@pytest.mark.parametrize(
    "failure", [lambda: URLError(TimeoutError("timed out")), lambda: refusal(429)]
)
def test_a_try_that_named_no_cost_leaves_the_total_known(openrouter, ffmpeg, run, failure):
    openrouter.answers = [failure(), {**ANSWER, "usage": {"cost": 0.02}}]
    assert "Cost: $0.0200\n" in run()[1]


def test_a_run_whose_every_try_went_unanswered_says_the_cost_is_unknown(openrouter, ffmpeg, run):
    openrouter.error = TimeoutError("read timed out")
    code, err = run()
    assert code == 1
    assert "Cost: unknown\n" in err


@pytest.mark.parametrize("status", [200, 503])
def test_no_line_shows_the_key_or_the_audio(openrouter, ffmpeg, run, status):
    quoted = f"Bearer {KEY}\nsaid {base64.b64encode(MP3).decode()}"
    openrouter.status = status
    openrouter.answer = {"error": {"message": quoted, "code": 503}, "user_id": "user_2abc"}
    code, err = run()
    assert code == 1
    assert KEY not in err
    assert base64.b64encode(MP3).decode() not in err
    assert "user_2" not in err
    assert "Traceback" not in err
    # A retry is one line, whatever OpenRouter's message holds.
    assert len([line for line in err.splitlines() if "said" in line]) == 4
    assert len([line for line in err.splitlines() if "said" in line and "Bearer" in line]) == 4


def test_a_failed_run_keeps_its_media_and_a_rerun_sends_every_chunk_again(
    openrouter, ffmpeg, ytdlp, library_db, tmp_path
):
    ytdlp.result = load("youtube-video.json")
    url = "https://youtu.be/nBVuemyrMgE"
    ffmpeg.seconds = 2000
    openrouter.answers = [ANSWER, ANSWER, refusal(402), ANSWER, ANSWER, ANSWER]
    assert cli.main([url, "-o", str(tmp_path), "-m", MAI]) == 1
    (media,) = library_db.parent.rglob("source.m4a")
    assert pipeline.list_transcripts() == []
    assert cli.main([url, "-o", str(tmp_path), "-m", MAI]) == 0
    sent = openrouter.sent()
    assert sent[3:] == sent[:3]
    assert not media.exists()


def test_the_bar_is_ended_before_a_line_about_a_retry_or_the_cost(openrouter, ffmpeg, run):
    ffmpeg.seconds = 2000
    openrouter.answers = [ANSWER, refusal(429), refusal(402)]
    _, err = run()
    lines = err.replace("\r", "\n").splitlines()
    assert any(line.startswith("OpenRouter answered 429") for line in lines)

    openrouter.requests.clear()
    openrouter.answers = [ANSWER, refusal(402)]
    _, err = run()
    assert any(line.startswith("Cost: $") for line in err.splitlines())


def test_media_without_any_audio_samples_is_an_error_before_anything_is_sent(
    openrouter, ffmpeg, run, monkeypatch
):
    # ffmpeg exits 0 and writes an empty MP3 for such Media.
    monkeypatch.setattr(ffmpeg, "written", classmethod(lambda cls: b""))
    code, err = run()
    assert code == 1
    assert "call.mp3 has no audio to transcribe" in err
    assert openrouter.requests == []


@pytest.mark.parametrize(
    "failure",
    [
        lambda: TimeoutError("timed out"),
        lambda: RemoteDisconnected("closed"),
        lambda: ConnectionResetError("reset"),
        lambda: IncompleteRead(b"{"),
    ],
)
def test_a_try_lost_after_it_was_sent_may_have_cost_more_than_the_total(
    openrouter, ffmpeg, run, failure
):
    openrouter.answers = [failure(), {**ANSWER, "usage": {"cost": 0.02}}]
    assert "Cost: at least $0.0200\n" in run()[1]


def test_a_run_that_fails_on_timeouts_after_paying_says_at_least(openrouter, ffmpeg, run):
    ffmpeg.seconds = 1000
    openrouter.answers = [
        {**ANSWER, "usage": {"cost": 0.2}},
        *[TimeoutError("timed out") for _ in range(4)],
    ]
    code, err = run()
    assert code == 1
    assert "Cost: at least $0.2000\n" in err
