"""Command line entry point. The Export path goes to stdout, everything else to stderr."""

import argparse
import sys
from pathlib import Path

from media_transcribe import pipeline, transcribe
from media_transcribe.errors import UserError


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="media-transcribe",
        description="Transcribe a Boosty post, YouTube video, podcast episode or local file.",
    )
    parser.add_argument("source", help="URL (including a podcast RSS feed) or local file")
    parser.add_argument("-o", "--out", type=Path, default=Path("transcripts"), help="Export folder")
    parser.add_argument("--json", action="store_true", help="also write the segments as .json")
    parser.add_argument(
        "--force", action="store_true", help="run Whisper again even if a Transcript is stored"
    )
    parser.add_argument("-m", "--model", choices=transcribe.MODELS, default="turbo")
    parser.add_argument("-l", "--language", help="language code such as ru; detected if omitted")
    parser.add_argument(
        "--browser",
        help="read this browser's cookies for paid content, e.g. firefox; off unless set",
    )
    parser.add_argument(
        "--item",
        type=int,
        default=1,
        help="which item of a multi-video post or feed; feeds usually list the newest first",
    )
    return parser.parse_args(argv)


class Bar:
    """One progress line on stderr, redrawn in place. Each stage ends its line at 100%."""

    WIDTH = 24

    def __init__(self) -> None:
        self.open = False

    def __call__(self, stage: str, fraction: float | None) -> None:
        if fraction is None:
            line = f"{stage} ..."
        else:
            filled = int(fraction * self.WIDTH)
            bar = "#" * filled + "-" * (self.WIDTH - filled)
            line = f"{stage} [{bar}] {int(fraction * 100):3d}%"
        # A stage that has only started gets its own line, so messages that follow don't land on it.
        finished = fraction is None or fraction == 1.0
        print(f"\r{line}", end="\n" if finished else "", file=sys.stderr, flush=True)
        self.open = not finished

    def close(self) -> None:
        """End an unfinished line, so a message that follows starts on its own line."""
        if self.open:
            print(file=sys.stderr)
            self.open = False


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    bar = Bar()
    try:
        path = pipeline.run(
            args.source,
            args.out,
            model=args.model,
            language=args.language,
            browser=args.browser,
            item=args.item,
            with_json=args.json,
            force=args.force,
            progress=bar,
        )
    except UserError as error:
        bar.close()
        print(error, file=sys.stderr)
        return 1
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
