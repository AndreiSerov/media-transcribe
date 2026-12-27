"""Command line entry point. The Export path goes to stdout, everything else to stderr."""

import argparse
import sys
from datetime import datetime
from pathlib import Path

from media_transcribe import export, pipeline
from media_transcribe.errors import UserError


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="media-transcribe",
        description="Transcribe a Boosty post, YouTube video, podcast episode or local file.",
        epilog=(
            "other commands (each has --help; a Source with such a name is passed as ./name):\n"
            "  media-transcribe export <Source or Source key>   write an Export without a Run\n"
            "  media-transcribe list                            list the stored Transcripts\n"
            "  media-transcribe import <folder>                 move old Transcript folders in"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("source", help="URL (including a podcast RSS feed) or local file")
    parser.add_argument("-o", "--out", type=Path, default=Path("transcripts"), help="Export folder")
    parser.add_argument("--json", action="store_true", help="also write the segments as .json")
    parser.add_argument(
        "--force", action="store_true", help="transcribe again even if a Transcript is stored"
    )
    parser.add_argument(
        "-m", "--model", type=_model, default="turbo", help=f"default turbo: {pipeline.MODEL_FORMS}"
    )
    parser.add_argument(
        "-l",
        "--language",
        help="language code such as ru; detected if omitted. With -m openrouter, "
        "give it for speech outside the 25 languages the README names, such as zh",
    )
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


def _model(name: str) -> str:
    try:
        return pipeline.check_model(name)
    except UserError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


class Bar:
    """One progress line per stage on stderr, redrawn in place and ended at 100%.

    A stage that has only started (fraction None) draws nothing, so the status line the
    pipeline prints next comes first and the bar follows it. A finished stage ignores later
    events, and an unchanged line is not drawn again.
    """

    WIDTH = 24

    def __init__(self) -> None:
        self.open = False
        self._finished: set[str] = set()
        self._last = ""

    def __call__(self, stage: str, fraction: float | None) -> None:
        if fraction is None or stage in self._finished:
            return
        filled = int(fraction * self.WIDTH)
        bar = "#" * filled + "-" * (self.WIDTH - filled)
        line = f"{stage} [{bar}] {int(fraction * 100):3d}%"
        done = fraction >= 1.0
        if line != self._last:
            print(f"\r{line}", end="\n" if done else "", file=sys.stderr, flush=True)
            self._last = line
        self.open = not done
        if done:
            self._finished.add(stage)

    def close(self) -> None:
        """End an unfinished line, so a message that follows starts on its own line."""
        if self.open:
            print(file=sys.stderr)
            self.open = False


def _parse_export(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="media-transcribe export",
        description="Write the Export of a stored Transcript, without a Run.",
    )
    parser.add_argument("target", help="a Source (URL or file) or a Source key")
    parser.add_argument("-o", "--out", type=Path, default=Path("transcripts"), help="Export folder")
    parser.add_argument("--json", action="store_true", help="also write the segments as .json")
    parser.add_argument("-m", "--model", type=_model, help="export this model's Transcript")
    parser.add_argument("--browser", help="browser whose cookies resolve a paid Source")
    parser.add_argument("--item", type=int, default=1, help="which item of a post or feed")
    return parser.parse_args(argv)


def _export(argv: list[str]) -> int:
    args = _parse_export(argv)
    print(
        pipeline.export_stored(
            args.target,
            args.out,
            model=args.model,
            browser=args.browser,
            item=args.item,
            with_json=args.json,
        )
    )
    return 0


def _list(argv: list[str]) -> int:
    argparse.ArgumentParser(
        prog="media-transcribe list", description="List the Transcripts in the Library."
    ).parse_args(argv)
    for stored in pipeline.list_transcripts():
        fields = (
            stored.key,
            stored.title,
            datetime.fromisoformat(stored.created_at).astimezone().date().isoformat(),
            export.stamp(stored.duration),
            stored.transcript.model,
        )
        print("\t".join(field.replace("\t", " ").replace("\n", " ") for field in fields))
    return 0


def _import(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="media-transcribe import",
        description="Move old Transcript folders into the Library, leaving the folders in place.",
    )
    parser.add_argument("folder", type=Path, help="a folder of old Transcript folders")
    parser.add_argument(
        "--browser", help="read this browser's cookies to resolve paid Sources; off unless set"
    )
    args = parser.parse_args(argv)
    summary = pipeline.import_folder(args.folder, browser=args.browser)
    return 1 if summary.failed else 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        # A Source can't be named like a command (export, list, import); pass it as ./name.
        if argv and argv[0] == "export":
            return _export(argv[1:])
        if argv and argv[0] == "import":
            return _import(argv[1:])
        if argv and argv[0] == "list":
            return _list(argv[1:])
        return _run(argv)
    except UserError as error:
        print(error, file=sys.stderr)
        return 1


def _run(argv: list[str]) -> int:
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
    finally:
        bar.close()
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
