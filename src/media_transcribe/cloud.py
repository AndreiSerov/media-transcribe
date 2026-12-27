"""Transcribe through a Cloud model on OpenRouter and return the Transcript and its cost.

The only module that talks to OpenRouter. The key and the request body never go into a message.
"""

import base64
import json
import math
import os
import re
import socket
import sys
import tempfile
import threading
import unicodedata
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC
from difflib import SequenceMatcher
from email.message import Message
from email.utils import parsedate_to_datetime
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from subprocess import run as run_ffmpeg  # tests replace this name
from time import sleep  # tests replace this name
from time import time as now  # tests replace this name
from typing import Any, NamedTuple, TypeVar
from urllib.error import HTTPError, URLError
from urllib.request import (
    HTTPHandler,
    HTTPRedirectHandler,
    HTTPSHandler,
    Request,
    build_opener,
)

from media_transcribe.errors import UserError
from media_transcribe.transcript import Segment, Transcript

URL = "https://openrouter.ai/api/v1/audio/transcriptions"
CREDITS_URL = "https://openrouter.ai/settings/credits"
KEY_VARIABLE = "OPENROUTER_API_KEY"
PREFIX = "openrouter"
DEFAULT_MODEL = "moondream/parakeet-ultra"
# All the languages it knows; it writes nonsense for others, such as Chinese, and never says
# which it heard. Read on 2026-12-27 from https://huggingface.co/moondream/parakeet-ultra.
_DEFAULT_KNOWS = "bg cs da de el en es et fi fr hr hu it lt lv mt nl pl pt ro ru sk sl sv uk"
DEFAULT_LANGUAGES = set(_DEFAULT_KNOWS.split())
# What bare `openrouter` takes for another language, unless only Scribe lists it.
WIDER_MODEL = "microsoft/mai-transcribe-2.5"
# Some models, such as Qwen's, report the language they detect by name.
_NAMES = (
    "chinese:zh english:en cantonese:yue arabic:ar german:de french:fr spanish:es "
    "portuguese:pt indonesian:id italian:it korean:ko russian:ru thai:th vietnamese:vi "
    "japanese:ja turkish:tr hindi:hi malay:ms dutch:nl swedish:sv danish:da finnish:fi "
    "polish:pl czech:cs filipino:fil persian:fa greek:el hungarian:hu macedonian:mk "
    "romanian:ro"
)
_LANGUAGE_NAMES = dict(pair.split(":") for pair in _NAMES.split())
# Scribe takes the languages it lists and WIDER_MODEL doesn't. Read on 2026-12-27 from the
# "MAI-Transcribe supported languages" table, column 2.5, of
# https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support and from
# https://elevenlabs.io/docs/capabilities/speech-to-text. The codes are canonical ones (see
# canonical_language). Norwegian is left to WIDER_MODEL: MAI lists `nb`. A real Run showed that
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
# How long one socket operation may wait: longer than the 60 seconds OpenRouter gives a provider,
# so its own error arrives. Python holds the whole upload to it too, and the 10 MB a 15-minute
# Chunk takes as base64 need 300 seconds at 256 kbit/s.
TIMEOUT_SECONDS = 300
# How long a whole request may take, which the limit above doesn't say: a server that sends a
# byte now and then never exceeds it. Room for such an upload, the provider and the answer.
REQUEST_SECONDS = 600
# The seconds before each retry of a request, so as many retries as there are pauses.
RETRY_PAUSES = (2, 4, 8)
# The most of the pause that a Retry-After header gets.
LONGEST_PAUSE_SECONDS = 60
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
# What a model writes about the speech, such as <|speaker:0|>.
_TAG = re.compile(r"<\|[^|<>]*\|>")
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


_T = TypeVar("_T")


class _NoRedirect(HTTPRedirectHandler):
    """A redirect would take the key to wherever it points, so a 3xx is an HTTP error."""

    def redirect_request(self, *args: object) -> None:
        return None


class _Connections:
    """The sockets of one request, so that another thread can close them under it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sockets: list[socket.socket] = []
        self._cut = False

    def watch(self, connected: socket.socket) -> None:
        with self._lock:
            # A duplicate stays usable after TLS has taken the socket over.
            self._sockets.append(connected.dup())
            if self._cut:
                self._shut_down()

    def cut(self) -> None:
        """End every connection now, also one that is made later; a blocked read returns."""
        with self._lock:
            self._cut = True
            self._shut_down()

    def close(self) -> None:
        with self._lock:
            for held in self._sockets:
                held.close()
            self._sockets.clear()

    def _shut_down(self) -> None:
        for held in self._sockets:
            with suppress(OSError):  # the other side may have ended it already
                held.shutdown(socket.SHUT_RDWR)


class _Watched(Request):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.connections = _Connections()


class _Watching:
    """For urllib's HTTP handlers: each socket of a _Watched request goes to its connections."""

    def do_open(self, http_class: Callable, request: _Watched, **options: Any) -> Any:
        def connection(*args: Any, **kwargs: Any) -> HTTPConnection:
            made = http_class(*args, **kwargs)
            # http.client has no public hook between TCP connect and a proxy tunnel or TLS.
            create = made._create_connection

            def create_and_watch(*args: Any) -> socket.socket:
                connected = create(*args)
                request.connections.watch(connected)
                return connected

            made._create_connection = create_and_watch
            return made

        return super().do_open(connection, request, **options)


class _HTTP(_Watching, HTTPHandler):
    pass


class _HTTPS(_Watching, HTTPSHandler):
    pass


urlopen = build_opener(_NoRedirect, _HTTP, _HTTPS).open  # tests replace this name


class CloudError(UserError):
    """A Cloud model gave no Transcript.

    `paid` says the Run had paid by then, and `cost` how much; None when no answer said.
    """

    paid = False
    cost: float | None = None
    short = False  # whether `cost` may be short of what was charged
    unanswered = False  # whether the request was sent and no answer said what it cost
    retryable = False  # whether the same request may well succeed a little later
    retry_after: float | None = None  # the seconds OpenRouter asked to wait before that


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
    short: bool = False  # whether a try that may have been paid for is missing from the cost


def is_cloud_name(model: str) -> bool:
    """Whether model names a Cloud model: `openrouter` or `openrouter/<author>/<model>`."""
    return _NAME.fullmatch(model) is not None


def canonical_language(code: str) -> str:
    """The one code a Cloud Run keeps for a language; an unknown code is only lowercased."""
    code = code.lower()
    return _CANONICAL.get(code, code)


def _detected(language: str) -> str:
    """The code of a language as a model reports it: a code, or a name such as `russian`."""
    return canonical_language(_LANGUAGE_NAMES.get(language.lower(), language))


def full_name(model: str, language: str | None) -> str:
    """The `openrouter/<author>/<model>` a name stands for; language is a canonical code."""
    if model != PREFIX:
        return model
    if language is None or language in DEFAULT_LANGUAGES:
        return f"{PREFIX}/{DEFAULT_MODEL}"
    return f"{PREFIX}/{LANGUAGE_MODELS.get(language, WIDER_MODEL)}"


def require_key() -> str:
    """The OpenRouter key, or an error that says to set it."""
    key = os.environ.get(KEY_VARIABLE, "").strip()
    if not key:
        raise KeyUnusableError(f"Set {KEY_VARIABLE} to use a Cloud model.")
    # http.client would put a value it can't send into its own error message.
    if not (key.isascii() and key.isprintable()):
        raise KeyUnusableError(f"{KEY_VARIABLE} holds characters that can't be sent; set it again.")
    return key


def _say(line: str) -> None:
    print(line, file=sys.stderr)


def answer(audio: Path, *, model: str, language: str | None) -> dict:
    """What OpenRouter says about audio, sent as one request; fixtures are recorded from it."""
    key = require_key()
    with tempfile.TemporaryDirectory() as folder:
        recording = Path(folder) / "recording.mp3"
        _to_mp3(audio, recording)
        data = recording.read_bytes()
        return _send(data, model, language, key, costs=[], unanswered=[], say=_say)


def run(
    audio: Path,
    *,
    model: str,
    language: str | None,
    progress: Callable[[float], None] | None = None,
    say: Callable[[str], None] = _say,
) -> Result:
    """Transcribe audio with a Cloud model, under its full name. Nothing is kept on disk.

    A request that fails in passing is retried, and `say` gets a line for each retry.
    """
    key = require_key()
    chunks: list[tuple[float, list[Word]]] = []
    languages: list[str] = []
    costs: list[float | None] = []
    unanswered: list[CloudError] = []
    with tempfile.TemporaryDirectory() as folder:
        recording = Path(folder) / "recording.mp3"
        _to_mp3(audio, recording)
        starts = _starts(recording.stat().st_size)
        try:
            for start in starts:
                chunk = _cut(recording, start, last=start == starts[-1])
                said = _send(
                    chunk, model, language, key, costs=costs, unanswered=unanswered, say=say
                )
                costs.append(_cost(said))
                chunks.append((start, _words(said, model)))
                languages.append(_detected(str(said.get("language") or "")))
                if progress is not None:
                    progress(len(chunks) / len(starts))
        except CloudError as error:
            if error.paid:
                costs.append(error.cost)
            # A try that was sent and never answered may have been paid for too.
            error.paid, error.cost = bool(costs or unanswered), _total(costs)
            error.short = bool(unanswered)
            raise
    spoken = _main_language(languages, [words for _, words in chunks])
    main = canonical_language(language) if language else spoken
    transcript = Transcript(segments(join(chunks)), main, model)
    return Result(transcript, _total(costs), short=bool(unanswered))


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


def _main_language(languages: Sequence[str], chunks: Sequence[Sequence[Word]]) -> str:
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
            joined, later = joined[:keep], later[skip:]
        for word in later:
            _append(joined, word)
    return joined


def _append(words: list[Word], word: Word) -> None:
    """Add a word so that no time goes backwards; the word before it ends by its start."""
    start = word.start
    if words:
        last = words[-1]
        start = max(start, last.start)
        words[-1] = last._replace(end=min(last.end, start))
    words.append(Word(start, max(start, word.end), word.text))


def _in_order(words: Sequence[Word]) -> list[Word]:
    """The same words with times that never go backwards.

    A word that breaks the order is the wrong one, not the many after it: it goes between its
    neighbours, which keep their times.
    """
    right = _rising([word.start for word in words])
    limits = []  # for each word, the start of the next right one, itself included
    limit = math.inf
    for index in reversed(range(len(words))):
        limit = words[index].start if index in right else limit
        limits.append(limit)
    limits.reverse()
    ordered: list[Word] = []
    for index, word in enumerate(words):
        start = word.start
        if index not in right:
            earliest = ordered[-1].end if ordered else start
            start = min(max(start, earliest), limits[index])
        _append(ordered, Word(start, start + max(0.0, word.end - word.start), word.text))
    return ordered


def _rising(starts: Sequence[float]) -> set[int]:
    """The places of the longest run of starts that never falls; of equal ones, the tightest.

    A Fenwick tree over the sorted starts holds the best run that ends at or before each.
    """
    ranks = {start: rank for rank, start in enumerate(sorted(set(starts)), 1)}
    # A run: its length, its first start, and the place of its last word.
    tree = [(0, -math.inf, -1)] * (len(ranks) + 1)
    previous: list[int] = []
    best, best_run = (0, -math.inf), -1
    for index, start in enumerate(starts):
        length, first, place = 0, start, -1
        rank = ranks[start]
        while rank:
            length, first, place = max((length, first, place), tree[rank])
            rank &= rank - 1
        previous.append(place)
        run = (length + 1, first, index)
        rank = ranks[start]
        while rank < len(tree):
            tree[rank] = max(tree[rank], run)
            rank += rank & -rank
        if (length + 1, first - start) > best:
            best, best_run = (length + 1, first - start), index
    places = set()
    while best_run >= 0:
        places.add(best_run)
        best_run = previous[best_run]
    return places


def _seam(before: Sequence[Word], after: Sequence[Word], start: float) -> tuple[int, int]:
    """How many words to keep of `before`, and to skip of `after`, whose Chunk begins at start."""
    middle = start + OVERLAP_SECONDS / 2
    shared = _shared(before, after, start)
    if shared:
        _, _, keep, skip = min(
            (not in_run, abs(before[i].start - middle), i, j) for i, j, in_run in shared
        )
        return keep, skip
    end = start + OVERLAP_SECONDS
    if not any(w.start >= start and _plain(w.text) for w in before) or not any(
        w.start < end and _plain(w.text) for w in after
    ):
        keep, skip = len(before), 0
    else:
        keep = sum(word.start < middle for word in before)
        skip = sum(word.end <= middle for word in after)
        # Two versions of a word on either side of the middle: neither would be taken.
        if (
            keep < len(before)
            and skip
            and before[keep].start - after[skip - 1].start <= SAME_WORD_SECONDS
            and not _meets(before[keep], after[skip:])
            and not _meets(after[skip - 1], before[:keep])
        ):
            return keep + 1, skip
    # One word that both have at the Seam is taken only once.
    if keep and skip < len(after):
        last, first = before[keep - 1], after[skip]
        if (
            first.start - last.start <= SAME_WORD_SECONDS
            and (first.start + first.end) / 2 < last.end
        ):
            skip += 1
    return keep, skip


def _meets(word: Word, others: Sequence[Word]) -> bool:
    """Whether a word of the other Chunk sounds at the same time."""
    return any(other.start < word.end and word.start < other.end for other in others)


class _Heard(NamedTuple):
    """A word of an overlap: its place in its Chunk's words, and its text to compare."""

    index: int
    text: str
    start: float


def _shared(
    before: Sequence[Word], after: Sequence[Word], start: float
) -> list[tuple[int, int, bool]]:
    """The words both Chunks heard in their overlap: index in each, and whether in a run."""
    # A little wider than the overlap, because a model's times may be slightly off.
    low, high = start - SAME_WORD_SECONDS, start + OVERLAP_SECONDS + SAME_WORD_SECONDS
    ours, theirs = (
        [_Heard(i, _plain(w.text), w.start) for i, w in enumerate(words) if low <= w.start <= high]
        for words in (before, after)
    )
    # A dash on its own is no word, so it neither matches nor breaks a run.
    ours, theirs = ([word for word in words if word.text] for words in (ours, theirs))
    pairs = _nearest_pairs(ours, theirs)
    plain = _aligned(ours, theirs, [w.text for w in ours], [w.text for w in theirs])
    # In repeats ("да-да-да") the order alone may be one word off where a Chunk's edge cut them,
    # and the times alone where the Chunks disagree on them. Only the latter leaves words
    # unpaired between pairs, so then the order is right.
    if len(plain) > len(pairs) and _unpaired(plain) < _unpaired(pairs):
        pairs = plain
    known = set(pairs)
    return [
        (ours[a].index, theirs[b].index, bool({(a - 1, b - 1), (a + 1, b + 1)} & known))
        for a, b in pairs
    ]


def _nearest_pairs(ours: Sequence[_Heard], theirs: Sequence[_Heard]) -> list[tuple[int, int]]:
    """Pairs of equal words of which each is the nearest in time to the other."""

    def nearest(word: _Heard, others: Sequence[_Heard]) -> int:
        gaps = [(abs(w.start - word.start), n) for n, w in enumerate(others) if w.text == word.text]
        return min(gaps, default=(0.0, -1))[1]

    partners = [nearest(word, ours) for word in theirs]
    chosen = [nearest(word, theirs) for word in ours]
    # A paired word gets one name in both sequences, any other a name the other lacks.
    return _aligned(
        ours,
        theirs,
        [a if b >= 0 and partners[b] == a else -1 for a, b in enumerate(chosen)],
        [a if a >= 0 and chosen[a] == b else -2 for b, a in enumerate(partners)],
    )


def _aligned(
    ours: Sequence[_Heard], theirs: Sequence[_Heard], names: Sequence, other_names: Sequence
) -> list[tuple[int, int]]:
    """Positions of words with equal names, in one order and close enough in time."""
    blocks = SequenceMatcher(None, names, other_names, autojunk=False).get_matching_blocks()
    pairs = [(block.a + n, block.b + n) for block in blocks for n in range(block.size)]
    return [
        (a, b)
        for a, b in pairs
        # Rounded to milliseconds, so float noise can't move the limit.
        if round(abs(ours[a].start - theirs[b].start), 3) <= SAME_WORD_SECONDS
    ]


def _unpaired(pairs: Sequence[tuple[int, int]]) -> int:
    """How many words of both Chunks have no partner between the first pair and the last."""
    if not pairs:
        return 0
    (a, b), (last_a, last_b) = pairs[0], pairs[-1]
    return (last_a - a + 1) + (last_b - b + 1) - 2 * len(pairs)


def _plain(text: str) -> str:
    """A word without what two answers may write differently: case, punctuation and ё."""
    text = unicodedata.normalize("NFC", text.lower()).replace("ё", "е")
    # Marks stay: vowel signs tell words apart in Hindi, Thai and others.
    return "".join(char for char in text if unicodedata.category(char)[0] in "LMN")


def segments(words: Sequence[Word]) -> tuple[Segment, ...]:
    """Lines of readable length: split after a sentence, at a pause, and before 15 seconds."""
    built: list[list[Word]] = []
    for word in words:
        line = built[-1] if built else None
        if (
            line is None
            or line[-1].text.rstrip(f"{_CLOSING} ").endswith(_SENTENCE_END)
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
    # No filter to keep silence before a late track or in a gap: aresample can, but it cuts
    # speech where timestamps jump back and adds false silence where the format changes.
    command += ["-ac", "1", "-ar", "16000", "-b:a", "64k"]
    command += ["-reservoir", "0", "-write_xing", "0", "-id3v2_version", "0", str(target)]
    done = run_ffmpeg(command, check=False, capture_output=True)
    if done.returncode != 0:
        lines = done.stderr.decode(errors="replace").strip().splitlines()
        why = lines[-1] if lines else f"exit code {done.returncode}"
        raise CloudError(f"ffmpeg couldn't read the audio of {audio.name}: {why}")
    if not target.stat().st_size:
        raise CloudError(f"{audio.name} has no audio to transcribe: it holds no sound at all.")


def _send(
    chunk: bytes,
    model: str,
    language: str | None,
    key: str,
    *,
    costs: list[float | None],
    unanswered: list[CloudError],
    say: Callable[[str], None],
) -> dict:
    """The answer to one Chunk, retried while the failure may pass.

    The cost of a failed try that was paid for goes into `costs`, but that of the last one stays
    with the error raised. Every try that got no answer goes into `unanswered`.
    """
    retries = 0
    while True:
        try:
            return _request(chunk, model, language, key)
        except CloudError as error:
            if error.unanswered:
                unanswered.append(error)
            if not error.retryable:
                raise
            why = str(error).rstrip(".")
            if retries == len(RETRY_PAUSES):
                error.args = (f"{why}; gave up after {retries} retries",)
                raise
            if error.paid:
                costs.append(error.cost)
                if error.cost is not None:
                    why = f"{why}; that try cost ${error.cost:.4f}"
            pause = RETRY_PAUSES[retries] if error.retry_after is None else error.retry_after
            retries += 1
            say(f"{why}; trying again in {pause:g} s (retry {retries} of {len(RETRY_PAUSES)})")
            sleep(pause)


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
    request = _Watched(
        URL,
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        status, headers, received = _within(
            REQUEST_SECONDS, lambda: _exchange(request), request.connections
        )
    except (OSError, HTTPException) as error:
        reason = getattr(error, "reason", None) or str(error) or type(error).__name__
        failure = CloudError(f"Can't reach OpenRouter: {_clean(str(reason), key, audio)}")
        failure.retryable = True
        # urllib wraps what fails while connecting or sending, so the rest was sent whole.
        failure.unanswered = not isinstance(error, URLError)
        raise failure from None
    if status is not None:
        body = _parsed(received)
        said = f"answered {status}{_message(body, key, audio)}"
        raise _failure(said, status, body, headers)
    try:
        answer = json.loads(received)
    except ValueError:
        raise CloudError("OpenRouter sent an answer that isn't JSON.") from None
    if not isinstance(answer, dict):
        raise CloudError("OpenRouter sent an answer that isn't a JSON object.")
    if answer.get("error") is not None:
        code = _code(answer["error"])
        said = f"sent an error{'' if code is None else f' {code}'}{_message(answer, key, audio)}"
        raise _failure(said, code, answer, headers)
    return answer


def _exchange(request: _Watched) -> tuple[int | None, Message | None, bytes]:
    """Send request: the status if it is an HTTP error, the headers and the body."""
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return None, getattr(response, "headers", None), response.read()
    except HTTPError as error:
        with error:
            try:
                body = error.read()
            except (OSError, HTTPException):
                body = b""  # the status says enough
        return error.code, error.headers, body
    finally:
        request.connections.close()


def _within(seconds: float, call: Callable[[], _T], connections: _Connections) -> _T:
    """What call returns, or a TimeoutError when it takes longer than seconds.

    The call gets a thread of its own, because nothing else ends a read that keeps getting
    bytes: a signal reaches only the main thread. A call that is too slow has its connections
    shut down, which ends its read. A name lookup or a connect can't be ended that way: such a
    thread is left behind, and what it connects later is shut down at once.
    """
    returned: list[_T] = []
    raised: list[BaseException] = []

    def work() -> None:
        try:
            returned.append(call())
        except BaseException as error:  # noqa: BLE001 - raised again in the caller's thread
            raised.append(error)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        connections.cut()
        raise TimeoutError(f"no whole answer within {seconds:g} seconds")
    if raised:
        raise raised[0]
    return returned[0]


def _code(error: object) -> int | None:
    """The HTTP status that an error of an answer with status 200 stands for, if it has one."""
    code = str(error.get("code")) if isinstance(error, dict) else ""
    return int(code) if re.fullmatch("[1-5][0-9][0-9]", code) else None


def _failure(said: str, status: int | None, body: dict, headers: Message | None) -> CloudError:
    """The error for what OpenRouter `said`, with its status read as an HTTP status."""
    if status == 402:
        failure = CloudError(
            "The OpenRouter credit has run out or is too low. "
            f"Add credit at {CREDITS_URL}. OpenRouter {said}"
        )
    else:
        failure = CloudError(f"OpenRouter {said}")
    failure.retryable = _retryable(status)
    failure.retry_after = _retry_after(headers)
    failure.cost = _cost(body)
    failure.paid = failure.cost is not None
    return failure


def _retryable(status: object) -> bool:
    """Whether an HTTP status says to try again: a timeout, a rate limit or a server's fault."""
    return isinstance(status, int) and (status in (408, 429) or 500 <= status < 600)


def _retry_after(headers: Message | None) -> float | None:
    """The pause a Retry-After header asks for, in seconds or until a date; None for nonsense."""
    value = str((headers or {}).get("Retry-After") or "").strip()
    try:
        seconds = float(value)
    except ValueError:
        try:
            date = parsedate_to_datetime(value)
        except (ValueError, TypeError, OverflowError):
            return None
        # A date without a zone is in UTC, as HTTP has it.
        seconds = date.replace(tzinfo=date.tzinfo or UTC).timestamp() - now()
    if math.isnan(seconds):
        return None
    return min(max(seconds, 0.0), LONGEST_PAUSE_SECONDS)


def _parsed(body: bytes) -> dict:
    """The JSON object of an error body, or an empty one."""
    try:
        parsed = json.loads(body)
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _message(body: dict, key: str, audio: str) -> str:
    """`: <error.message>` of an error body, and nothing else of it (it may name the account)."""
    try:
        message = body["error"]["message"]
    except (LookupError, TypeError):
        return ""
    return f": {_clean(str(message), key, audio)}"


def _clean(text: str, key: str, audio: str) -> str:
    """Text from outside, fit to show: without the key or the audio, and not endless."""
    text = _BASE64.sub("...", text.replace(key, "***").replace(audio, "..."))
    text = " ".join(text.split())  # a message is one line
    return text if len(text) <= MESSAGE_LENGTH else f"{text[:MESSAGE_LENGTH]}..."


def _cost(answer: dict) -> float | None:
    usage = answer.get("usage")
    cost = usage.get("cost") if isinstance(usage, dict) else None
    return float(cost) if isinstance(cost, int | float) and math.isfinite(cost) else None


def _letters(text: str) -> list[tuple[str, int]]:
    """The letters and digits of text, each with the place of its character."""
    return [
        (letter, place)
        for place, char in enumerate(text)
        for letter in char.casefold()
        if letter.isalnum()
    ]


def _as_written(text: str, raw: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """The words spelled as in the answer's text, which may alone have the punctuation.

    A word starts with a space where the text has one, as Whisper's words do. Where the letters
    of the text and of the words differ, the words stay as they are.
    """
    text = unicodedata.normalize("NFC", " ".join(text.split()))
    letters = _letters(text)
    spoken: list[tuple[list[tuple[str, int]], dict]] = []
    for word, times in raw:
        if own := _letters(unicodedata.normalize("NFC", word)):
            spoken.append((own, times))
        elif spoken and word.strip():  # a mark of its own: the text places it
            before, held = spoken[-1]
            spoken[-1] = (before, {**held, "end": _end_with_mark(held["end"], times["end"])})
    if not spoken or [c for c, _ in letters] != [c for word, _ in spoken for c, _ in word]:
        return raw
    written, start, done = [], 0, 0
    for word, times in spoken:
        done += len(word)
        if done == len(letters):
            end = len(text)
        else:
            last, following = letters[done - 1][1], letters[done][1]
            end = last + 1 + _break(text[last + 1 : following])
        written.append((text[start:end], times))
        start = end
    # Even in a text without spaces, so that _words knows its pieces from its words.
    written[0] = (f" {written[0][0].lstrip()}", written[0][1])
    return written


def _end_with_mark(end: float, mark_end: float) -> float:
    """When a word ends with a mark of its own after it, whose time must not hide a pause."""
    return max(end, mark_end) if mark_end - end < PAUSE_SECONDS else end


def _joined(last: Word, piece: Word) -> Word | None:
    """The two as one word, or None where a line may have to end between them."""
    if not any(char.isalnum() for char in piece.text):
        return Word(last.start, _end_with_mark(last.end, piece.end), last.text + piece.text)
    before, after = last.text[-1], piece.text[0]
    unspaced = _UNSPACED.match(before) or _UNSPACED.match(after)
    # In "real" + "ity" or "Кто" + "-то" a pause is a wrong time, not the end of a line.
    may_part = unspaced or (after.isalnum() and not before.isalnum())
    if may_part and round(piece.start - last.end, 3) >= PAUSE_SECONDS:
        return None
    if unspaced and last.text.rstrip(_CLOSING).endswith(_SENTENCE_END):
        return None
    if round(piece.end - last.start, 3) > SEGMENT_SECONDS:
        return None
    return Word(last.start, max(last.end, piece.end), last.text + piece.text)


def _break(between: str) -> int:
    """Where the next word begins in what stands between the letters of two words."""
    if ended := re.search(
        rf"[{re.escape(''.join(_SENTENCE_END))}]\S*(\s+[»”’)\]]+)?(?=\s)", between
    ):
        return ended.end()
    if spaces := list(re.finditer(r"\s+", between)):
        return spaces[-1].start()
    if opening := re.search(r"[(\[{«„“‘（「『【《〈]", between):
        return opening.start()
    return len(between)


def _words(answer: dict, model: str) -> list[Word]:
    """The words of an answer. Silence has none; text without word times is an error.

    Whisper starts a new word with a space and may return one word in pieces (" Кто", "-то"),
    so in an answer that marks words that way, a piece without the space joins the one before.
    """
    words: list[Word] = []
    try:
        said = _TAG.sub(" ", str(answer.get("text") or ""))
        raw = [(_TAG.sub("", w["word"]), w) for w in answer.get("words") or []]
        raw = _as_written(said, raw)
        marked = any(text.startswith(" ") for text, _ in raw)
        boundary = False
        for text, times in raw:
            piece = " ".join(text.split())
            boundary = boundary or text.startswith(" ")
            if not piece:
                continue
            word = Word(float(times["start"]), float(times["end"]), piece)
            if not (math.isfinite(word.start) and math.isfinite(word.end)):
                raise ValueError("a time that is no number")
            # Unspaced scripts read the same either way, and stay apart so a line can end.
            piece_of_last = (
                marked and words and not boundary and not _unspaced(words[-1].text, piece)
            )
            if piece_of_last and (together := _joined(words[-1], word)):
                words[-1] = together
            else:
                words.append(word)
            boundary = False
        complete = bool(words) or not said.strip()
    except (LookupError, TypeError, ValueError, AttributeError):
        complete = False
    if not complete:
        raise CloudError(
            f"{model} returned no word times, which a Transcript needs; pick another model."
        )
    return words
