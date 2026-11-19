"""Command line entry point. The Transcript path goes to stdout, everything else to stderr."""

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


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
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
        )
    except UserError as error:
        print(error, file=sys.stderr)
        return 1
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
