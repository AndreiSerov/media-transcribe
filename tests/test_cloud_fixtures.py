"""The recorded OpenRouter answers, and the script that records them."""

import runpy
import sys
from pathlib import Path

import pytest
from support import load

RECORDED = [
    "mai-transcribe-2.5.json",
    "grok-stt-2.0.json",
    "parakeet-ultra.json",
    "qwen3-asr-1.7b.json",
    "fish-transcribe-2-pro.json",
]
KEPT = {"text", "usage", "language", "duration", "segments", "words"}
SCRIPT = Path(__file__).parent.parent / "scripts/record-openrouter-fixture"


@pytest.mark.parametrize("name", RECORDED)
def test_a_recorded_answer_holds_nothing_about_the_account(name):
    answer = load(name)
    # parakeet-ultra never says which language it heard.
    assert KEPT - {"language"} <= set(answer) <= KEPT
    assert set(answer["usage"]) == {"seconds", "cost"}
    assert "user_" not in str(answer)


def test_the_script_records_an_answer_without_what_names_the_account(
    openrouter, ffmpeg, ytdlp, tmp_path, monkeypatch
):
    ytdlp.result = load("youtube-video.json")
    openrouter.answer = {
        **load(RECORDED[0]),
        "user_id": "user_2abc",
        "id": "gen-1",
        "usage": {"seconds": 20, "cost": 0.0005, "is_byok": False},
    }
    out = tmp_path / "answer.json"
    argv = [str(SCRIPT), "https://youtu.be/nBVuemyrMgE", "x-ai/grok-stt-2.0", str(out)]
    monkeypatch.setattr(sys, "argv", argv)
    runpy.run_path(str(SCRIPT), run_name="__main__")
    assert openrouter.sent()[0]["model"] == "x-ai/grok-stt-2.0"
    recorded = load(out)
    assert set(recorded) == KEPT
    assert recorded["usage"] == {"seconds": 20, "cost": 0.0005}
    assert "user_" not in out.read_text(encoding="utf-8")
