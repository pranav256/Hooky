"""Downloader cache parsing regressions; no network required."""
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from pivocut.core import downloader


@pytest.fixture(autouse=True)
def valid_video_stream(monkeypatch):
    monkeypatch.setattr(downloader, "get_stream_durations", lambda path: {"video": 3})


def test_parse_links_skips_both_done_markers(tmp_path: Path) -> None:
    links = tmp_path / "links.txt"
    links.write_text(
        "DONE https://example.test/old\n"
        "# DONE https://example.test/older\n"
        "https://example.test/new\n",
        encoding="utf-8",
    )

    entries = downloader.parse_links_file(links)

    assert [entry["url"] for entry in entries] == ["https://example.test/new"]


def test_auth_error_has_actionable_help() -> None:
    error = RuntimeError("Sign in to confirm you're not a bot; use --cookies-from-browser")
    assert downloader.is_youtube_auth_error(error)
    assert "YTDLP_COOKIES_FROM_BROWSER" in downloader._auth_failure(error).args[0]


def test_caption_sources_skip_full_analysis_proxy(tmp_path: Path, monkeypatch) -> None:
    video = tmp_path / "source.mp4"
    video.write_bytes(b"video")
    monkeypatch.setattr(downloader, "make_analysis_twin",
                        lambda path: (_ for _ in ()).throw(AssertionError("proxy")))
    videos = [{"path": video, "source_transcript": [{"start": 0, "end": 1,
                                                       "text": "hello"}]}]
    downloader._attach_analysis(videos)
    assert videos[0]["analysis"] is None


def test_cache_lookup_ignores_list_json(tmp_path: Path, monkeypatch) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    monkeypatch.setattr(downloader, "DOWNLOADS_DIR", downloads)

    # Transcript/tool files can be valid JSON lists and must not crash cache
    # lookup, even when they share the downloads directory.
    (downloads / "words.json").write_text(json.dumps([{"word": "hello"}]))
    assert downloader._already_downloaded("https://example.test/video") is None


def test_cache_lookup_rejects_lower_quality_cache(tmp_path: Path, monkeypatch) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    monkeypatch.setattr(downloader, "DOWNLOADS_DIR", downloads)
    video = downloads / "abc.mp4"
    video.write_bytes(b"video")
    (downloads / "abc.json").write_text(json.dumps({
        "url": "https://example.test/video",
        "file": str(video),
        "requested_height": 1080,
    }))

    assert downloader._already_downloaded(
        "https://example.test/video", min_requested_height=1440) is None
    assert downloader._already_downloaded(
        "https://example.test/video", min_requested_height=1080) == video


def test_cache_lookup_returns_matching_metadata(tmp_path: Path, monkeypatch) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    monkeypatch.setattr(downloader, "DOWNLOADS_DIR", downloads)
    video = downloads / "abc.mp4"
    video.write_bytes(b"video")
    (downloads / "abc.json").write_text(json.dumps({
        "url": "https://example.test/video",
        "file": str(video),
    }))

    assert downloader._already_downloaded("https://example.test/video") == video


@pytest.mark.parametrize("reported", ["missing", "empty", "null", "directory", "caption", "partial", "empty_video", "video"])
@pytest.mark.parametrize("has_video", [False, True])
@pytest.mark.parametrize("final_path", [False, True])
def test_download_resolves_only_complete_video_files(tmp_path, monkeypatch, reported, has_video, final_path):
    video_id = "fixture0001"
    video = tmp_path / f"{video_id}.mp4"
    if has_video:
        video.write_bytes(b"complete video")
    caption = tmp_path / f"{video_id}.en.vtt"
    caption.write_text("WEBVTT\n", encoding="utf-8")
    partial = tmp_path / f"{video_id}.mp4.part"
    partial.write_bytes(b"incomplete video")
    empty = tmp_path / f"{video_id}.webm"
    empty.touch()
    directory = tmp_path / f"{video_id}.mkv"
    directory.mkdir()
    paths = {"empty": "", "null": None, "directory": str(directory),
             "caption": str(caption), "partial": str(partial),
             "empty_video": str(empty), "video": str(video)}
    info = {"id": video_id, "title": "Fixture", "duration": 30,
            "webpage_url": "https://example.test/video"}
    full = {**info, "requested_downloads": [] if reported == "missing" else [{"filepath": paths[reported]}]}
    if final_path and has_video:
        final = tmp_path / "merged.mp4"
        final.write_bytes(b"complete merged video")
        full["filepath"] = str(final)
    ydl = MagicMock()
    ydl.__enter__.return_value = ydl
    ydl.extract_info.side_effect = [info, full]
    monkeypatch.setitem(sys.modules, "yt_dlp", SimpleNamespace(YoutubeDL=MagicMock(return_value=ydl)))
    monkeypatch.setattr(downloader, "DOWNLOADS_DIR", tmp_path)
    monkeypatch.setattr(downloader, "yt_dlp_auth_opts", lambda: {})
    monkeypatch.setattr(downloader, "download_source_captions", lambda *args: None)
    monkeypatch.setattr(downloader, "load_caption_file", lambda path: [])
    entry = {"url": info["webpage_url"], "clips": 1, "min_len": 3, "max_len": 10,
             "sub_style": None, "no_subs": None}
    videos, processed = downloader.expand_and_download(entry, {"make_analysis": False})
    assert processed is has_video
    assert [item["path"] for item in videos] == ([final if final_path else video] if has_video else [])
    assert caption.read_text(encoding="utf-8") == "WEBVTT\n"
    assert partial.read_bytes() == b"incomplete video"


@pytest.mark.parametrize("kind", ["caption", "partial", "directory", "empty", "invalid_type"])
def test_cached_download_rejects_nonvideo_files(tmp_path, monkeypatch, kind):
    file = tmp_path / {"caption": "source.vtt", "partial": "source.mp4.part",
                       "directory": "source.mp4", "empty": "source.mp4",
                       "invalid_type": "source.mp4"}[kind]
    if kind == "directory":
        file.mkdir()
    else:
        file.write_bytes(b"" if kind == "empty" else b"data")
    url = "https://example.test/video"
    (tmp_path / "source.json").write_text(json.dumps({"url": url, "file": 5 if kind == "invalid_type" else str(file)}))
    monkeypatch.setattr(downloader, "DOWNLOADS_DIR", tmp_path)
    assert downloader._already_downloaded(url) is None


@pytest.mark.parametrize("extension", [".flv", ".3gp", ".mpeg", ".ts", ".MP4"])
def test_cache_lookup_preserves_supported_download_containers(tmp_path, monkeypatch, extension):
    video = tmp_path / f"source{extension}"
    video.write_bytes(b"video")
    url = "https://example.test/video"
    (tmp_path / "source.json").write_text(json.dumps({"url": url, "file": str(video)}))
    monkeypatch.setattr(downloader, "DOWNLOADS_DIR", tmp_path)
    assert downloader._already_downloaded(url) == video


def test_cached_download_rejects_files_outside_downloads(tmp_path, monkeypatch):
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    video = tmp_path / "elsewhere.mp4"
    video.write_bytes(b"video")
    url = "https://example.test/video"
    (downloads / "source.json").write_text(json.dumps({"url": url, "file": str(video)}))
    monkeypatch.setattr(downloader, "DOWNLOADS_DIR", downloads)
    assert downloader._already_downloaded(url) is None


@pytest.mark.parametrize("streams", [{}, {"audio": 3}, {"video": 0}])
def test_cached_download_requires_a_video_stream(tmp_path, monkeypatch, streams):
    video = tmp_path / "source.mp4"
    video.write_bytes(b"video")
    url = "https://example.test/video"
    (tmp_path / "source.json").write_text(json.dumps({"url": url, "file": str(video)}))
    monkeypatch.setattr(downloader, "DOWNLOADS_DIR", tmp_path)
    monkeypatch.setattr(downloader, "get_stream_durations", lambda path: streams)
    assert downloader._already_downloaded(url) is None


@pytest.mark.parametrize("error", [OSError("probe unavailable"), ValueError("invalid media"),
                                    subprocess.CalledProcessError(1, "ffprobe"),
                                    subprocess.TimeoutExpired("ffprobe", 30)])
def test_cached_download_rejects_unprobeable_media(tmp_path, monkeypatch, error):
    video = tmp_path / "source.mp4"
    video.write_bytes(b"video")
    url = "https://example.test/video"
    (tmp_path / "source.json").write_text(json.dumps({"url": url, "file": str(video)}))
    monkeypatch.setattr(downloader, "DOWNLOADS_DIR", tmp_path)

    def probe(path):
        raise error

    monkeypatch.setattr(downloader, "get_stream_durations", probe)
    assert downloader._already_downloaded(url) is None

