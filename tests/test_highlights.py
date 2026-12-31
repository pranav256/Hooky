"""Offline AUTO clip planning and speech-boundary snapping."""
from pathlib import Path

import pytest

from pivocut.core.highlights import (
    plan_auto_clips, snap_clip_boundaries,
)


@pytest.mark.parametrize("count", [3, 10])
def test_content_auto_count_comes_from_moments_not_duration(monkeypatch, tmp_path, count):
    from pivocut.core import highlights, gemini

    candidates = [{"start": i * 25.0, "end": i * 25.0 + 20, "reason": "complete idea"}
                  for i in range(count)]
    prompts = []

    def ask(prompt, *args, **kwargs):
        prompts.append(prompt)
        if prompt.startswith("Select self-contained"):
            return candidates
        if prompt.startswith("Select only the worthwhile"):
            return list(range(count))
        return [{"index": i, "usable": True, "framing": "center"}
                for i in range(min(6, count - (6 if len(prompts) > 3 else 0)))]

    monkeypatch.setattr(highlights, "_ask_json", ask)
    monkeypatch.setattr(highlights, "get_duration", lambda path: 300.0)
    monkeypatch.setattr(gemini, "make_image_part", lambda value: value)
    result = highlights.find_highlights(
        tmp_path / "video.mp4", transcript=[{"start": 0, "end": 300, "text": "evidence"}])
    assert len(result) == count
    assert "do not fill a quota" in prompts[1]


def test_content_auto_rejects_incomplete_duration_instead_of_expanding():
    from pivocut.core.highlights import _parse_clips
    assert _parse_clips('[{"start": 5, "end": 10}]', 100, 15, 60, strict=True) == []


def test_plan_auto_scales_with_duration() -> None:
    # 5 hours -> ~30 clips (1 per 10 min), 15-75s each
    n, lo, hi = plan_auto_clips(5 * 3600)
    assert 25 <= n <= 35, f"5h should be ~30 clips, got {n}"
    assert lo == 15 and hi == 75
    # 10 minutes -> a handful, not 1, not 30
    n10, _, _ = plan_auto_clips(600)
    assert 2 <= n10 <= 5, f"10min should be 2-5 clips, got {n10}"
    # short video still gets at least one shot
    n1, _, _ = plan_auto_clips(120)
    assert 1 <= n1 <= 3
    # clamped ceiling
    nbig, _, _ = plan_auto_clips(24 * 3600)
    assert nbig <= 40, f"24h should cap at 40, got {nbig}"


def test_snap_start_lands_after_pause() -> None:
    # words: speech 10.0-12.0, pause 12.0-14.0, speech 14.0-20.0
    words = [
        {"start": 10.0, "end": 12.0, "word": "hello."},
        {"start": 14.0, "end": 16.0, "word": "new"},
        {"start": 16.0, "end": 18.0, "word": "thought"},
        {"start": 18.0, "end": 20.0, "word": "here."},
    ]
    from pivocut.core.highlights import _Speech
    speech = _Speech(words)
    # Gemini wanted 13.0 (mid-pause): snapped start should begin the next word
    t = speech.start(13.0, 7.0, 19.0)
    assert 14.0 <= t <= 14.05, f"start not on speech edge: {t}"
    # Gemini wanted 15.5 (mid-word/thought): nearest pause-start word begins it
    t2 = speech.start(15.5, 9.0, 19.5)
    assert t2 <= 15.5, f"start must not move later than requested: {t2}"


def test_snap_end_lands_on_sentence() -> None:
    words = [
        {"start": 10.0, "end": 11.0, "word": "first"},
        {"start": 11.0, "end": 12.0, "word": "point."},
        # pause 12.0-13.0
        {"start": 13.0, "end": 15.0, "word": "second"},
        {"start": 15.0, "end": 16.0, "word": "idea."},
        # pause 16.0-18.0
        {"start": 18.0, "end": 20.0, "word": "trailing"},
    ]
    from pivocut.core.highlights import _Speech
    # Gemini wanted 14.5 (mid-phrase): should extend to end of "idea." + beat
    t = _Speech(words).end(14.5, 11.5, 17.0)
    assert 15.8 <= t <= 17.0, f"end should land on 'idea.' + 0.25, got {t}"


@pytest.mark.parametrize("unordered", [False, True])
@pytest.mark.parametrize("boundary, target, expected",
                         [("start", 21.6, 20.0), ("end", 37.4, 40.0)])
def test_snap_continuous_captions_use_nearest_sentence(
        unordered, boundary, target, expected) -> None:
    from pivocut.core.highlights import _Speech

    words = [{"start": float(i), "end": i + 0.8,
              "word": f"w{i}" + ("." if i % 5 == 4 else "")}
             for i in range(60)]
    if unordered:
        words = words[::2] + words[1::2]
    speech = _Speech(words)

    assert getattr(speech, boundary)(target, target - 6, target + 6) == expected


@pytest.mark.parametrize("unordered", [False, True])
@pytest.mark.parametrize("boundary, target, expected",
                         [("start", 20.7, 21.0), ("end", 40.1, 40.0)])
def test_snap_continuous_captions_without_punctuation_use_nearest_word(
        unordered, boundary, target, expected) -> None:
    from pivocut.core.highlights import _Speech

    words = [{"start": float(i), "end": i + 0.8, "word": f"w{i}"}
             for i in range(60)]
    if unordered:
        words.reverse()
    speech = _Speech(words)

    assert getattr(speech, boundary)(target, target - 6, target + 6) == expected


def test_snap_preserves_configured_duration_limits() -> None:
    words = [{"start": float(i), "end": i + 0.8, "word": f"w{i}."}
             for i in range(60)]
    clips = [{"start": 20.0, "end": 35.0, "reason": "complete idea"}]

    assert snap_clip_boundaries(clips, words, clip_min=15, clip_max=15) == clips


@pytest.mark.parametrize("duration", [10.0, 60.0])
@pytest.mark.parametrize("known_duration", [False, True])
def test_snap_respects_source_duration(duration, known_duration) -> None:
    words = [{"start": float(i), "end": i + 0.8, "word": f"w{i}."}
             for i in range(int(duration))]
    clips = [{"start": 0.0, "end": duration, "reason": "whole source"}]

    kwargs = {"duration": duration} if known_duration else {}
    result = snap_clip_boundaries(clips, words, clip_min=15, clip_max=60, **kwargs)

    assert result == clips


def test_snap_keeps_original_when_nearby_pause_breaks_minimum() -> None:
    words = [{"start": 14.0, "end": 24.0, "word": "earlier."},
             {"start": 25.0, "end": 36.0, "word": "next."}]
    clips = [{"start": 20.0, "end": 35.0, "reason": "complete idea"}]

    assert snap_clip_boundaries(clips, words, 15, 60, duration=60) == clips


def test_snap_pause_start_stays_inside_search_window() -> None:
    from pivocut.core.highlights import _Speech

    words = [{"start": 10.0, "end": 12.0, "word": "earlier."},
             {"start": 14.0, "end": 16.0, "word": "next."}]

    assert _Speech(words).start(13.0, 7.0, 14.0) == 14.0


def test_snap_respects_length_limits() -> None:
    # a 20s window: snapping must never produce a 3s clip
    words = [{"start": float(i), "end": float(i) + 0.8, "word": f"w{i}."}
             for i in range(0, 60)]
    clips = [{"start": 20.0, "end": 40.0, "reason": "r"}]
    out = snap_clip_boundaries(clips, words, clip_min=15, clip_max=60)
    assert out and 15 <= out[0]["end"] - out[0]["start"] <= 60, \
        f"snapping destroyed the clip length: {out}"


def test_no_words_is_noop() -> None:
    clips = [{"start": 5.0, "end": 30.0, "reason": "r"}]
    assert snap_clip_boundaries(clips, None, 15, 60) == clips
    assert snap_clip_boundaries([], [{"start": 0, "end": 1, "word": "x"}], 15, 60) == []


def test_visual_analysis_frames_are_reused_for_retries(tmp_path, monkeypatch):
    from pivocut.core import highlights

    source = tmp_path / "video.mp4"
    source.write_bytes(b"source")
    calls = []

    monkeypatch.setattr(highlights, "get_duration", lambda path: 30.0)

    def fake_ffmpeg(command, **kwargs):
        calls.append(command)
        Path(command[-1]).write_bytes(b"jpeg")

    monkeypatch.setattr(highlights.subprocess, "run", fake_ffmpeg)
    first = highlights._extract_frames(source, tmp_path / "cache", n_frames=3)
    second = highlights._extract_frames(source, tmp_path / "cache", n_frames=3)

    assert first == second
    assert len(calls) == 3
