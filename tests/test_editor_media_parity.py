"""Inspect synthetic editor output without downloads or model calls."""
from __future__ import annotations

import array
import asyncio
import json
import math
from pivocut.compat import env
from pathlib import Path
import subprocess

import pytest

from test_web_media_smoke import local_media

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(env("PIVOCUT_MEDIA_SMOKE") != "1", reason="Set PIVOCUT_MEDIA_SMOKE=1"),
]


def pixels(path: Path, time: float, scale: str = "90:160") -> bytes:
    return subprocess.run([
        "ffmpeg", "-v", "error", "-ss", str(time), "-i", str(path),
        "-frames:v", "1", "-vf", f"scale={scale}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ], check=True, capture_output=True, timeout=30).stdout


def white_count(rgb: bytes) -> int:
    return sum(min(rgb[index:index + 3]) > 190 for index in range(0, len(rgb), 3))


def audio_rms(path: Path, time: float) -> float:
    samples = array.array("f", subprocess.run([
        "ffmpeg", "-v", "error", "-ss", str(time), "-i", str(path), "-t", "0.1",
        "-vn", "-ac", "1", "-ar", "8000", "-f", "f32le", "-",
    ], check=True, capture_output=True, timeout=30).stdout)
    assert samples, "Expected decoded original audio"
    return math.sqrt(sum(sample * sample for sample in samples) / len(samples))


@pytest.fixture
def render(tmp_path, monkeypatch, local_media):
    from pivocut.web import rendering

    monkeypatch.setattr(rendering, "OUTPUT_DIR", tmp_path / "output")

    def run(name, *, source=local_media, cues=None, **settings):
        monkeypatch.setattr(rendering, "local_source", lambda _: source)
        payload = {"url": "local:editor-fixture", "start": 0.75, "end": 2.75,
                   "style": "clean", "framing": "center", "title": name, "draft": True, **settings}
        cache = tmp_path / name
        relative = asyncio.run(rendering.render_clip(payload, {"id": name}, cache, cues or []))
        output = cache / relative if payload["draft"] else rendering.OUTPUT_DIR / relative
        subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(output), "-f", "null", "-"],
                       check=True, capture_output=True, timeout=30)
        from pivocut.core.utils import get_stream_durations, has_audio
        durations = get_stream_durations(output)
        expected_duration = payload["end"] - payload["start"]
        assert durations["video"] == pytest.approx(expected_duration, abs=0.1)
        if has_audio(source):
            assert durations["audio"] == pytest.approx(expected_duration, abs=0.1)
        else:
            assert "audio" not in durations
        return output, cache

    return run


@pytest.mark.parametrize("custom_layout", [False, True])
@pytest.mark.parametrize("draft", [False, True])
def test_subtitles_keep_phrase_times_line_breaks_and_position(render, custom_layout, draft):
    settings = {"subtitle_layout": {
        "font_size": 80, "bold": False, "text_color": "#FFFFFF",
        "outline_color": "#FF0000", "outline_width": 3,
        "background_color": "#000000", "background_opacity": 0.6,
        "position": "top", "margin_x": 0.08, "margin_y": 0.08,
    }} if custom_layout else {}
    output, cache = render(
        "layout", draft=draft,
        cues=[{"start": 0.95, "end": 1.75, "text": "First line\nSecond line"}],
        **settings,
    )
    before, visible, after = (pixels(output, time, "360:640") for time in (0.1, 0.55, 1.4))
    assert white_count(before) < 5 and white_count(after) < 5
    top, bottom = visible[:len(visible) // 2], visible[len(visible) // 2:]
    caption_half, empty_half = (top, bottom) if custom_layout else (bottom, top)
    assert white_count(caption_half) > 15, "Subtitle was not placed in the requested half"
    assert white_count(empty_half) < 5
    ass = next(cache.glob("*.ass")).read_text(encoding="utf-8")
    assert "First line\\NSecond line" in ass, "Explicit caption line break was lost"
    assert "\\kf" not in ass and "\\k" not in ass, "Phrase-only cues acquired invented word timing"


def test_zoom_changes_the_encoded_crop(render, local_media, tmp_path):
    source = tmp_path / "zoom-source.mp4"
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-i", str(local_media),
        "-vf", "drawbox=x=300:y=0:w=40:h=360:color=red:t=fill",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "copy", str(source),
    ], check=True, capture_output=True, timeout=30)
    base, _ = render("zoom-base", source=source)
    zoomed, _ = render("zoom-two", source=source, effects={"zoom": 2})
    counts = []
    for output in (base, zoomed):
        rgb = pixels(output, 1)
        counts.append(sum(red > blue + 80 for red, blue in zip(rgb[::3], rgb[2::3])))
    assert counts[1] > counts[0] * 1.6, "Zoom did not enlarge the subject in the exported crop"


def test_color_adjustments_and_overlay_are_encoded(render):
    output, _ = render("color-overlay", effects={"brightness": 0.2, "contrast": 1.2,
                        "saturation": 0, "text_overlay": "EXPORT CHECK", "text_position": "middle"})
    rgb = pixels(output, 1, "360:640")
    lower = rgb[360 * 520 * 3:]
    means = [sum(lower[channel::3]) / len(lower[channel::3]) for channel in range(3)]
    assert max(means) - min(means) < 12, "Zero saturation did not produce gray footage"
    assert min(means) > 40, "Brightness adjustment was lost"
    assert white_count(rgb[360 * 200 * 3:360 * 440 * 3]) > 10, "Text overlay was not encoded"


@pytest.mark.parametrize("text", ["W" * 120, "First line\r\nSecond line", "W\n" * 59 + "W"])
@pytest.mark.parametrize("draft", [False, True])
def test_text_overlay_wraps_inside_the_frame(render, text, draft):
    output, _ = render("overlay-wrap", draft=draft, effects={
        "text_overlay": text, "text_position": "middle",
    })
    scale = 1 if draft else 3
    width, height = 360 * scale, 640 * scale
    rgb = pixels(output, 1, f"{width}:{height}")
    white = [(index // 3 % width, index // 3 // width)
             for index in range(0, len(rgb), 3) if min(rgb[index:index + 3]) > 160]
    assert white, "Text overlay was not encoded"
    assert min(x for x, _ in white) >= 20 * scale
    assert max(x for x, _ in white) < 340 * scale
    assert min(y for _, y in white) >= 40 * scale
    assert max(y for _, y in white) < 600 * scale


def test_original_audio_volume_and_both_fades_are_encoded(render):
    base, _ = render("audio-base")
    faded, _ = render("audio-fades", effects={"audio_volume": 0.5, "audio_fade_in": 0.4,
                         "audio_fade_out": 0.4, "video_fade_in": 0.4, "video_fade_out": 0.4})
    assert audio_rms(faded, 1) / audio_rms(base, 1) == pytest.approx(0.5, abs=0.08)
    assert audio_rms(faded, 0) < audio_rms(faded, 1) * 0.4
    assert audio_rms(faded, 1.9) < audio_rms(faded, 1) * 0.4
    middle = sum(pixels(faded, 1)[2::3])
    assert sum(pixels(faded, 0.033)[2::3]) < middle * 0.35
    assert sum(pixels(faded, 1.933)[2::3]) < middle * 0.35


@pytest.mark.parametrize("variant", ["silent", "rotated", "low-resolution", "long-source"])
def test_effects_preserve_edge_source_streams(render, local_media, tmp_path, variant):
    from pivocut.core.utils import probe_media

    source = tmp_path / f"{variant}.mp4"
    command = ["ffmpeg", "-v", "error", "-y"]
    timing = {}
    if variant == "long-source":
        command += ["-f", "lavfi", "-i", "color=c=blue:s=64x64:r=1:d=920",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
        timing = {"start": 917.75, "end": 919.75}
    else:
        if variant == "rotated":
            command += ["-display_rotation", "90"]
        command += ["-i", str(local_media)]
        if variant == "silent":
            command += ["-an", "-c:v", "copy"]
        elif variant == "rotated":
            command += ["-c", "copy"]
        else:
            command += ["-vf", "scale=160:90", "-c:v", "libx264",
                        "-preset", "ultrafast", "-c:a", "copy"]
    subprocess.run(command + [str(source)], check=True, capture_output=True, timeout=30)
    if variant == "rotated":
        metadata = json.loads(subprocess.run(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(source)],
            check=True, capture_output=True, timeout=30,
        ).stdout)
        stream = next(s for s in metadata["streams"] if s["codec_type"] == "video")
        assert any(abs(side.get("rotation", 0)) == 90 for side in stream.get("side_data_list", []))
    output, _ = render(
        variant, source=source, **timing,
        effects={"zoom": 1.25, "saturation": 0, "audio_volume": 0.5,
                 "audio_fade_in": 0.2, "audio_fade_out": 0.2,
                 "video_fade_in": 0.2, "video_fade_out": 0.2,
                 "text_overlay": "SOURCE CHECK", "text_position": "middle"},
    )
    video = next(s for s in probe_media(output)["streams"] if s["codec_type"] == "video")
    assert video["width"] * 16 == video["height"] * 9
    assert white_count(pixels(output, 1, "360:640")) > 10
