"""MCP server: lets an agent in a sandbox run a Transcript where Metal is available.

Stdout carries the protocol, so nothing in this process may print there.
"""

from pathlib import Path

import anyio
import anyio.to_thread
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from media_transcribe import pipeline, transcribe
from media_transcribe.errors import UserError

server = MCPServer("media-transcribe")
# One run at a time: they share the GPU, and a retried call must not start a second run.
_one_run = anyio.CapacityLimiter(1)


@server.tool(
    name="transcribe",
    description=(
        "Transcribe a Source, a URL (YouTube, Boosty, podcast, RSS feed) or a local media "
        "path, with Whisper on this Mac and return the absolute path of transcript.txt, with "
        "transcript.json beside it. A run takes minutes. Runs queue and go one at a time, and "
        "a retry does not stop an earlier run. The files land in `out`, which defaults to a "
        "`transcripts` folder in the MCP server's working folder; pass an absolute `out` "
        "inside your workspace if you need to read the files there."
    ),
)
async def transcribe_source(
    source: str,
    model: str = "turbo",
    language: str | None = None,
    item: int = 1,
    browser: str | None = None,
    out: str | None = None,
) -> str:
    if model not in transcribe.MODELS:
        raise ToolError(f"Unknown model {model!r}; choose one of {', '.join(transcribe.MODELS)}")
    folder = Path(out) if out else Path("transcripts")

    def work() -> Path:
        return pipeline.run(
            source, folder, model=model, language=language, browser=browser, item=item
        )

    try:
        path = await anyio.to_thread.run_sync(work, limiter=_one_run)
    except UserError as error:
        raise ToolError(str(error)) from error
    return str(path.resolve())


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
