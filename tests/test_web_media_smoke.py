"""Offline, opt-in check of the real Studio ASS/FFmpeg publishing path."""
from __future__ import annotations

import asyncio
import json
from pivocut.compat import env
from pathlib import Path
import shutil
import subprocess
import threading
import time

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(env("PIVOCUT_MEDIA_SMOKE") != "1", reason="Set PIVOCUT_MEDIA_SMOKE=1 for synthetic FFmpeg checks"),
]


@pytest.fixture
def local_media(tmp_path, monkeypatch):
    if not all(shutil.which(binary) for binary in ("ffmpeg", "ffprobe")):
        pytest.skip("Synthetic media smoke needs FFmpeg and FFprobe on PATH")
    from pivocut.core import subtitles

    monkeypatch.setattr(subtitles, "FONT_OVERRIDE", "")
    monkeypatch.delenv("SUB_FONT_SIZE", raising=False)
    monkeypatch.delenv("SUB_MAX_WORDS", raising=False)
    fixture = tmp_path / "local-source.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=640x360:r=30:d=3",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-vf",
        "drawbox=color=red:t=fill:enable='lt(t,0.5)'", "-c:v", "libx264", "-preset", "ultrafast",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(fixture),
    ], check=True, capture_output=True, timeout=30)
    return fixture


def intercept_download(monkeypatch, rendering, fixture: Path, *, broken=False):
    class Download:
        returncode = 0

        async def communicate(self):
            return b"", b""

    async def local_download(*args, **kwargs):
        # Only replace the remote yt-dlp boundary; captions and final encoding stay real.
        assert "yt_dlp" in args
        destination = Path(args[args.index("-o") + 1])
        start, end = map(float, args[args.index("--download-sections") + 1].lstrip("*").split("-"))
        if broken:
            destination.write_bytes(b"invalid media" * 200)
        else:
            subprocess.run([
                "ffmpeg", "-y", "-v", "error", "-ss", str(start), "-i", str(fixture), "-t", str(end - start),
                "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(destination),
            ], check=True, capture_output=True, timeout=30)
        return Download()

    monkeypatch.setattr(rendering.asyncio, "create_subprocess_exec", local_download)


@pytest.fixture
def http_source(local_media):
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(local_media.parent)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/{local_media.name}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_studio_downloads_and_renders_a_real_http_source(http_source, tmp_path, monkeypatch):
    from pivocut.core.utils import get_stream_durations
    from pivocut.web import rendering

    pytest.importorskip("yt_dlp")
    monkeypatch.setattr(rendering, "OUTPUT_DIR", tmp_path / "outputs")
    monkeypatch.setattr(rendering, "yt_dlp_auth_args", lambda: [])
    cache = tmp_path / "cache"
    payload = {"url": http_source,
               "start": 0.5, "end": 2.5, "source_duration": 3,
               "style": "clean", "framing": "center", "draft": True}
    output = asyncio.run(rendering.render_clip(payload, {"id": "http_source"}, cache, []))
    durations = get_stream_durations(cache / output)
    assert durations["video"] == pytest.approx(2, abs=0.1)
    assert durations["audio"] == pytest.approx(2, abs=0.1)
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(cache / output), "-f", "null", "-"],
                   check=True, capture_output=True, timeout=30)


def test_engine_downloads_and_reuses_a_real_http_source(http_source, tmp_path, monkeypatch):
    from pivocut.core import downloader
    from pivocut.core.utils import get_stream_durations

    pytest.importorskip("yt_dlp")
    monkeypatch.setattr(downloader, "DOWNLOADS_DIR", tmp_path / "downloads")
    monkeypatch.setattr(downloader, "yt_dlp_auth_opts", lambda: {})
    monkeypatch.setattr(downloader, "download_source_captions", lambda *args: None)
    entry = {"url": http_source, "clips": 1, "min_len": 1, "max_len": 3,
             "sub_style": None, "no_subs": None}
    videos, processed = downloader.expand_and_download(entry, {"make_analysis": False})
    assert processed and len(videos) == 1
    video = videos[0]["path"]
    assert video.resolve().is_relative_to(downloader.DOWNLOADS_DIR.resolve())
    assert get_stream_durations(video)["video"] == pytest.approx(3, abs=0.1)
    assert get_stream_durations(video)["audio"] == pytest.approx(3, abs=0.1)
    assert downloader._already_downloaded(http_source) == video
    for kind, excluded_stream in (("video_only", "-an"), ("audio_only", "-vn")):
        candidate = downloader.DOWNLOADS_DIR / f"{kind}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), excluded_stream,
                        "-c", "copy", str(candidate)],
                       check=True, capture_output=True, timeout=30)
        assert downloader._downloaded_video_file(candidate) == (candidate if kind == "video_only" else None)
    video.write_bytes(b"invalid media")
    assert downloader._already_downloaded(http_source) is None


def test_whisper_decoder_reads_real_uploaded_media(local_media):
    from faster_whisper.audio import decode_audio

    samples = decode_audio(str(local_media), sampling_rate=16000)
    assert samples.ndim == 1 and samples.dtype.name == "float32"
    assert abs(len(samples) / 16000 - 3) < 0.1
    assert abs(samples).max() > 0.01


@pytest.mark.parametrize("short_stream", ["video", "audio"])
@pytest.mark.parametrize("framing", ["center", "fit"])
def test_mismatched_streams_never_publish(tmp_path, monkeypatch, short_stream, framing):
    from pivocut.core import cutter
    from pivocut.web import rendering
    from pivocut.web.sources import probe_video

    source = tmp_path / "mismatch.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
        f"color=s=320x180:r=30:d={1 if short_stream == 'video' else 4}",
        "-f", "lavfi", "-i", f"sine=duration={1 if short_stream == 'audio' else 4}",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(source),
    ], check=True, capture_output=True, timeout=30)
    assert probe_video(source)["duration"] == pytest.approx(1, abs=0.05)
    assert not cutter._valid_render(source, 4, require_audio=True)
    with pytest.raises(cutter.IncompleteRenderError):
        cutter.cut_clip(source, 0, 3, tmp_path / "direct.mp4", framing=framing, draft=True)
    assert not (tmp_path / "direct.mp4").exists()
    monkeypatch.setattr(rendering, "OUTPUT_DIR", tmp_path / "output")
    downloads = []

    async def download(*args, **kwargs):
        downloads.append(args)
        shutil.copyfile(source, args[args.index("-o") + 1])
        class Process:
            returncode = 0
            async def communicate(self):
                return b"", b""
        return Process()

    monkeypatch.setattr(rendering.asyncio, "create_subprocess_exec", download)
    payload = {"url": "https://example.com/video", "start": 0, "end": 3, "style": "clean", "framing": "center"}
    with pytest.raises(cutter.IncompleteRenderError, match="section is too short"):
        asyncio.run(rendering.render_clip(payload, {"id": "mismatch"}, tmp_path / "cache", []))
    assert len(downloads) == 2
    assert not list((tmp_path / "output").rglob("*.mp4"))


def test_mkv_without_stream_durations_uses_actual_packets(tmp_path, local_media):
    from pivocut.core.utils import get_stream_durations
    from pivocut.web.sources import probe_video

    source = tmp_path / "source.mkv"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(local_media), "-c", "copy", str(source)],
                   check=True, capture_output=True, timeout=30)
    durations = get_stream_durations(source)
    assert durations["video"] == pytest.approx(3, abs=0.05)
    assert durations["audio"] == pytest.approx(3, abs=0.1)
    assert probe_video(source)["duration"] == pytest.approx(3, abs=0.1)


def test_uploaded_video_make_job_exports_through_real_worker_and_survives_restart(tmp_path, monkeypatch, local_media):
    from fastapi.testclient import TestClient
    from pivocut.core.checkpoints import digest, save_checkpoint
    from pivocut.core.utils import get_stream_durations
    from pivocut.web import server

    for name, value in {
        "PIVOCUT_PROJECT_ROOT": str(tmp_path), "PIVOCUT_SETTINGS_SNAPSHOT": "1",
        "STATE_DIR": str(tmp_path / "state"), "OUTPUT_DIR": str(tmp_path / "output"),
        "PIVOCUT_LOCAL_SOURCE_DIR": str(tmp_path / "state" / "web_sources"),
        "GEMINI_API_KEY": "", "IG_PASSWORD": "", "YTDLP_COOKIES_FROM_BROWSER": "", "YTDLP_COOKIES_FILE": "",
        "SUBTITLE_SOURCE": "auto", "SOURCE_SUB_LANGS": "en,en-US,en-GB", "SUB_LANG": "",
        "WHISPER_MODEL": "tiny", "WHISPER_COMPUTE": "int8", "FFMPEG_THREADS": "2", "X264_PRESET": "ultrafast",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(server, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(server, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(server, "DOTENV_KEYS", set())
    monkeypatch.setattr(server, "_STABLE_SETTINGS", {"STATE_DIR": str(tmp_path / "state"), "PIVOCUT_WEB_TOKEN": "", "IG_SESSION_FILE": ""})
    monkeypatch.setattr(server, "_MANAGER", None)
    monkeypatch.setattr(server, "_JOBS", {})
    with TestClient(server.app, headers={"X-Pivocut-Token": server.get_web_token()}) as api:
        uploaded = api.post("/api/sources", content=local_media.read_bytes(), headers={"X-Filename": "meeting.mp4"})
        assert uploaded.status_code == 200
        metadata = uploaded.json()
        reference = metadata.pop("url")
        source = tmp_path / "state" / "web_sources" / metadata["id"] / "source.mp4"
        signature = {"version": 1, "url": reference, "source": "auto", "languages": "en,en-US,en-GB",
                     "language": None, "model": "tiny", "compute": "int8", "auth": digest([]),
                     "local_revision": [source.stat().st_size, source.stat().st_mtime_ns]}
        # Seed a valid transcript so this offline smoke exercises the worker without a model download.
        save_checkpoint(tmp_path / "output" / "web_cache" / f"prepared_{digest(signature)}.json", signature, {
            "checked": time.time(), "metadata": metadata, "cues": [{"start": 0, "end": 3,
                "text": "Talking to customers first saves a startup time and money, and gives your team a clear direction."}],
        })
        launch = api.post("/api/jobs/make", json={"target": reference, "style": "clean", "framing": "fit"})
        assert launch.status_code == 200
        job_id = launch.json()["job_id"]
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            job = api.get(f"/api/jobs/{job_id}").json()
            if job["status"] in {"completed", "failed", "interrupted"}:
                break
            time.sleep(0.1)
        assert job["status"] == "completed", job
        assert len(job["output_files"]) == 1
        assert job["result"]["hooks"][0]["cues"][0]["text"].startswith("Talking to customers")
        assert (job["result"]["source_width"], job["result"]["source_height"]) == (640, 360)
        assert "Reusing prepared transcript" in "\n".join(job["logs"])
        output = tmp_path / "output" / job["output_file"]
        assert all(abs(duration - 3) < 0.1 for duration in get_stream_durations(output).values())
        assert api.get(job["output_url"]).content == output.read_bytes()
        manager = server._job_manager()
        async def settle():
            await asyncio.gather(*list(manager.tasks.values()))
        api.portal.call(settle)
        assert not manager.processes
    monkeypatch.setattr(server, "_MANAGER", None)
    with TestClient(server.app, headers={"X-Pivocut-Token": server.get_web_token()}) as api:
        restored = api.get(f"/api/jobs/{job_id}").json()
        assert restored["status"] == "completed" and restored["output_files"] == job["output_files"]
        assert api.get("/api/outputs").json()["count"] == 1
        assert api.get("/api/outputs/download-all").status_code == 200
        checked = api.post(f"/api/jobs/{job_id}/recovery")
        assert checked.status_code == 200, checked.text
        assert checked.json() == {"completed_indices": [0], "replace_indices": [], "active": False}
        silent = tmp_path / "without-audio.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(output), "-an", "-c:v", "copy", str(silent)],
                       check=True, capture_output=True, timeout=30)
        silent.replace(output)
        damaged = output.read_bytes()
        checked = api.post(f"/api/jobs/{job_id}/recovery")
        assert checked.json() == {"completed_indices": [], "replace_indices": [0], "active": False}
        body = {"url": reference, "style": "clean", "framing": "fit",
                "resume_of": job_id, "resume_indices": [0], "clips": restored["result"]["hooks"]}
        assert api.post("/api/jobs/batch", json=body).status_code == 409
        launch = api.post("/api/jobs/batch", json={**body, "replace_missing": True})
        assert launch.status_code == 200, launch.text
        recovery_id = launch.json()["job_id"]
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            recovered = api.get(f"/api/jobs/{recovery_id}").json()
            if recovered["status"] in {"completed", "failed", "interrupted"}:
                break
            time.sleep(0.1)
        assert recovered["status"] == "completed", recovered
        replacement = tmp_path / "output" / recovered["output_files"][0]
        assert replacement != output and output.read_bytes() == damaged
        assert set(get_stream_durations(replacement)) == {"video", "audio"}
        assert api.post(f"/api/jobs/{job_id}/recovery").json()["completed_indices"] == [0]
        assert api.post("/api/jobs/batch", json={**body, "replace_missing": True}).status_code == 409
        manager = server._job_manager()
        api.portal.call(settle)
        assert not manager.processes


@pytest.mark.parametrize("framing", ["center", "fit"])
def test_real_selective_render_fractional_timing_and_captions(tmp_path, monkeypatch, local_media, framing):
    from pivocut.web import rendering

    outputs = tmp_path / "output"
    monkeypatch.setattr(rendering, "OUTPUT_DIR", outputs)
    intercept_download(monkeypatch, rendering, local_media)
    payload = {"url": "https://www.youtube.com/watch?v=fixture0001", "start": 0.75, "end": 2.15,
               "style": "clean", "framing": framing, "title": "Synthetic clip", "video_title": "Local fixture"}
    cues = [{"start": 0.5, "end": 1.1, "text": "Overlapping start"},
            {"start": 1.9, "end": 2.5, "text": "Overlapping end"}]
    cache = tmp_path / "cache"
    relative = asyncio.run(rendering.render_clip(payload, {"id": f"smoke-{framing}"}, cache, cues))
    output = outputs / relative
    probe = json.loads(subprocess.run([
        "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(output),
    ], check=True, capture_output=True, text=True, timeout=15).stdout)
    video = next(stream for stream in probe["streams"] if stream["codec_type"] == "video")
    assert (video["width"], video["height"]) == (1080, 1920)
    assert video["sample_aspect_ratio"] == "1:1"
    assert abs(float(video["duration"]) - 1.4) <= 1 / 30 + 0.005
    # Before 0.5s the source is red. The requested 0.75s start must encode blue.
    rgb = subprocess.run([
        "ffmpeg", "-v", "error", "-i", str(output), "-frames:v", "1", "-vf", "scale=1:1",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ], check=True, capture_output=True, timeout=15).stdout
    assert rgb[2] > rgb[0] + 50, "Fractional start encoded earlier source frames"
    # The clean preset fades in for 60ms, so inspect a visible caption frame.
    caption_pixels = subprocess.run([
        "ffmpeg", "-v", "error", "-ss", "0.1", "-i", str(output), "-frames:v", "1", "-vf", "crop=1080:400:0:1100,scale=270:100",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ], check=True, capture_output=True, timeout=15).stdout
    assert sum(red > 100 and green > 100 for red, green in zip(caption_pixels[::3], caption_pixels[1::3])) > 20, "Caption glyphs were not burned into the blue fixture"
    ass = next(cache.glob("*.ass")).read_text(encoding="utf-8")
    assert "Overlapping" in ass and "start" in ass and "end" in ass
    assert not list(outputs.rglob("*.tmp.mp4"))


def test_invalid_download_never_publishes_final_output(tmp_path, monkeypatch, local_media):
    from pivocut.web import rendering

    outputs = tmp_path / "output"
    monkeypatch.setattr(rendering, "OUTPUT_DIR", outputs)
    intercept_download(monkeypatch, rendering, local_media, broken=True)
    payload = {"url": "https://www.youtube.com/watch?v=fixture0001", "start": 0.75, "end": 2.15,
               "style": "clean", "framing": "center", "title": "Broken clip", "video_title": "Local fixture"}
    with pytest.raises((RuntimeError, subprocess.CalledProcessError)):
        asyncio.run(rendering.render_clip(payload, {"id": "smoke-failure"}, tmp_path / "cache", []))
    assert not list(outputs.rglob("*.mp4")), "Failed media must not be published"


def test_real_render_burns_caption_edits(tmp_path, monkeypatch, local_media):
    from pivocut.web import rendering
    monkeypatch.setattr(rendering, "OUTPUT_DIR", tmp_path / "output")
    intercept_download(monkeypatch, rendering, local_media)
    cues = [{"start": 0.5, "end": 2.5, "text": "Original wording"}]
    payload = {"url": "https://www.youtube.com/watch?v=fixture0001", "start": 0.75, "end": 2.15,
               "style": "clean", "framing": "center", "title": "Edited clip", "video_title": "Local fixture",
               "caption_edits": [{"start": 0.5, "end": 2.5, "text": "Corrected caption"}]}
    cache = tmp_path / "cache"
    relative = asyncio.run(rendering.render_clip(payload, {"id": "smoke-edits"}, cache, cues))
    ass = next(cache.glob("*.ass")).read_text(encoding="utf-8")
    assert "Corrected" in ass and "Original" not in ass
    assert cues[0]["text"] == "Original wording"
    output = rendering.OUTPUT_DIR / relative
    assert output.exists() and output.stat().st_size > 1000


def test_cancelled_render_never_publishes_staged_output(tmp_path, monkeypatch, local_media):
    from pivocut.web import rendering

    outputs = tmp_path / "output"
    monkeypatch.setattr(rendering, "OUTPUT_DIR", outputs)
    intercept_download(monkeypatch, rendering, local_media)
    encoded, release = threading.Event(), threading.Event()
    real_cut_clip = rendering.cut_clip

    def observe_completed_encode(**kwargs):
        result = real_cut_clip(**kwargs)
        encoded.set()
        assert release.wait(10), "Test did not release the completed encoder"
        return result

    monkeypatch.setattr(rendering, "cut_clip", observe_completed_encode)
    payload = {"url": "https://www.youtube.com/watch?v=fixture0001", "start": 0.75, "end": 2.15,
               "style": "clean", "framing": "center", "title": "Cancelled clip", "video_title": "Local fixture"}

    async def cancel_before_publish():
        task = asyncio.create_task(rendering.render_clip(payload, {"id": "smoke-cancel"}, tmp_path / "cache", []))
        try:
            assert await asyncio.to_thread(encoded.wait, 15), "Real encoder did not finish"
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            release.set()

    asyncio.run(cancel_before_publish())
    assert list((tmp_path / "cache").glob("reel_*.mp4")), "The encoder must have produced a real staged artifact"
    assert not list(outputs.rglob("*.mp4")), "Cancelled work must not publish a completed staged artifact"


def test_retimed_captions_are_burned_only_in_the_edited_interval(tmp_path, monkeypatch, local_media):
    from pivocut.web import rendering
    from pivocut.web.sources import probe_video

    outputs = tmp_path / "output"
    monkeypatch.setattr(rendering, "OUTPUT_DIR", outputs)
    intercept_download(monkeypatch, rendering, local_media)
    cues = [{"start": 0, "end": 3, "text": "Original caption"}]
    track = {"source": cues, "cues": [{"start": 1.2, "end": 1.8, "text": "Edited caption"}]}
    payload = {"url": "https://www.youtube.com/watch?v=fixture0001", "start": 0.75, "end": 2.75,
               "style": "clean", "framing": "center", "title": "Retimed captions", "caption_track": track}
    cache = tmp_path / "cache"
    relative = asyncio.run(rendering.render_clip(payload, {"id": "track-smoke"}, cache, cues))
    output = outputs / relative
    assert probe_video(output)["duration"] == pytest.approx(2, abs=0.1)
    counts = []
    for time in (0.15, 0.65, 1.4):
        pixels = subprocess.run([
            "ffmpeg", "-v", "error", "-ss", str(time), "-i", str(output), "-frames:v", "1",
            "-vf", "crop=1080:400:0:1100,scale=270:100", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ], check=True, capture_output=True, timeout=15).stdout
        counts.append(sum(red > 100 and green > 100 for red, green in zip(pixels[::3], pixels[1::3])))
    assert counts[1] > 20, "Edited caption did not appear at its shifted timestamp"
    assert counts[0] < 5 and counts[2] < 5, "Original or mistimed captions remain outside the edited interval"
    ass = next(cache.glob("*.ass")).read_text(encoding="utf-8")
    assert "Edited" in ass and "Original" not in ass


def test_cover_styles_export_real_portrait_pngs(local_media):
    from io import BytesIO
    from PIL import Image
    from pivocut.web.covers import render_cover

    for style, color in [("bold", (255, 180, 139)), ("script", (255, 186, 223)), ("print", (255, 235, 206))]:
        png = render_cover(local_media, 1, "A different angle", style, 25)
        with Image.open(BytesIO(png)) as image:
            assert image.format == "PNG" and image.size == (1080, 1920)
            assert any(rgb == color for _, rgb in image.getcolors(1080 * 1920))
            if style == "bold":
                red, green, blue = image.getpixel((0, 0))
                assert blue > max(red, green) * 2, "Bold covers must retain the photo's color"
    with pytest.raises(RuntimeError):
        render_cover(local_media, 90, "Missing frame", "bold", 50)
