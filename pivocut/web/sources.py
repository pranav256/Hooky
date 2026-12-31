"""Opaque references to uploaded media; never resolve client-supplied paths."""
from __future__ import annotations


import math
import os
import re
from pathlib import Path

from pivocut.config import PROJECT_ROOT
from pivocut.compat import env
from pivocut.core.utils import get_stream_durations, probe_media
from pivocut.web.jobs import _redirected

LOCAL_SOURCE = re.compile(r"local:[0-9a-f]{32}\Z")
MAX_UPLOAD_BYTES = 2 * 1024 ** 3
VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
AUDIO_SUFFIXES = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".flac"}


def source_directory() -> Path:
    return Path(env("PIVOCUT_LOCAL_SOURCE_DIR") or
                Path(os.environ.get("STATE_DIR") or PROJECT_ROOT / ".hooky-state") / "web_sources")


def local_source(reference: str, directory: Path | None = None) -> Path:
    if not LOCAL_SOURCE.fullmatch(reference):
        raise ValueError("Invalid local video reference.")
    directory = directory or source_directory()
    folder = directory / reference[6:]
    if _redirected(directory) or _redirected(folder):
        raise ValueError("Local video must remain in Studio's source directory.")
    path = next((folder / ("source" + suffix) for suffix in VIDEO_SUFFIXES | AUDIO_SUFFIXES
                 if (folder / ("source" + suffix)).is_file()), folder / "source.mp4")
    if _redirected(path):
        raise ValueError("Local video must remain in Studio's source directory.")
    if not path.is_file():
        raise ValueError("Local video is unavailable. Upload it again and detect hooks.")
    return path


def probe_video(path: Path) -> dict:
    data = probe_media(path)
    video = next((stream for stream in data["streams"] if stream.get("codec_type") == "video"), None)
    if not video:
        raise ValueError("Selected file has no video stream.")
    duration = min(get_stream_durations(path).values())
    if not math.isfinite(duration) or not 0 < duration <= 86400 or min(video["width"], video["height"]) <= 0:
        raise ValueError("Choose a video with a valid duration of at most 24 hours.")
    return {"duration": duration, "width": video["width"], "height": video["height"]}


def probe_audio(path: Path) -> dict:
    data = probe_media(path)
    if not any(stream.get("codec_type") == "audio" for stream in data["streams"]):
        raise ValueError("Selected file has no audio stream.")
    duration = get_stream_durations(path).get("audio", 0)
    if not math.isfinite(duration) or not 0 < duration <= 86400:
        raise ValueError("Choose audio with a valid duration of at most 24 hours.")
    return {"duration": duration, "kind": "audio"}


def source_references(document: object) -> set[str]:
    references: set[str] = set()
    pending = [document]
    while pending:
        value = pending.pop()
        if isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, dict):
            for key in ("url", "target", "source"):
                reference = value.get(key)
                if isinstance(reference, str) and LOCAL_SOURCE.fullmatch(reference):
                    references.add(reference)
            pending.extend(value[key] for key in ("studio", "hooks", "clips", "effects", "segments", "tracks") if key in value)
    return references
