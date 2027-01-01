"""Renderer resume behavior without running FFmpeg."""
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from pivocut.core import cutter


def test_incomplete_render_reports_duration_and_preserves_existing_output(tmp_path, monkeypatch):
    source = tmp_path / "source.mp4"
    output = tmp_path / "reel.mp4"
    source.write_bytes(b"source")
    output.write_bytes(b"previous complete reel")

    def encode(command, **kwargs):
        Path(command[-1]).write_bytes(b"short output")
        return CompletedProcess(command, 0, stderr="")

    monkeypatch.setattr(cutter.subprocess, "run", encode)
    monkeypatch.setattr(cutter, "has_audio", lambda path: True)
    monkeypatch.setattr(cutter, "get_stream_durations", lambda path: {"video": 2.0, "audio": 5.0})
    with pytest.raises(cutter.IncompleteRenderError, match=r"expected 5\.000s, got video 2\.000s, audio 5\.000s"):
        cutter.cut_clip(source, 1, 6, output)
    assert output.read_bytes() == b"previous complete reel"
    assert not list(tmp_path.glob("*.tmp.mp4"))


def test_completed_clip_is_reused_when_source_and_window_match(tmp_path: Path,
                                                               monkeypatch) -> None:
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    calls: list[Path] = []

    def fake_cut(video, start, end, output, ass_path=None, framing="center"):
        calls.append(output)
        output.write_bytes(b"rendered")
        return output

    monkeypatch.setattr(cutter, "cut_clip", fake_cut)
    monkeypatch.setattr(cutter, "has_audio", lambda path: False)
    monkeypatch.setattr(cutter, "_valid_render", lambda path, duration, **kwargs: True)
    clips = [{"start": 1.0, "end": 5.0, "reason": "test"}]
    out = tmp_path / "out"

    cutter.cut_all_clips(source, clips, output_dir=out, make_covers=False)
    cutter.cut_all_clips(source, clips, output_dir=out, make_covers=False)

    assert len(calls) == 1
    assert calls[0].exists()
    assert calls[0].parent == out


@pytest.mark.parametrize("custom_cues", [False, True])
def test_subtitle_formatter_changes_create_new_render_and_preserve_old_export(
        tmp_path, monkeypatch, custom_cues):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    subtitle = ["old rendered subtitles"]
    rendered = []

    def render(video, start, end, output, **kwargs):
        rendered.append(output)
        output.write_bytes(kwargs["ass_path"].read_bytes())
        return output

    monkeypatch.setattr(cutter, "build_ass", lambda *args, **kwargs: subtitle[0])
    monkeypatch.setattr(cutter, "build_phrase_ass", lambda *args, **kwargs: subtitle[0])
    monkeypatch.setattr(cutter, "cut_clip", render)
    monkeypatch.setattr(cutter, "has_audio", lambda path: False)
    monkeypatch.setattr(cutter, "_valid_render", lambda *args, **kwargs: True)
    clip = {"start": 1, "end": 5}
    if custom_cues:
        clip["edit"] = {"cues": [{"start": 1, "end": 2, "text": "tax-advantaged"}]}
    options = {"words": [{"start": 1, "end": 2, "word": "tax-advantaged"}],
               "output_dir": tmp_path / "out", "make_covers": False}
    first = cutter.cut_all_clips(source, [clip], **options)[0]["path"]
    cutter.cut_all_clips(source, [clip], **options)
    assert len(rendered) == 1

    import json

    state_path = options["output_dir"] / "render_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    legacy_signature = state[first.stem]["signature"]
    legacy_signature["version"] = 3
    legacy_stem = first.stem.rsplit("_", 1)[0] + "_" + cutter.digest(legacy_signature)[:8]
    legacy_path = first.with_stem(legacy_stem)
    if legacy_path != first:
        first.rename(legacy_path)
        first.with_suffix(".ass").rename(legacy_path.with_suffix(".ass"))
    first = legacy_path
    state_path.write_text(json.dumps({legacy_stem: {"signature": legacy_signature}}), encoding="utf-8")

    subtitle[0] = "corrected rendered subtitles"
    second = cutter.cut_all_clips(source, [clip], **options)[0]["path"]
    assert len(rendered) == 2 and first != second
    assert first.read_bytes() == b"old rendered subtitles"
    assert first.with_suffix(".ass").read_text(encoding="utf-8") == "old rendered subtitles"
    assert second.read_bytes() == b"corrected rendered subtitles"
    cutter.cut_all_clips(source, [clip], **options)
    assert len(rendered) == 2


def test_renderer_limits_subtitle_work_and_uses_small_fit_background(
        tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    captured = {}

    def fake_ass(words, start, end, style):
        captured["words"] = words
        return "[Events]\n"

    def fake_cut(video, start, end, output, **kwargs):
        captured["kwargs"] = kwargs
        output.write_bytes(b"rendered")
        return output

    monkeypatch.setattr(cutter, "build_ass", fake_ass)
    monkeypatch.setattr(cutter, "cut_clip", fake_cut)
    monkeypatch.setattr(cutter, "has_audio", lambda path: False)
    monkeypatch.setattr(cutter, "_valid_render", lambda path, duration, **kwargs: True)
    words = [
        {"start": 1.5, "end": 2.0, "word": "inside"},
        {"start": 12.0, "end": 13.0, "word": "outside"},
    ]

    cutter.cut_all_clips(
        source,
        [{"start": 1.0, "end": 5.0, "framing": "fit"}],
        output_dir=tmp_path / "out",
        make_covers=False,
        words=words,
    )

    assert [word["word"] for word in captured["words"]] == ["inside"]
    assert captured["kwargs"]["background_height"] == 480


@pytest.mark.parametrize("streams,require_audio,valid", [
    ({"video": 3.0, "audio": 3.02}, True, True),
    ({"video": 1.0, "audio": 3.02}, True, False),
    ({"video": 3.0, "audio": 1.0}, True, False),
    ({"video": 3.0}, True, False),
    ({"video": 3.0}, False, True),
    ({"audio": 3.0}, False, False),
])
def test_render_validates_every_required_stream(tmp_path, monkeypatch, streams, require_audio, valid):
    output = tmp_path / "reel.mp4"
    output.write_bytes(b"reel")
    monkeypatch.setattr(cutter, "get_stream_durations", lambda path: streams)
    assert cutter._valid_render(output, 3, require_audio=require_audio) is valid


def test_batch_renders_saved_edit_and_reuses_only_matching_effects(tmp_path, monkeypatch):
    import copy

    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    calls, covers = [], []

    def render(video, start, end, output, **kwargs):
        calls.append(kwargs)
        output.write_bytes(b"rendered")
        assert r"\t(" in kwargs["ass_path"].read_text(encoding="utf-8")
        return output

    def cover(video, timestamp, output, **kwargs):
        covers.append(video)
        output.write_bytes(b"cover")

    monkeypatch.setattr(cutter, "cut_clip", render)
    monkeypatch.setattr(cutter, "make_cover", cover)
    monkeypatch.setattr(cutter, "has_audio", lambda path: False)
    monkeypatch.setattr(cutter, "_valid_render", lambda *args, **kwargs: True)
    clip = {"start": 10, "end": 15, "edit": {
        "cues": [{"start": 10, "end": 12, "text": "A complete thought"}],
        "subtitle_layout": {"animation": "pop"},
        "effects": {"overlays": [{"start": 0, "end": 2, "text": "Original figure"}],
                    "keyframes": [{"time": 0, "zoom": 1}, {"time": 5, "zoom": 1.05}]}}}
    first = cutter.cut_all_clips(source, [clip], output_dir=tmp_path / "out")
    cutter.cut_all_clips(source, [clip], output_dir=tmp_path / "out")
    assert len(calls) == 1
    assert calls[0]["effects"]["overlays"][0]["text"] == "Original figure"
    assert covers == [first[0]["path"]]
    changed = copy.deepcopy(clip)
    changed["edit"]["effects"]["overlays"][0]["text"] = "Revised figure"
    second = cutter.cut_all_clips(source, [changed], output_dir=tmp_path / "out")
    assert len(calls) == 2 and first[0]["path"] != second[0]["path"]
    assert first[0]["path"].is_file()


def test_batch_rejects_out_of_range_edit_before_render(tmp_path, monkeypatch):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    monkeypatch.setattr(cutter, "cut_clip", lambda *args, **kwargs: pytest.fail("must validate first"))
    with pytest.raises(ValueError, match="extends beyond"):
        cutter.cut_all_clips(source, [{"start": 0, "end": 2, "edit": {"effects": {
            "overlays": [{"start": 0, "end": 3, "text": "too late"}]}}}],
            output_dir=tmp_path / "out", make_covers=False)


def test_batch_applies_explicit_layout_to_source_words_without_explicit_cues(tmp_path, monkeypatch):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    captured = []

    def render(video, start, end, output, **kwargs):
        captured.append(kwargs["ass_path"].read_text(encoding="utf-8"))
        output.write_bytes(b"rendered")
        return output

    monkeypatch.setattr(cutter, "cut_clip", render)
    monkeypatch.setattr(cutter, "has_audio", lambda path: False)
    monkeypatch.setattr(cutter, "_valid_render", lambda *args, **kwargs: True)
    cutter.cut_all_clips(source, [{"start": 1, "end": 4, "edit": {"subtitle_layout": {
        "font_size": 24, "text_color": "#00FF00"}}}], output_dir=tmp_path / "out",
        make_covers=False, words=[{"start": 1, "end": 2, "word": "Hello"},
                                 {"start": 2, "end": 3, "word": "world."}])
    style = next(line for line in captured[0].splitlines() if line.startswith("Style: Sub,"))
    assert style.split(",")[2:4] == ["24", "&H0000FF00"]


def test_encoding_profile_tracks_active_subtitle_overrides(monkeypatch):
    monkeypatch.setenv("SUB_FONT_SIZE", "20")
    small = cutter.encoding_profile()
    monkeypatch.setenv("SUB_FONT_SIZE", "120")
    assert cutter.encoding_profile() != small
    assert cutter.encoding_profile()["SUB_FONT_SIZE"] == 120


def test_batch_remaps_source_words_to_the_ordered_cut_sequence(tmp_path, monkeypatch):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    captured = []

    def render(video, start, end, output, **kwargs):
        captured.append(kwargs["ass_path"].read_text(encoding="utf-8"))
        output.write_bytes(b"rendered")
        return output

    monkeypatch.setattr(cutter, "cut_clip", render)
    monkeypatch.setattr(cutter, "has_audio", lambda path: False)
    monkeypatch.setattr(cutter, "_valid_render", lambda *args, **kwargs: True)
    cutter.cut_all_clips(source, [{"start": 0, "end": 6, "edit": {"effects": {
        "segments": [{"start": 4, "end": 5}, {"start": 1, "end": 2}]}}}],
        output_dir=tmp_path / "out", make_covers=False, words=[
            {"start": 1.1, "end": 1.7, "word": "early."},
            {"start": 4.1, "end": 4.7, "word": "late."}])
    assert captured[0].lower().index("late.") < captured[0].lower().index("early.")


def test_batch_refreshes_when_a_referenced_local_asset_changes(tmp_path, monkeypatch):
    source, asset = tmp_path / "source.mp4", tmp_path / "chart.mp4"
    source.write_bytes(b"source")
    asset.write_bytes(b"chart-v1")
    calls = []

    def render(video, start, end, output, **kwargs):
        calls.append(kwargs)
        output.write_bytes(b"rendered")
        return output

    monkeypatch.setattr(cutter, "cut_clip", render)
    monkeypatch.setattr(cutter, "has_audio", lambda path: False)
    monkeypatch.setattr(cutter, "_valid_render", lambda *args, **kwargs: True)
    clip = {"start": 0, "end": 3, "edit": {"source_paths": {"local:chart": str(asset)},
        "effects": {"tracks": [{"start": 0, "end": 2, "source": "local:chart", "volume": 0}]}}}
    cutter.cut_all_clips(source, [clip], output_dir=tmp_path / "out", make_covers=False)
    cutter.cut_all_clips(source, [clip], output_dir=tmp_path / "out", make_covers=False)
    asset.write_bytes(b"chart-version-two")
    cutter.cut_all_clips(source, [clip], output_dir=tmp_path / "out", make_covers=False)
    assert len(calls) == 2
    assert calls[0]["source_paths"] == {"local:chart": asset}


def test_batch_supports_more_than_200_generated_one_word_captions(tmp_path, monkeypatch):
    from pivocut.core.creative import plan_edit

    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    words = [{"start": i / 4, "end": (i + 1) / 4, "word": "word"} for i in range(240)]
    monkeypatch.setenv("SUB_MAX_WORDS", "1")
    monkeypatch.delenv("SUB_FONT_SIZE", raising=False)
    clip = {"start": 0, "end": 60}
    clip["edit"] = plan_edit(clip, words)

    def render(video, start, end, output, **kwargs):
        ass = kwargs["ass_path"].read_text(encoding="utf-8")
        assert sum(line.startswith("Dialogue:") for line in ass.splitlines()) == 240
        output.write_bytes(b"rendered")
        return output

    monkeypatch.setattr(cutter, "cut_clip", render)
    result = cutter.cut_all_clips(source, [clip], output_dir=tmp_path / "out",
                                  make_covers=False, words=words)
    assert result[0]["subtitled"]


def test_batch_reuses_silent_replacement_when_original_source_has_audio(tmp_path, monkeypatch):
    source, silent = tmp_path / "source.mp4", tmp_path / "silent.mp4"
    source.write_bytes(b"source")
    silent.write_bytes(b"silent")
    calls = []

    def render(video, start, end, output, **kwargs):
        calls.append(output)
        output.write_bytes(b"rendered")
        return output

    monkeypatch.setattr(cutter, "cut_clip", render)
    monkeypatch.setattr(cutter, "has_audio", lambda path: path == source)
    monkeypatch.setattr(cutter, "get_stream_durations", lambda path: {"video": 2})
    clip = {"start": 0, "end": 2, "edit": {"source_paths": {"local:silent": str(silent)},
        "effects": {"segments": [{"start": 0, "end": 2, "source": "local:silent"}]}}}
    for _ in range(2):
        cutter.cut_all_clips(source, [clip], output_dir=tmp_path / "out", make_covers=False)
    assert len(calls) == 1

