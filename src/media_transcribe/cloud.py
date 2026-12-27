"""Transcribe through a Cloud model on OpenRouter and return the Transcript and its cost.

The only module that talks to OpenRouter. The key and the request body never go into a message.
"""

import base64
import json
import os
import re
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from subprocess import run as run_ffmpeg  # tests replace this name
from typing import NamedTuple
from urllib.error import HTTPError
from urllib.request import Request, urlopen  # tests replace `urlopen`

from media_transcribe.errors import UserError
from media_transcribe.transcript import Segment, Transcript

URL = "https://openrouter.ai/api/v1/audio/transcriptions"
KEY_VARIABLE = "OPENROUTER_API_KEY"
PREFIX = "openrouter"
DEFAULT_MODEL = "microsoft/mai-transcribe-2.5"
# Longer than the 60 seconds OpenRouter gives a provider, so its own error arrives.
TIMEOUT_SECONDS = 180
PAUSE_SECONDS = 1.0
SEGMENT_SECONDS = 15.0
_NAME = re.compile(rf"{PREFIX}(/[^/\s:]+/[^/\s:]+(:[^/\s:]+)?)?")
_SENTENCE_END = (".", "?", "!", "…")
_CLOSING = "\"')]}»”’"


class CloudError(UserError):
    """A Cloud model gave no Transcript. `cost` is what the Run had paid by then."""

    cost = 0.0


class Word(NamedTuple):
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Result:
    transcript: Transcript
    cost: float  # in US dollars


def is_cloud_name(model: str) -> bool:
    """Whether model names a Cloud model: `openrouter` or `openrouter/<author>/<model>`."""
    return _NAME.fullmatch(model) is not None


def full_name(model: str, language: str | None) -> str:
    """The `openrouter/<author>/<model>` a Cloud model name stands for."""
    return f"{PREFIX}/{DEFAULT_MODEL}" if model == PREFIX else model


def require_key() -> str:
    """The OpenRouter key, or an error that says to set it."""
    key = os.environ.get(KEY_VARIABLE, "").strip()
    if not key:
        raise CloudError(f"Set {KEY_VARIABLE} to use a Cloud model.")
    # http.client would put a value it can't send into its own error message.
    if not (key.isascii() and key.isprintable()):
        raise CloudError(f"{KEY_VARIABLE} holds characters that can't be sent; set it again.")
    return key


def answer(audio: Path, *, model: str, language: str | None) -> dict:
    """What OpenRouter says about audio, sent as one request; fixtures are recorded from it."""
    key = require_key()
    with tempfile.TemporaryDirectory() as folder:
        chunk = Path(folder) / "chunk.mp3"
        _to_mp3(audio, chunk)
        return _request(chunk, model, language, key)


def run(
    audio: Path,
    *,
    model: str,
    language: str | None,
    progress: Callable[[float], None] | None = None,
) -> Result:
    """Transcribe audio with a Cloud model, under its full name. Nothing is kept on disk."""
    said = answer(audio, model=model, language=language)
    cost = _cost(said)
    try:
        words = _words(said, model)
    except CloudError as error:
        error.cost = cost
        raise
    detected = language or str(said.get("language") or "unknown").lower()
    if progress is not None:
        progress(1.0)
    return Result(Transcript(segments(words), detected, model), cost)


def segments(words: Sequence[Word]) -> tuple[Segment, ...]:
    """Lines of readable length: split after a sentence, at a pause, and before 15 seconds."""
    built: list[list[Word]] = []
    for word in words:
        line = built[-1] if built else None
        if (
            line is None
            or line[-1].text.rstrip(_CLOSING).endswith(_SENTENCE_END)
            # Rounded to milliseconds, so float noise can't move a limit.
            or round(word.start - line[-1].end, 3) >= PAUSE_SECONDS
            or round(word.end - line[0].start, 3) > SEGMENT_SECONDS
        ):
            built.append([word])
        else:
            line.append(word)
    return tuple(
        Segment(line[0].start, line[-1].end, " ".join(w.text.strip() for w in line))
        for line in built
    )


def _to_mp3(audio: Path, target: Path) -> None:
    """Mono MP3 at 16 kHz and 64 kbit/s, which is all speech needs and keeps requests small."""
    command = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(audio)]
    command += ["-vn", "-ac", "1", "-ar", "16000", "-b:a", "64k", str(target)]
    done = run_ffmpeg(command, check=False, capture_output=True)
    if done.returncode != 0:
        lines = done.stderr.decode(errors="replace").strip().splitlines()
        why = lines[-1] if lines else f"exit code {done.returncode}"
        raise CloudError(f"ffmpeg couldn't read the audio of {audio.name}: {why}")


def _request(chunk: Path, model: str, language: str | None, key: str) -> dict:
    """Send one request to OpenRouter and return its answer. The only place that sends."""
    payload = {
        "model": model.removeprefix(f"{PREFIX}/"),
        "input_audio": {"data": base64.b64encode(chunk.read_bytes()).decode(), "format": "mp3"},
        "response_format": "verbose_json",
        "timestamp_granularities": ["word", "segment"],
    }
    if language:
        payload["language"] = language
    request = Request(
        URL,
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        try:
            with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                answer = json.loads(response.read())
        except HTTPError as error:
            with error:
                said = _message(error.read(), key)
            raise CloudError(f"OpenRouter answered {error.code}{said}") from None
    except (OSError, HTTPException) as error:
        reason = getattr(error, "reason", None) or str(error) or type(error).__name__
        raise CloudError(f"Can't reach OpenRouter: {reason}") from None
    except ValueError:
        raise CloudError("OpenRouter sent an answer that isn't JSON.") from None
    if not isinstance(answer, dict) or "error" in answer:
        raise CloudError(f"OpenRouter sent an error{_message(json.dumps(answer).encode(), key)}")
    return answer


def _message(body: bytes, key: str) -> str:
    """`: <error.message>` of an error body, and nothing else of it (it may name the account)."""
    try:
        message = json.loads(body)["error"]["message"]
    except (ValueError, LookupError, TypeError):
        return ""
    return f": {str(message).replace(key, '***')}"


def _cost(answer: dict) -> float:
    usage = answer.get("usage")
    cost = usage.get("cost") if isinstance(usage, dict) else None
    return float(cost) if isinstance(cost, int | float) else 0.0


def _words(answer: dict, model: str) -> list[Word]:
    """The words of an answer. Silence has none; text without word times is an error."""
    try:
        words = [
            Word(float(w["start"]), float(w["end"]), w["word"].strip())
            for w in answer.get("words") or []
        ]
    except (LookupError, TypeError, ValueError, AttributeError):
        words = []
    words = [w for w in words if w.text]
    if not words and (answer.get("words") or str(answer.get("text") or "").strip()):
        raise CloudError(
            f"{model} returned no word times, which a Transcript needs; pick another model."
        )
    return words
