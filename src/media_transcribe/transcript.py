"""The Transcript value that Whisper produces, the Library stores and an Export writes."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Segment:
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Transcript:
    segments: tuple[Segment, ...]
    language: str
    model: str


@dataclass(frozen=True)
class Stored:
    """A Transcript as the Library holds it, with what it knows about where it came from."""

    key: str
    source: str  # the Source as the user passed it
    title: str
    duration: float
    created_at: str
    transcript: Transcript
