import copy
import json
import os
from pathlib import Path
from typing import ClassVar

import pytest
from yt_dlp.utils import DownloadError

from media_transcribe import sources

FIXTURES = Path(__file__).parent / "fixtures"
YOUTUBE_URL = "https://www.youtube.com/watch?v=nBVuemyrMgE"
FEED_URL = "https://feeds.npr.org/510318/podcast.xml"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture
def ytdlp(monkeypatch):
    """Fake yt-dlp: returns `result` (copied per call), records options, writes source.m4a."""

    class Fake:
        result: ClassVar[dict] = {}
        error: ClassVar[Exception | None] = None
        built: ClassVar[list[dict]] = []
        partial: ClassVar[bool] = False

        def __init__(self, options):
            self.options = options
            Fake.built.append(options)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download):
            if Fake.error:
                raise Fake.error
            return copy.deepcopy(Fake.result)

        def download(self, urls):
            template = self.options["outtmpl"]["default"]
            finished = Path(template.replace("%(ext)s", "m4a"))
            finished.write_bytes(b"x")
            if Fake.partial:
                # Newer than the finished file, so only skipping .part keeps it out.
                part = Path(template.replace("%(ext)s", "m4a.part"))
                part.write_bytes(b"x")
                later = finished.stat().st_mtime + 60
                os.utime(part, (later, later))

    Fake.built = []
    Fake.error = None
    Fake.partial = False
    monkeypatch.setattr(sources, "YoutubeDL", Fake)
    return Fake


def test_youtube_video_is_named_after_its_title_and_id(tmp_path, ytdlp, capsys):
    ytdlp.result = load("youtube-video.json")
    media = sources.fetch(YOUTUBE_URL, tmp_path)
    folder = tmp_path / "Is-salt-the-most-important-ingredient-in-history-Carolyn-Beans-nBVuemyrMgE"
    assert media.title == "Is salt the most important ingredient in history? - Carolyn Beans"
    assert media.folder == folder
    assert media.path == folder / "source.m4a"
    assert "items" not in capsys.readouterr().err


def test_feed_item_is_named_after_the_episode(tmp_path, ytdlp, capsys):
    ytdlp.result = load("podcast-feed-item-2.json")
    media = sources.fetch(FEED_URL, tmp_path, item=2)
    assert media.title.startswith("FAA Tech Upgrade Update")
    assert media.title != "Up First from NPR"
    assert media.folder.name == (
        "FAA-Tech-Upgrade-Update-Trump-Asia-Agenda-Petition-To-Reinstate-Huang-At-Nvidia"
        "-e850ca68-c50"
    )
    assert "500 items; using item 2" in capsys.readouterr().err
    assert len(ytdlp.built) == 2
    assert all(options["playlist_items"] == "2" for options in ytdlp.built)


def test_boosty_single_video_is_titled_by_the_post(tmp_path, ytdlp):
    # The shape yt-dlp really returns: one video is not wrapped in a playlist.
    ytdlp.result = {"id": "b1", "title": "Video", "alt_title": "Созвон", "extractor_key": "Boosty"}
    media = sources.fetch("https://boosty.to/a/posts/b", tmp_path)
    assert media.title == "Созвон"
    assert not media.folder.name.startswith("Video")


def test_boosty_several_videos_are_titled_by_the_post(tmp_path, ytdlp):
    entry = {"id": "b1", "title": "Video", "alt_title": "Созвон", "extractor_key": "Boosty"}
    ytdlp.result = {"title": "Созвон", "entries": [entry]}
    media = sources.fetch("https://boosty.to/a/posts/b", tmp_path)
    assert media.title == "Созвон"
    assert not media.folder.name.startswith("Video")


def test_cyrillic_title_keeps_its_letters_in_the_folder_name(tmp_path, ytdlp):
    ytdlp.result = {"id": "abc/123", "title": "Созвон клуба: AI-Harness!"}
    media = sources.fetch("https://example.com/x", tmp_path)
    assert media.folder.name == "Созвон-клуба-AI-Harness-abc123"


def test_title_of_only_punctuation_leaves_the_id_alone(tmp_path, ytdlp):
    ytdlp.result = {"id": "abc", "title": "!!!"}
    assert sources.fetch("https://example.com/x", tmp_path).folder.name == "abc"


def test_local_file_of_only_punctuation_is_untitled(tmp_path):
    audio = tmp_path / "!!!.m4a"
    audio.write_bytes(b"x")
    assert sources.fetch(str(audio), tmp_path / "out").folder.name == "untitled"


def test_long_title_is_cut_to_80_characters_before_the_id(tmp_path, ytdlp):
    ytdlp.result = {"id": "abc", "title": "я" * 200}
    assert sources.fetch("https://example.com/x", tmp_path).folder.name == "я" * 80 + "-abc"


def test_playlist_without_entries_is_a_source_error(tmp_path, ytdlp):
    ytdlp.result = {"title": "Feed", "entries": [None, None]}
    with pytest.raises(sources.SourceError):
        sources.fetch("https://example.com/feed", tmp_path)


def test_cookies_are_used_only_when_a_browser_is_given(tmp_path, ytdlp):
    ytdlp.result = {"id": "abc", "title": "Episode"}
    sources.fetch("https://example.com/x", tmp_path)
    assert len(ytdlp.built) == 2
    assert all("cookiesfrombrowser" not in options for options in ytdlp.built)
    ytdlp.built.clear()
    sources.fetch("https://example.com/x", tmp_path, browser="firefox")
    assert len(ytdlp.built) == 2
    assert all(options["cookiesfrombrowser"] == ("firefox",) for options in ytdlp.built)


def test_local_file_is_used_without_downloading(tmp_path, ytdlp):
    audio = tmp_path / "my call.m4a"
    audio.write_bytes(b"x")
    media = sources.fetch(str(audio), tmp_path / "out")
    assert media.path == audio.resolve()
    assert media.title == "my call"
    assert media.folder == tmp_path / "out" / "my-call"
    assert ytdlp.built == []


def test_what_is_neither_file_nor_url_is_rejected(tmp_path):
    with pytest.raises(sources.SourceError, match="Not an existing file"):
        sources.fetch("no-such-file.mp3", tmp_path)


def test_paid_content_error_suggests_browser_only_when_none_was_given(tmp_path, ytdlp):
    ytdlp.error = DownloadError("ERROR: This post requires a subscription. Use --cookies")
    with pytest.raises(sources.SourceError, match="--browser firefox"):
        sources.fetch("https://boosty.to/a/posts/b", tmp_path)
    with pytest.raises(sources.SourceError) as caught:
        sources.fetch("https://boosty.to/a/posts/b", tmp_path, browser="firefox")
    assert "--browser" not in str(caught.value)
    assert not str(caught.value).startswith("ERROR")


def test_feed_title_is_the_entry_title(tmp_path, ytdlp):
    ytdlp.result = load("podcast-feed-item-2.json")
    media = sources.fetch(FEED_URL, tmp_path, item=2)
    assert media.title == ytdlp.result["entries"][0]["title"]


def test_playlist_skips_none_entries(tmp_path, ytdlp):
    ytdlp.result = {"title": "Feed", "entries": [None, {"id": "abc", "title": "Episode"}]}
    assert sources.fetch("https://example.com/feed", tmp_path).folder.name == "Episode-abc"


def test_slug_drops_trailing_dash_at_cut(tmp_path, ytdlp):
    ytdlp.result = {"id": "abc", "title": "a" * 79 + " b"}
    assert sources.fetch("https://example.com/x", tmp_path).folder.name == "a" * 79 + "-abc"


def test_id_is_cleaned_before_it_is_cut(tmp_path, ytdlp):
    ytdlp.result = {"id": "ab/cd/ef/gh/ij/kl/mn", "title": "T"}
    assert sources.fetch("https://example.com/x", tmp_path).folder.name == "T-abcdefghijkl"


def test_playlists_are_not_followed(tmp_path, ytdlp):
    ytdlp.result = {"id": "abc", "title": "Episode"}
    sources.fetch("https://example.com/x", tmp_path)
    assert len(ytdlp.built) == 2
    assert all(options["noplaylist"] is True for options in ytdlp.built)


def test_partial_downloads_are_not_returned(tmp_path, ytdlp):
    ytdlp.result = {"id": "abc", "title": "Episode"}
    ytdlp.partial = True
    assert sources.fetch("https://example.com/x", tmp_path).path.name == "source.m4a"


def test_newest_downloaded_file_is_returned(tmp_path, ytdlp):
    ytdlp.result = {"id": "abc", "title": "Episode"}
    old = tmp_path / "Episode-abc" / "source.webm"
    old.parent.mkdir()
    old.write_bytes(b"x")
    os.utime(old, (1, 1))
    assert sources.fetch("https://example.com/x", tmp_path).path.name == "source.m4a"
