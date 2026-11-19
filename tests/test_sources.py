import hashlib
import os
from types import SimpleNamespace

import pytest
from support import load
from yt_dlp.utils import DownloadError

from media_transcribe import sources

YOUTUBE_URL = "https://www.youtube.com/watch?v=nBVuemyrMgE"
FEED_URL = "https://feeds.npr.org/510318/podcast.xml"


def fetch(source, out_root, browser=None, item=1):
    """Resolve then fetch, as the Pipeline does, into the Source's folder under out_root."""
    resolved = sources.resolve(source, browser, item)
    folder = out_root / resolved.slug
    media = sources.fetch(resolved, folder)
    return SimpleNamespace(path=media.path, title=media.title, folder=folder)


def test_resolving_a_url_asks_yt_dlp_for_metadata_only(ytdlp):
    ytdlp.result = load("youtube-video.json")
    resolved = sources.resolve(YOUTUBE_URL)
    assert resolved.key == "Youtube:nBVuemyrMgE:1"
    assert resolved.title == "Is salt the most important ingredient in history? - Carolyn Beans"
    assert ytdlp.extractions == [False]
    assert len(ytdlp.built) == 1
    assert "outtmpl" not in ytdlp.built[0]


def test_two_items_of_a_feed_have_different_keys(ytdlp):
    ytdlp.result = load("podcast-feed-item-2.json")
    second = sources.resolve(FEED_URL, item=2)
    entry = ytdlp.result["entries"][0]
    ytdlp.result["entries"][0] = {**entry, "id": "other-episode", "playlist_index": 3}
    third = sources.resolve(FEED_URL, item=3)
    assert second.key == "Generic:e850ca68-c500-40cc-9c14-8fdd29ed828c:2"
    assert third.key == "Generic:other-episode:3"


def test_a_single_video_keeps_item_one_whatever_item_was_asked(ytdlp):
    ytdlp.result = load("youtube-video.json")
    assert sources.resolve(YOUTUBE_URL, item=3).key == "Youtube:nBVuemyrMgE:1"


def test_the_key_uses_the_entrys_own_index_not_the_requested_item(ytdlp):
    ytdlp.result = load("podcast-feed-item-2.json")
    assert sources.resolve(FEED_URL, item=5).key.endswith(":2")


def test_fetch_downloads_the_resolved_entry_not_the_feed_again(tmp_path, ytdlp):
    ytdlp.result = load("podcast-feed-item-2.json")
    resolved = sources.resolve(FEED_URL, item=2)
    media = sources.fetch(resolved, tmp_path / "w")
    assert ytdlp.extractions == [False]
    assert [entry["id"] for entry in ytdlp.processed] == [ytdlp.result["entries"][0]["id"]]
    assert media.title == ytdlp.result["entries"][0]["title"]
    assert media.path == tmp_path / "w" / "source.m4a"


def test_an_unreadable_local_file_is_a_source_error(tmp_path):
    audio = tmp_path / "call.m4a"
    audio.write_bytes(b"x")
    audio.chmod(0)
    try:
        with pytest.raises(sources.SourceError, match="call.m4a"):
            sources.resolve(str(audio))
    finally:
        audio.chmod(0o600)


def test_an_entry_without_an_id_is_a_source_error(ytdlp):
    ytdlp.result = {"title": "No id"}
    with pytest.raises(sources.SourceError):
        sources.resolve("https://example.com/x")


def test_local_file_key_is_the_content_hash_with_a_file_prefix(tmp_path):
    first = tmp_path / "a" / "call.m4a"
    first.parent.mkdir()
    first.write_bytes(b"same bytes")
    renamed = tmp_path / "renamed.mp3"
    renamed.write_bytes(b"same bytes")
    edited = tmp_path / "edited.m4a"
    edited.write_bytes(b"other bytes")
    key = sources.resolve(str(first)).key
    assert key == "file:" + hashlib.sha256(b"same bytes").hexdigest()
    assert sources.resolve(str(renamed)).key == key
    assert sources.resolve(str(edited)).key != key


def test_fetching_a_local_file_returns_it_in_place(tmp_path):
    audio = tmp_path / "call.m4a"
    audio.write_bytes(b"x")
    work = tmp_path / "work"
    media = sources.fetch(sources.resolve(str(audio)), work)
    assert media.path == audio.resolve()
    assert audio.read_bytes() == b"x"
    assert not work.exists()


def test_youtube_video_is_named_after_its_title_and_id(tmp_path, ytdlp, capsys):
    ytdlp.result = load("youtube-video.json")
    media = fetch(YOUTUBE_URL, tmp_path)
    folder = tmp_path / "Is-salt-the-most-important-ingredient-in-history-Carolyn-Beans-nBVuemyrMgE"
    assert media.title == "Is salt the most important ingredient in history? - Carolyn Beans"
    assert media.folder == folder
    assert media.path == folder / "source.m4a"
    assert "items" not in capsys.readouterr().err


def test_feed_item_is_named_after_the_episode(tmp_path, ytdlp, capsys):
    ytdlp.result = load("podcast-feed-item-2.json")
    media = fetch(FEED_URL, tmp_path, item=2)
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
    media = fetch("https://boosty.to/a/posts/b", tmp_path)
    assert media.title == "Созвон"
    assert not media.folder.name.startswith("Video")


def test_boosty_several_videos_are_titled_by_the_post(tmp_path, ytdlp):
    entry = {"id": "b1", "title": "Video", "alt_title": "Созвон", "extractor_key": "Boosty"}
    ytdlp.result = {"title": "Созвон", "entries": [entry]}
    media = fetch("https://boosty.to/a/posts/b", tmp_path)
    assert media.title == "Созвон"
    assert not media.folder.name.startswith("Video")


def test_cyrillic_title_keeps_its_letters_in_the_folder_name(tmp_path, ytdlp):
    ytdlp.result = {"id": "abc/123", "title": "Созвон клуба: AI-Harness!"}
    media = fetch("https://example.com/x", tmp_path)
    assert media.folder.name == "Созвон-клуба-AI-Harness-abc123"


def test_title_of_only_punctuation_leaves_the_id_alone(tmp_path, ytdlp):
    ytdlp.result = {"id": "abc", "title": "!!!"}
    assert fetch("https://example.com/x", tmp_path).folder.name == "abc"


def test_local_file_of_only_punctuation_is_named_by_its_hash(tmp_path):
    audio = tmp_path / "!!!.m4a"
    audio.write_bytes(b"x")
    assert fetch(str(audio), tmp_path / "out").folder.name == "2d711642b726"


def test_long_title_is_cut_to_80_characters_before_the_id(tmp_path, ytdlp):
    ytdlp.result = {"id": "abc", "title": "я" * 200}
    assert fetch("https://example.com/x", tmp_path).folder.name == "я" * 80 + "-abc"


def test_playlist_without_entries_is_a_source_error(tmp_path, ytdlp):
    ytdlp.result = {"title": "Feed", "entries": [None, None]}
    with pytest.raises(sources.SourceError):
        fetch("https://example.com/feed", tmp_path)


def test_cookies_are_used_only_when_a_browser_is_given(tmp_path, ytdlp):
    ytdlp.result = {"id": "abc", "title": "Episode"}
    fetch("https://example.com/x", tmp_path)
    assert len(ytdlp.built) == 2
    assert all("cookiesfrombrowser" not in options for options in ytdlp.built)
    ytdlp.built.clear()
    fetch("https://example.com/x", tmp_path, browser="firefox")
    assert len(ytdlp.built) == 2
    assert all(options["cookiesfrombrowser"] == ("firefox",) for options in ytdlp.built)


def test_local_file_is_used_without_downloading(tmp_path, ytdlp):
    audio = tmp_path / "my call.m4a"
    audio.write_bytes(b"x")
    media = fetch(str(audio), tmp_path / "out")
    assert media.path == audio.resolve()
    assert media.title == "my call"
    assert media.folder == tmp_path / "out" / "my-call-2d711642b726"
    assert ytdlp.built == []


def test_what_is_neither_file_nor_url_is_rejected(tmp_path):
    with pytest.raises(sources.SourceError, match="Not an existing file"):
        fetch("no-such-file.mp3", tmp_path)


def test_paid_content_error_suggests_browser_only_when_none_was_given(tmp_path, ytdlp):
    ytdlp.error = DownloadError("ERROR: This post requires a subscription. Use --cookies")
    with pytest.raises(sources.SourceError, match="--browser firefox"):
        fetch("https://boosty.to/a/posts/b", tmp_path)
    with pytest.raises(sources.SourceError) as caught:
        fetch("https://boosty.to/a/posts/b", tmp_path, browser="firefox")
    assert "--browser" not in str(caught.value)
    assert not str(caught.value).startswith("ERROR")


def test_feed_title_is_the_entry_title(tmp_path, ytdlp):
    ytdlp.result = load("podcast-feed-item-2.json")
    media = fetch(FEED_URL, tmp_path, item=2)
    assert media.title == ytdlp.result["entries"][0]["title"]


def test_playlist_skips_none_entries(tmp_path, ytdlp):
    ytdlp.result = {"title": "Feed", "entries": [None, {"id": "abc", "title": "Episode"}]}
    assert fetch("https://example.com/feed", tmp_path).folder.name == "Episode-abc"


def test_slug_drops_trailing_dash_at_cut(tmp_path, ytdlp):
    ytdlp.result = {"id": "abc", "title": "a" * 79 + " b"}
    assert fetch("https://example.com/x", tmp_path).folder.name == "a" * 79 + "-abc"


def test_id_is_cleaned_before_it_is_cut(tmp_path, ytdlp):
    ytdlp.result = {"id": "ab/cd/ef/gh/ij/kl/mn", "title": "T"}
    assert fetch("https://example.com/x", tmp_path).folder.name == "T-abcdefghijkl"


def test_playlists_are_not_followed(tmp_path, ytdlp):
    ytdlp.result = {"id": "abc", "title": "Episode"}
    fetch("https://example.com/x", tmp_path)
    assert len(ytdlp.built) == 2
    assert all(options["noplaylist"] is True for options in ytdlp.built)


def test_partial_downloads_are_not_returned(tmp_path, ytdlp):
    ytdlp.result = {"id": "abc", "title": "Episode"}
    ytdlp.partial = True
    assert fetch("https://example.com/x", tmp_path).path.name == "source.m4a"


def test_newest_downloaded_file_is_returned(tmp_path, ytdlp):
    ytdlp.result = {"id": "abc", "title": "Episode"}
    old = tmp_path / "Episode-abc" / "source.webm"
    old.parent.mkdir()
    old.write_bytes(b"x")
    os.utime(old, (1, 1))
    assert fetch("https://example.com/x", tmp_path).path.name == "source.m4a"


def test_download_without_a_size_reports_none_once(tmp_path, ytdlp):
    ytdlp.result = load("youtube-video.json")
    ytdlp.progress = [{"status": "downloading", "downloaded_bytes": n} for n in (10, 20, 30)]
    seen = []
    resolved = sources.resolve("https://youtu.be/nBVuemyrMgE")
    sources.fetch(resolved, tmp_path / "w", seen.append)
    assert seen == [None]
