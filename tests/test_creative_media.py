"""Small local exports exercise creative layers without downloads or model calls."""
from __future__ import annotations

from pivocut.compat import env
from pathlib import Path
import subprocess

import pytest

from pivocut.core.cutter import cut_clip
from pivocut.core.subtitles import build_phrase_ass
from pivocut.core.utils import get_stream_durations

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(env("PIVOCUT_MEDIA_SMOKE") != "1", reason="Set PIVOCUT_MEDIA_SMOKE=1")]


@pytest.fixture
def creative_source(tmp_path):
    source = tmp_path / "source.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "color=c=blue:s=180x320:r=24:d=3", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=3", "-vf",
                    "drawbox=x=75:y=0:w=30:h=320:color=red:t=fill",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(source)],
                   check=True, capture_output=True, timeout=30)
    return source


def frame(path: Path, seconds: float) -> bytes:
    return subprocess.run(["ffmpeg", "-v", "error", "-ss", str(seconds), "-i", str(path),
                           "-frames:v", "1", "-vf", "scale=180:320", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                          check=True, capture_output=True, timeout=30).stdout


def yellow_count(data: bytes) -> int:
    return sum(red > 150 and green > 120 and blue < 100
               for red, green, blue in zip(data[::3], data[1::3], data[2::3]))


def test_timed_text_sticker_and_motion_reach_the_encoded_video(tmp_path, creative_source):
    output = cut_clip(creative_source, 0, 2, tmp_path / "effects.mp4", draft=True, effects={
        "keyframes": [{"time": 0, "zoom": 1}, {"time": 2, "zoom": 2}],
        "overlays": [{"kind": "sticker", "text": "star", "start": 0.5, "end": 1.5,
                      "color": "#FFFF00", "size": 180, "x": 0.25, "y": 0.25},
                     {"kind": "text", "text": "TIMED", "start": 0.5, "end": 1.5,
                      "size": 90, "x": 0.5, "y": 0.7, "animation": "pop"}],
    })
    before, active, after = (frame(output, time) for time in (0.2, 1, 1.8))
    assert yellow_count(before) == 0 and yellow_count(after) == 0
    assert yellow_count(active) > 10
    red_counts = [sum(red > 140 and blue < 100 for red, blue in zip(data[::3], data[2::3])) for data in (before, after)]
    assert red_counts[1] > red_counts[0] * 1.4
    assert get_stream_durations(output)["audio"] == pytest.approx(2, abs=0.1)


@pytest.mark.parametrize("transition", ["fade", "slide"])
def test_composition_orders_segments_and_mixes_timed_video_audio_tracks(tmp_path, creative_source, transition):
    output = cut_clip(creative_source, 0, 3, tmp_path / f"{transition}.mp4", draft=True, effects={
        "segments": [{"start": 1, "end": 2}, {"start": 0, "end": 1}],
        "transition": transition, "transition_duration": 0.4,
        "tracks": [{"kind": "video", "source_start": 0, "start": 0.5, "end": 1.5,
                    "x": 0.2, "y": 0.5, "width": 0.2, "opacity": 0.7, "volume": 0.3},
                   {"kind": "audio", "source_start": 0, "start": 1, "end": 2, "volume": 0.1}],
    })
    durations = get_stream_durations(output)
    assert durations["video"] == pytest.approx(2, abs=0.1)
    assert durations["audio"] == pytest.approx(2, abs=0.1)
    assert frame(output, 0.6) != frame(output, 0.2)
    subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(output), "-f", "null", "-"],
                   check=True, capture_output=True, timeout=30)


@pytest.mark.parametrize("animation", ["pop", "bounce", "slide", "scale"])
def test_word_highlight_and_caption_animation_are_encoded_at_real_word_time(tmp_path, creative_source, animation):
    ass = tmp_path / "words.ass"
    ass.write_text(build_phrase_ass([{"start": 0, "end": 2, "text": "Hello world", "words": [
        {"start": 0.3, "end": 0.7, "word": "Hello"}, {"start": 1.2, "end": 1.6, "word": "world"}]}],
        0, 2, "clean", {"font_size": 90, "highlight_words": True, "highlight_color": "#FFFF00", "animation": animation},
        width=360, height=640), encoding="utf-8")
    output = cut_clip(creative_source, 0, 2, tmp_path / "words.mp4", ass, draft=True)
    assert yellow_count(frame(output, 0.5)) > 5
    assert yellow_count(frame(output, 0.95)) == 0
    assert yellow_count(frame(output, 1.4)) > 5
    bounds = []
    for time in (0.04, 0.29):
        rgb = frame(output, time)
        rows = [index // 180 for index, (red, green, blue) in enumerate(zip(rgb[::3], rgb[1::3], rgb[2::3]))
                if min(red, green, blue) > 160]
        assert rows
        bounds.append((min(rows), max(rows)))
    if animation == "slide":
        assert bounds[0][0] < bounds[1][0]
    else:
        assert bounds[0][1]-bounds[0][0] < bounds[1][1]-bounds[1][0]


def test_long_generated_motion_envelope_uses_a_filter_file_and_keeps_the_end(tmp_path, creative_source):
    keys = [{"time": index / 50, "zoom": 1 + (index % 2) * 0.25, "x": 0.5, "y": 0.5}
            for index in range(101)]
    output = cut_clip(creative_source, 0, 2, tmp_path / "many-keys.mp4", draft=True,
                      effects={}, motion_keys=keys)
    assert get_stream_durations(output)["video"] == pytest.approx(2, abs=0.1)
    assert not list(tmp_path.glob(".*.filters"))


@pytest.mark.parametrize("motion, keys", [
    ({"zoom": 2}, None),
    ({"keyframes": [{"time": 0, "zoom": 1}, {"time": 1, "zoom": 2, "x": 0.6}]}, None),
    ({"auto_zoom": True}, [{"time": i / 50, "zoom": 1 + min(i / 50, 1)} for i in range(101)]),
])
def test_external_track_stays_in_the_corner_during_primary_zoom(tmp_path, creative_source, motion, keys):
    external = tmp_path / "external.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "color=c=yellow:s=90x160:r=24:d=2", "-c:v", "libx264", "-preset", "ultrafast", str(external)],
                   check=True, capture_output=True, timeout=30)
    output = cut_clip(creative_source, 0, 2, tmp_path / "external-track.mp4", draft=True,
                      source_paths={"local:external": external}, motion_keys=keys, effects={**motion, "tracks": [
                          {"kind": "video", "source": "local:external", "source_start": 0,
                           "start": 0.5, "end": 1.5, "width": 0.2, "x": 0.1, "y": 0.1}]})
    assert yellow_count(frame(output, 0.2)) == 0
    active = frame(output, 1)
    stride = 180 * 3
    corner = b"".join(active[row * stride:row * stride + 36 * 3] for row in range(64))
    assert yellow_count(corner) == pytest.approx(36 * 64, rel=0.1)
    assert yellow_count(active) == pytest.approx(36 * 64, rel=0.1)
    middle = active[160 * stride:161 * stride]
    red_width = sum(r > 140 and b < 100 for r, b in zip(middle[::3], middle[2::3]))
    assert red_width == pytest.approx(60, rel=0.1)
    assert yellow_count(frame(output, 1.8)) == 0


def test_batch_applies_saved_edits_and_keeps_completed_variants(tmp_path, creative_source, monkeypatch):
    from pivocut.core import cutter

    monkeypatch.delenv("SUB_FONT_SIZE", raising=False)
    monkeypatch.delenv("SUB_MAX_WORDS", raising=False)
    clip = {"start": 0.5, "end": 2.5, "edit": {
        "subtitle_layout": {"font_size": 90, "text_color": "#00FF00"},
        "effects": {
            "segments": [{"start": 1.5, "end": 2.5}, {"start": 0.5, "end": 1.5}],
            "overlays": [{"kind": "sticker", "text": "star", "start": 0.2, "end": 0.7,
                          "color": "#FFFF00", "size": 180, "x": 0.25, "y": 0.25}]}}}
    words = [{"start": 0.5, "end": 1.5, "word": "Early."},
             {"start": 1.5, "end": 2.5, "word": "Late."}]
    options = {"output_dir": tmp_path / "batch", "words": words, "sub_style": "clean"}
    result = cutter.cut_all_clips(creative_source, [clip], **options)[0]
    output = result["path"]
    original, modified = output.read_bytes(), output.stat().st_mtime_ns
    assert result["subtitled"] and result["cover"].is_file()
    ass = output.with_suffix(".ass").read_text(encoding="utf-8")
    assert ass.index("Late.") < ass.index("Early.")
    active = frame(output, 0.4)
    assert yellow_count(active) > 10
    assert sum(g > 120 and r < 100 and b < 100
               for r, g, b in zip(active[::3], active[1::3], active[2::3])) > 10
    assert yellow_count(frame(output, 1.4)) == 0
    durations = get_stream_durations(output)
    assert durations["video"] == pytest.approx(2, abs=0.1)
    assert durations["audio"] == pytest.approx(2, abs=0.1)
    subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(output),
                    "-f", "null", "-"], check=True, capture_output=True, timeout=30)
    reused = cutter.cut_all_clips(creative_source, [clip], **options)[0]
    assert reused["path"] == output and output.stat().st_mtime_ns == modified
    clip["edit"]["effects"]["overlays"][0]["color"] = "#FF00FF"
    changed = cutter.cut_all_clips(creative_source, [clip], **options)[0]
    assert changed["path"] != output and output.read_bytes() == original
    assert yellow_count(frame(changed["path"], 0.4)) == 0
