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
from difflib import SequenceMatcher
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
CHUNK_SECONDS = 900
OVERLAP_SECONDS = 10
# Every frame of the MP3 has the same size and length, so a length needs no measuring and a cut
# is off by half a frame at most.
FRAME_BYTES = 288
FRAME_SECONDS = 0.036
# The encoder ends two or three frames after the audio, which is not worth another Chunk.
PADDING_SECONDS = 0.15
# How far apart two Chunks may put one word.
SAME_WORD_SECONDS = 0.7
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
        raise CloudError(f"Set {KEY_VARIABLE} to use a Cloud model.")
    # http.client would put a value it can't send into its own error message.
    if not (key.isascii() and key.isprintable()):
        raise CloudError(f"{KEY_VARIABLE} holds characters that can't be sent; set it again.")
    return key


def answer(audio: Path, *, model: str, language: str | None) -> dict:
    """What OpenRouter says about audio, sent as one request; fixtures are recorded from it."""
    key = require_key()
    with tempfile.TemporaryDirectory() as folder:
        recording = Path(folder) / "recording.mp3"
        _to_mp3(audio, recording)
        return _request(recording.read_bytes(), model, language, key)


def run(
    audio: Path,
    *,
    model: str,
    language: str | None,
    progress: Callable[[float], None] | None = None,
) -> Result:
    """Transcribe audio with a Cloud model, under its full name. Nothing is kept on disk."""
    key = require_key()
    chunks: list[tuple[float, list[Word]]] = []
    languages: list[str | None] = []
    costs: list[float | None] = []
    with tempfile.TemporaryDirectory() as folder:
        recording = Path(folder) / "recording.mp3"
        _to_mp3(audio, recording)
        starts = _starts(recording.stat().st_size)
        try:
            for start in starts:
                chunk = _cut(recording, start, last=start == starts[-1])
                said = _request(chunk, model, language, key)
                costs.append(_cost(said))
                chunks.append((start, _words(said, model)))
                languages.append(str(said.get("language") or "").lower() or None)
                if progress is not None:
                    progress(len(chunks) / len(starts))
        except CloudError as error:
            if error.paid:
                costs.append(error.cost)
            error.paid, error.cost = bool(costs), _total(costs)
            raise
    main = canonical_language(language or _main_language(languages, [words for _, words in chunks]))
    return Result(Transcript(segments(join(chunks)), main, model), _total(costs))


def _starts(size: int) -> list[int]:
    """The seconds at which the Chunks of an MP3 of size bytes start.

    Each starts an overlap before the previous one ends, so none holds only the overlap.
    """
    seconds = size / FRAME_BYTES * FRAME_SECONDS
    starts = [0]
    while starts[-1] + CHUNK_SECONDS + PADDING_SECONDS < seconds:
        starts.append(starts[-1] + CHUNK_SECONDS - OVERLAP_SECONDS)
    return starts


def _cut(recording: Path, start: int, *, last: bool) -> bytes:
    """The Chunk of the MP3 that starts at start seconds; the last one runs to the end."""
    with recording.open("rb") as file:
        file.seek(round(start / FRAME_SECONDS) * FRAME_BYTES)
        return file.read(-1 if last else round(CHUNK_SECONDS / FRAME_SECONDS) * FRAME_BYTES)


def _total(costs: Sequence[float | None]) -> float | None:
    """The sum, or None when an answer did not say its cost: a part would pass for the whole."""
    known = [cost for cost in costs if cost is not None]
    return math.fsum(known) if known and len(known) == len(costs) else None


def _main_language(languages: Sequence[str | None], chunks: Sequence[Sequence[Word]]) -> str:
    """The language with the most speech, by the time its Chunks' words take."""
    spoken: dict[str, float] = {}
    for language, words in zip(languages, chunks, strict=True):
        if language:
            time = sum(max(0.0, word.end - word.start) for word in words)
            spoken[language] = spoken.get(language, 0.0) + time
    return max(spoken, key=lambda language: spoken[language], default="unknown")


def join(chunks: Sequence[tuple[float, Sequence[Word]]]) -> list[Word]:
    """The words of one recording from (start, words) of its Chunks, words in the Chunk's time.

    Each Seam goes to a word both Chunks heard: one in a run of two or more if there is any,
    then the one nearest the middle of the overlap. Without such a word it is the middle.
    """
    joined: list[Word] = []
    for start, words in chunks:
        later = _in_order([Word(w.start + start, w.end + start, w.text) for w in words])
        if joined:
            keep, skip = _seam(joined, later, start)
            joined = _in_order(joined[:keep] + later[skip:])
        else:
            joined = later
    return joined


def _in_order(words: Sequence[Word]) -> list[Word]:
    """The same words with times that never go backwards, from one word to the next too."""
    ordered: list[Word] = []
    for word in words:
        start = word.start
        if ordered:
            last = ordered[-1]
            start = max(start, last.start)
            ordered[-1] = last._replace(end=min(last.end, start))
        ordered.append(Word(start, max(start, word.end), word.text))
    return ordered


def _seam(before: Sequence[Word], after: Sequence[Word], start: float) -> tuple[int, int]:
    """How many words to keep of `before`, and to skip of `after`, whose Chunk begins at start."""
    middle = start + OVERLAP_SECONDS / 2
    shared = _shared(before, after, start)
    if shared:
        _, _, keep, skip = min(
            (not in_run, abs(before[i].start - middle), i, j) for i, j, in_run in shared
        )
        return keep, skip
    keep = sum(word.start < middle for word in before)
    # A word across the middle may start on either side of it, so it is taken only once.
    skip = sum(word.end <= middle for word in after)
    if keep and skip < len(after):
        last, first = before[keep - 1], after[skip]
        if (
            first.start - last.start <= SAME_WORD_SECONDS
            and (first.start + first.end) / 2 < last.end
        ):
            skip += 1
    return keep, skip


def _shared(
    before: Sequence[Word], after: Sequence[Word], start: float
) -> list[tuple[int, int, bool]]:
    """The words both Chunks heard in their overlap: index in each, and whether in a run.

    Each word is paired with the equal one nearest in time, and only if that holds both ways,
    so repeats ("да-да-да") pair up right. SequenceMatcher then finds the pairs in one order.
    """
    # A little wider than the overlap, because a model's times may be slightly off.
    low, high = start - SAME_WORD_SECONDS, start + OVERLAP_SECONDS + SAME_WORD_SECONDS
    ours, theirs = (
        [(i, _plain(w.text), w.start) for i, w in enumerate(words) if low <= w.start <= high]
        for words in (before, after)
    )
    # A dash on its own is no word, so it neither matches nor breaks a run.
    ours, theirs = ([w for w in words if w[1]] for words in (ours, theirs))

    def nearest(word: tuple[int, str, float], others: list[tuple[int, str, float]]) -> int | None:
        gaps = [(round(abs(time - word[2]), 3), i) for i, text, time in others if text == word[1]]
        gap, index = min(gaps, default=(math.inf, None))
        return index if gap <= SAME_WORD_SECONDS else None

    pairs = {word[0]: nearest(word, theirs) for word in ours}
    partners = {word[0]: nearest(word, ours) for word in theirs}
    # A paired word gets one name in both sequences, any other a name the other lacks.
    blocks = SequenceMatcher(
        None,
        [i if j is not None and partners[j] == i else -1 for i, j in pairs.items()],
        [i if i is not None and pairs[i] == j else -2 for j, i in partners.items()],
        autojunk=False,
    ).get_matching_blocks()
    return [
        (ours[block.a + n][0], theirs[block.b + n][0], block.size > 1)
        for block in blocks
        for n in range(block.size)
    ]


def _plain(text: str) -> str:
    """A word without what two answers may write differently."""
    return re.sub(r"[\W_]", "", text.lower().replace("ё", "е"))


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
    """Mono MP3 at 16 kHz and 64 kbit/s, which is all speech needs and keeps requests small.

    Its frames stand alone (no bit reservoir, no header before them), so any run of them is
    an MP3 too, and cutting them needs no seeking in the Media, which some formats do badly.
    """
    command = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(audio)]
    # No tags or chapters: they can hold names and places, which the request needn't carry.
    command += ["-vn", "-map_metadata", "-1", "-map_chapters", "-1"]
    command += ["-ac", "1", "-ar", "16000", "-b:a", "64k"]
    command += ["-reservoir", "0", "-write_xing", "0", "-id3v2_version", "0", str(target)]
    done = run_ffmpeg(command, check=False, capture_output=True)
    if done.returncode != 0:
        lines = done.stderr.decode(errors="replace").strip().splitlines()
        why = lines[-1] if lines else f"exit code {done.returncode}"
        raise CloudError(f"ffmpeg couldn't read the audio of {audio.name}: {why}")


def _request(chunk: bytes, model: str, language: str | None, key: str) -> dict:
    """Send one request to OpenRouter and return its answer. The only place that sends."""
    audio = base64.b64encode(chunk).decode()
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
