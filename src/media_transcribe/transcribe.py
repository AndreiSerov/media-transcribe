"""Run Whisper locally and return the Transcript as a value."""

import contextlib
import platform
import sys
import types
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Self

from media_transcribe.errors import UserError
from media_transcribe.transcript import Segment, Transcript

MODELS = {
    "tiny": "mlx-community/whisper-tiny",
    "turbo": "mlx-community/whisper-large-v3-turbo",
    "large-v3": "mlx-community/whisper-large-v3-mlx",
}


class TranscribeError(UserError):
    """Whisper could not run in this process."""


class NoLocalModelError(TranscribeError):
    """This machine has no local models; the message offers a Cloud model."""

    marker = "no_local_model"


def on_apple_silicon() -> bool:
    """The only machine with the local models. Tests replace this to play either machine."""
    return sys.platform == "darwin" and platform.machine() == "arm64"


def require_local_model(model: str) -> None:
    """Fail where this machine can't run the local model, before anything is downloaded."""
    if not on_apple_silicon():
        raise NoLocalModelError(
            f"The local model {model} needs a Mac with Apple Silicon. "
            "Pass -m openrouter to transcribe in the cloud, which uploads the audio."
        )


def run(
    audio: Path,
    *,
    model: str,
    language: str | None,
    progress: Callable[[float], None] | None = None,
) -> Transcript:
    """Transcribe audio and return the Transcript. Nothing is written.

    progress gets the fraction of the audio done, as Whisper moves through it.
    """
    try:
        # Imported here because mlx-whisper takes seconds to load and --help should not wait.
        import mlx_whisper
    except ImportError as error:
        if "No Metal device" not in str(error):
            raise
        raise TranscribeError(
            "Whisper needs the Metal GPU, which this process can't reach. "
            "Run the media-transcribe MCP server outside the sandbox: Codex does that only "
            "for a trusted project, so trust this one (see the README)."
        ) from error

    # mlx-whisper prints the detected language to stdout, which is reserved for the Export path.
    with contextlib.redirect_stdout(sys.stderr), _quiet_bars(progress):
        result = mlx_whisper.transcribe(
            str(audio),
            path_or_hf_repo=MODELS[model],
            language=language,
            # Without earlier text as a prompt, one misheard phrase cannot repeat in a loop.
            condition_on_previous_text=False,
            verbose=False,
        )
    segments = tuple(Segment(s["start"], s["end"], s["text"]) for s in result["segments"])
    return Transcript(segments, result["language"], model)


def _forwarding_tqdm(progress: Callable[[float], None] | None) -> type:
    """A stand-in for tqdm.tqdm that draws nothing and reports frames done over total."""

    class _ForwardingTqdm:
        def __init__(self, *args: object, total: int | None = None, **kwargs: object) -> None:
            self.total = total
            self.done = 0

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def update(self, n: int = 1) -> None:
            self.done += n
            if progress is not None and self.total:
                progress(min(self.done / self.total, 1.0))

        def close(self) -> None:
            return None

    return _ForwardingTqdm


@contextlib.contextmanager
def _quiet_bars(progress: Callable[[float], None] | None) -> Iterator[None]:
    """Hide Whisper's and Hugging Face's own bars, and send Whisper's to progress.

    mlx-whisper has no progress option: its module calls `tqdm.tqdm(total=frames)` and
    `pbar.update(n)`, so the `tqdm` name in that module is swapped for the run. A test checks
    that the hook point still exists. Hugging Face bars go off through its documented switch.

    The swap changes a module attribute, so it isn't thread-safe. That is fine: a Run is
    serialised by the Run lock and the MCP server runs each Run in its own child process.
    """
    try:
        from huggingface_hub import utils as hf
    except ImportError:
        # Installed only on Apple Silicon, and without it there is no bar of its to hide.
        hf = None

    module = sys.modules.get("mlx_whisper.transcribe")
    original = getattr(module, "tqdm", None)
    hf_were_off = hf is None or hf.are_progress_bars_disabled()
    if hf is not None:
        hf.disable_progress_bars()
    if module is not None:
        module.tqdm = types.SimpleNamespace(tqdm=_forwarding_tqdm(progress))
    try:
        yield
    finally:
        if module is not None:
            module.tqdm = original
        if not hf_were_off:
            hf.enable_progress_bars()
