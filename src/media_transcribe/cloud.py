"""Transcribe through a Cloud model on OpenRouter and return the Transcript and its cost.

The only module that talks to OpenRouter. The key and the request body never go into a message.
"""

import base64
import json
import math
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
from urllib.request import HTTPRedirectHandler, Request, build_opener

from media_transcribe.errors import UserError
from media_transcribe.transcript import Segment, Transcript

URL = "https://openrouter.ai/api/v1/audio/transcriptions"
KEY_VARIABLE = "OPENROUTER_API_KEY"
PREFIX = "openrouter"
DEFAULT_MODEL = "microsoft/mai-transcribe-2.5"
# Bare `openrouter` takes DEFAULT_MODEL, except for a language it doesn't list and Scribe does.
# Read on 2026-12-27 from the "MAI-Transcribe supported languages" table, column 2.5, of
# https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support and from
# https://elevenlabs.io/docs/capabilities/speech-to-text. The codes are canonical ones (see
# canonical_language). Norwegian is left to the default: MAI lists `nb`. A real Run showed that
# Scribe returns word times; it is untested on speech in the languages of this table.
_SCRIBE_ONLY = (
    "am ast be ceb ny ff lg ka ha ig ga kea km ku ky lo ln luo lb mt mi mn nso oc ps sn sd si so "
    "tg umb uz wo xh zu"
)
LANGUAGE_MODELS = dict.fromkeys(_SCRIBE_ONLY.split(), "elevenlabs/scribe-v3")
# Other codes of a language either list holds, each before the one code a Cloud Run keeps:
# ISO 639-1 where there is one. ISO 639-3 first, then the other ISO 639-2 codes and Norwegian's.
_ALIASES = (
    "afr:af amh:am ara:ar hye:hy asm:as aze:az bel:be ben:bn bos:bs bul:bg mya:my cat:ca nya:ny "
    "hrv:hr ces:cs dan:da nld:nl eng:en est:et fin:fi fra:fr ful:ff glg:gl lug:lg kat:ka deu:de "
    "ell:el guj:gu hau:ha heb:he hin:hi hun:hu isl:is ibo:ig ind:id gle:ga ita:it jpn:ja jav:jv "
    "kan:kn kaz:kk khm:km kor:ko kur:ku kir:ky lao:lo lav:lv lin:ln lit:lt ltz:lb mkd:mk msa:ms "
    "mal:ml mlt:mt zho:zh mri:mi mar:mr mon:mn nep:ne nor:no oci:oc ori:or pus:ps fas:fa pol:pl "
    "por:pt pan:pa ron:ro rus:ru srp:sr sna:sn snd:sd sin:si slk:sk slv:sl som:so spa:es swa:sw "
    "swe:sv tam:ta tgk:tg tel:te tha:th tur:tr ukr:uk urd:ur uzb:uz vie:vi cym:cy wol:wo xho:xh "
    "zul:zu "
    "arm:hy bur:my chi:zh cze:cs dut:nl fre:fr geo:ka ger:de gre:el ice:is mac:mk mao:mi may:ms "
    "per:fa rum:ro slo:sk wel:cy nb:no nn:no nob:no nno:no"
)
_CANONICAL = dict(pair.split(":") for pair in _ALIASES.split())
# Longer than the 60 seconds OpenRouter gives a provider, so its own error arrives.
TIMEOUT_SECONDS = 180
PAUSE_SECONDS = 1.0
SEGMENT_SECONDS = 15.0
# The most of OpenRouter's own message that an error shows.
MESSAGE_LENGTH = 500
_NAME = re.compile(rf"{PREFIX}(/[^/\s:]+/[^/\s:]+(:[^/\s:]+)?)?")
_SENTENCE_END = (".", "?", "!", "…", "。", "？", "！")
_CLOSING = "\"')]}»”’」』）】》"
# A long run of base64 is the audio, or a piece of it, quoted back.
_BASE64 = re.compile(r"[A-Za-z0-9+/=]{64,}")
# Scripts written without spaces between words, and their full-width punctuation.
_UNSPACED = re.compile(
    "["
    "\u0e00-\u0eff"  # Thai, Lao
    "\u1000-\u109f\ua9e0-\ua9ff\uaa60-\uaa7f"  # Burmese
    "\u1780-\u17ff\u19e0-\u19ff"  # Khmer
    "\u3040-\u30ff\u31f0-\u31ff\uff66-\uff9f\U0001aff0-\U0001b16f"  # Hiragana, Katakana
    "\u2e80-\u2fdf\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0003ffff"  # Han
    "\u3000-\u303f\uff01-\uff65"  # full-width punctuation and forms
    "]"
)


class _NoRedirect(HTTPRedirectHandler):
    """A redirect would take the key to wherever it points, so a 3xx is an HTTP error."""

    def redirect_request(self, *args: object) -> None:
        return None


urlopen = build_opener(_NoRedirect).open  # tests replace this name


class CloudError(UserError):
    """A Cloud model gave no Transcript.

    `paid` says the Run had paid by then, and `cost` how much; None when no answer said.
    """

    paid = False
    cost: float | None = None


class KeyUnusableError(CloudError):
    """The OpenRouter key is missing or can't be sent."""

    marker = "openrouter_key"


class Word(NamedTuple):
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Result:
    transcript: Transcript
    cost: float | None  # in US dollars; None when the answer did not say


def is_cloud_name(model: str) -> bool:
    """Whether model names a Cloud model: `openrouter` or `openrouter/<author>/<model>`."""
    return _NAME.fullmatch(model) is not None


def canonical_language(code: str) -> str:
    """The one code a Cloud Run keeps for a language; an unknown code is only lowercased."""
    code = code.lower()
    return _CANONICAL.get(code, code)


def full_name(model: str, language: str | None) -> str:
    """The `openrouter/<author>/<model>` a name stands for; language is a canonical code."""
    if model != PREFIX:
        return model
    return f"{PREFIX}/{LANGUAGE_MODELS.get(language, DEFAULT_MODEL)}"


def require_key() -> str:
    """The OpenRouter key, or an error that says to set it."""
    key = os.environ.get(KEY_VARIABLE, "").strip()
    if not key:
        raise KeyUnusableError(f"Set {KEY_VARIABLE} to use a Cloud model.")
    # http.client would put a value it can't send into its own error message.
    if not (key.isascii() and key.isprintable()):
        raise KeyUnusableError(f"{KEY_VARIABLE} holds characters that can't be sent; set it again.")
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
        error.paid, error.cost = True, cost
        raise
    detected = canonical_language(language or str(said.get("language") or "unknown"))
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
    return tuple(Segment(line[0].start, line[-1].end, _text(line)) for line in built)


def _text(words: Sequence[Word]) -> str:
    text = ""
    for word in words:
        piece = word.text.strip()
        text += piece if not text or _unspaced(text, piece) else f" {piece}"
    return text


def _unspaced(before: str, after: str) -> bool:
    """Whether the characters that meet are both written without spaces."""
    return bool(_UNSPACED.match(before[-1]) and _UNSPACED.match(after[0]))


def _to_mp3(audio: Path, target: Path) -> None:
    """Mono MP3 at 16 kHz and 64 kbit/s, which is all speech needs and keeps requests small."""
    command = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(audio)]
    # No tags or chapters: they can hold names and places, which the request needn't carry.
    command += ["-vn", "-map_metadata", "-1", "-map_chapters", "-1"]
    command += ["-ac", "1", "-ar", "16000", "-b:a", "64k", str(target)]
    done = run_ffmpeg(command, check=False, capture_output=True)
    if done.returncode != 0:
        lines = done.stderr.decode(errors="replace").strip().splitlines()
        why = lines[-1] if lines else f"exit code {done.returncode}"
        raise CloudError(f"ffmpeg couldn't read the audio of {audio.name}: {why}")


def _request(chunk: Path, model: str, language: str | None, key: str) -> dict:
    """Send one request to OpenRouter and return its answer. The only place that sends."""
    audio = base64.b64encode(chunk.read_bytes()).decode()
    payload = {
        "model": model.removeprefix(f"{PREFIX}/"),
        "input_audio": {"data": audio, "format": "mp3"},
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
                said = _message(error.read(), key, audio)
            raise CloudError(f"OpenRouter answered {error.code}{said}") from None
    except (OSError, HTTPException) as error:
        reason = getattr(error, "reason", None) or str(error) or type(error).__name__
        raise CloudError(f"Can't reach OpenRouter: {_clean(str(reason), key, audio)}") from None
    except ValueError:
        raise CloudError("OpenRouter sent an answer that isn't JSON.") from None
    if not isinstance(answer, dict):
        raise CloudError("OpenRouter sent an answer that isn't a JSON object.")
    if answer.get("error") is not None:
        failure = CloudError(
            f"OpenRouter sent an error{_message(json.dumps(answer).encode(), key, audio)}"
        )
        failure.cost = _cost(answer)
        failure.paid = failure.cost is not None
        raise failure
    return answer


def _message(body: bytes, key: str, audio: str) -> str:
    """`: <error.message>` of an error body, and nothing else of it (it may name the account)."""
    try:
        message = json.loads(body)["error"]["message"]
    except (ValueError, LookupError, TypeError):
        return ""
    return f": {_clean(str(message), key, audio)}"


def _clean(text: str, key: str, audio: str) -> str:
    """Text from outside, fit to show: without the key or the audio, and not endless."""
    text = _BASE64.sub("...", text.replace(key, "***").replace(audio, "..."))
    return text if len(text) <= MESSAGE_LENGTH else f"{text[:MESSAGE_LENGTH]}..."


def _cost(answer: dict) -> float | None:
    usage = answer.get("usage")
    cost = usage.get("cost") if isinstance(usage, dict) else None
    return float(cost) if isinstance(cost, int | float) and math.isfinite(cost) else None


def _words(answer: dict, model: str) -> list[Word]:
    """The words of an answer. Silence has none; text without word times is an error.

    Whisper starts a new word with a space and may return one word in pieces (" Кто", "-то"),
    so in an answer that marks words that way, a piece without the space joins the one before.
    """
    words: list[Word] = []
    try:
        raw = [(w["word"], w) for w in answer.get("words") or []]
        marked = any(text.startswith(" ") for text, _ in raw)
        boundary = False
        for text, times in raw:
            piece = text.strip()
            boundary = boundary or text.startswith(" ")
            if not piece:
                continue
            word = Word(float(times["start"]), float(times["end"]), piece)
            if not (math.isfinite(word.start) and math.isfinite(word.end)):
                raise ValueError("a time that is no number")
            # Unspaced scripts read the same either way, and stay apart so a line can end.
            if marked and words and not boundary and not _unspaced(words[-1].text, piece):
                last = words.pop()
                word = Word(last.start, max(last.end, word.end), last.text + piece)
            words.append(word)
            boundary = False
        complete = bool(words) or not str(answer.get("text") or "").strip()
    except (LookupError, TypeError, ValueError, AttributeError):
        complete = False
    if not complete:
        raise CloudError(
            f"{model} returned no word times, which a Transcript needs; pick another model."
        )
    return words
