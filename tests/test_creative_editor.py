"""Creative editing keeps real timing, bounded settings and renderable layers."""
from pathlib import Path
import subprocess

import pytest

from pivocut.core.editor import clip_identity, validate_effects, validate_subtitle_layout
from pivocut.core.source_text import apply_caption_edits, validate_caption_edits
from pivocut.core.subtitles import build_phrase_ass, words_to_captions


def timed_cue():
    return {"start": 1, "end": 3, "text": "Hello world", "words": [
        {"start": 1.1, "end": 1.5, "word": "Hello"},
        {"start": 2.1, "end": 2.5, "word": "world"},
    ]}


def test_real_word_timing_survives_grouping_and_validation():
    cue = timed_cue()
    assert validate_caption_edits([cue])[0]["words"] == cue["words"]
    assert words_to_captions(cue["words"])[0]["words"] == cue["words"]


def test_text_correction_discards_old_word_timing_without_mutation():
    cue = timed_cue()
    edited = apply_caption_edits([cue], [{"start": 1, "end": 3, "text": "Hello friend"}])
    assert "words" not in edited[0]
    assert cue["words"][1]["word"] == "world"
    assert apply_caption_edits([cue], [cue])[0]["words"] == cue["words"]


@pytest.mark.parametrize("words", [
    [{"start": 0, "end": 1.5, "word": "Hello"}],
    [{"start": 1.1, "end": 1.5, "word": "Other"}],
    [{"start": 1.1, "end": 1.5, "word": "Hello"}, {"start": 1.4, "end": 2, "word": "world"}],
])
def test_invalid_or_stale_word_timing_is_rejected(words):
    with pytest.raises(ValueError, match="[Ww]ord"):
        validate_caption_edits([{**timed_cue(), "words": words}])


def test_creative_defaults_keep_existing_output_identity():
    old = {"url": "local:video", "start": 0, "end": 3, "effects": {"zoom": 1},
           "subtitle_layout": {"font_size": 60}}
    defaults = {**old, "effects": {"zoom": 1, "overlays": [], "tracks": [], "segments": [],
                 "keyframes": [], "auto_zoom": False, "transition": "cut", "transition_duration": 0.3},
                "subtitle_layout": {"font_size": 60, "animation": "none", "highlight_words": False,
                 "highlight_color": "#FFD93D", "emphasis_words": "", "emphasis_color": "#FFD93D"}}
    assert clip_identity(old) == clip_identity(defaults)


def test_caption_highlighting_uses_real_words_only():
    cue = timed_cue()
    layout = {"highlight_words": True, "highlight_color": "#FF0000", "emphasis_words": "world",
              "emphasis_color": "#00FF00", "animation": "pop"}
    result = build_phrase_ass([cue], 1, 3, "clean", layout)
    assert r"\1c&H0000FF&" in result
    assert r"\1c&H00FF00&" in result
    assert r"\fscx" in result
    phrase_only = build_phrase_ass([{key: value for key, value in cue.items() if key != "words"}],
                                  1, 3, "clean", {"highlight_words": True, "highlight_color": "#FF0000"})
    assert r"\1c&H0000FF&" not in phrase_only


@pytest.mark.parametrize("settings", [
    {"animation": "flash"}, {"highlight_words": 1}, {"highlight_color": "red"},
    {"emphasis_words": "x" * 501},
])
def test_creative_caption_settings_are_validated(settings):
    with pytest.raises(ValueError):
        validate_subtitle_layout(settings)


def test_timed_layers_and_motion_are_normalized():
    effects = validate_effects({
        "overlays": [{"kind": "sticker", "text": "star", "start": 0, "end": 1.5}],
        "keyframes": [{"time": 0, "zoom": 1}, {"time": 2, "zoom": 2, "x": 0.7}],
        "segments": [{"start": 3, "end": 5}], "transition": "fade",
        "tracks": [{"kind": "video", "source_start": 0, "start": 0.5, "end": 1.5}],
    })
    assert effects["overlays"][0]["x"] == 0.5
    assert effects["keyframes"][1]["x"] == 0.7
    assert effects["tracks"][0]["volume"] == 1


@pytest.mark.parametrize("settings", [
    {"overlays": [{"kind": "sticker", "text": "unknown", "start": 0, "end": 1}]},
    {"overlays": [{"kind": "text", "text": "safe", "start": 2, "end": 1}]},
    {"keyframes": [{"time": 1, "zoom": 2}, {"time": 1, "zoom": 3}]},
    {"tracks": [{"kind": "video", "source_start": -1, "start": 0, "end": 1}]},
    {"tracks": [{"kind": "video", "source": "https://bad.example/video", "start": 0, "end": 1}]},
    {"segments": [{"start": True, "end": 2}]},
])
def test_invalid_creative_effects_are_rejected(settings):
    with pytest.raises(ValueError):
        validate_effects(settings)


def test_composition_duration_and_captions_follow_reordered_cuts():
    from pivocut.core.composition import composition_duration, remap_caption_cues

    fx = {"segments": [{"start": 2, "end": 3}, {"start": 1, "end": 2}]}
    assert composition_duration(0, 10, fx) == 2
    remapped = remap_caption_cues([timed_cue()], 0, 10, fx)
    assert [(cue["start"], cue["end"]) for cue in remapped] == [(0, 1), (1, 2)]
    assert remapped[0]["words"][0]["word"] == "world"
    assert remapped[0]["_word_indices"] == [1]
    assert remapped[1]["words"][0]["word"] == "Hello"
    ass = build_phrase_ass(remapped, 0, 2, "clean", {"highlight_words": True})
    assert "Hello" in ass and "world" in ass


def test_partial_word_trim_keeps_only_the_matching_token_highlight():
    from pivocut.core.composition import emphasis_zoom_keyframes, remap_caption_cues

    remapped = remap_caption_cues([timed_cue()], 2.2, 2.8)
    assert remapped[0]["words"] == [{"start": 0, "end": pytest.approx(0.3), "word": "world"}]
    ass = build_phrase_ass(remapped, 0, 0.6, "clean", {"highlight_words": True})
    line = next(line for line in ass.splitlines() if line.startswith("Dialogue:"))
    hello, world = line.split("Hello")
    assert r"\t(" not in hello
    assert r"\1c&H3DD9FF&" in world
    keys = emphasis_zoom_keyframes(remapped, {"emphasis_words": "world"}, 0.6)
    assert keys[0]["zoom"] == 1.25


def test_emphasis_at_end_of_reordered_cut_stays_inside_composition():
    from pivocut.core.composition import composition_duration, emphasis_zoom_keyframes, remap_caption_cues

    effects = {"segments": [{"start": 0, "end": 0.2}, {"start": 2, "end": 2.5}]}
    duration = composition_duration(0, 3, effects)
    cues = remap_caption_cues([timed_cue()], 0, 3, effects)
    keys = emphasis_zoom_keyframes(cues, {"emphasis_words": "world"}, duration)
    assert keys[-1]["time"] == duration
    assert keys[-1]["zoom"] == 1.25


def test_auto_zoom_resolves_a_fractional_endpoint_only_once():
    from pivocut.core.composition import emphasis_zoom_keyframes, validate_effect_timing

    duration = 15.2 - 10
    effects = validate_effects({"auto_zoom": True, "keyframes": [{"time": 0}, {"time": 5.2, "zoom": 2}]})
    validate_effect_timing(effects, duration)
    keys = emphasis_zoom_keyframes([], {}, duration, effects)
    assert [key["time"] for key in keys] == [0, duration]
    assert keys[-1]["zoom"] == pytest.approx(2)


def test_motion_interpolation_and_auto_emphasis_use_only_real_words():
    from pivocut.core.composition import emphasis_zoom_keyframes, motion_at

    effects = validate_effects({"keyframes": [{"time": 0, "zoom": 1}, {"time": 3, "zoom": 2}]})
    assert motion_at(effects, 1.5) == {"zoom": 1.5, "x": 0.5, "y": 0.5}
    keys = emphasis_zoom_keyframes([timed_cue()], {"emphasis_words": "world"}, 3, effects)
    peak = next(frame for frame in keys if frame["time"] == 2.1)
    assert peak["zoom"] == pytest.approx(1.95)
    phrase = {key: value for key, value in timed_cue().items() if key != "words"}
    assert emphasis_zoom_keyframes([phrase], {"emphasis_words": "world"}, 3, {}) == [
        {"time": 0, "zoom": 1, "x": 0.5, "y": 0.5}, {"time": 3, "zoom": 1, "x": 0.5, "y": 0.5}]


def test_auto_zoom_preserves_overlapping_ramp_crossovers_and_zoom_cap():
    from pivocut.core.composition import emphasis_zoom_keyframes, motion_at

    cue = {"start": 0, "end": 2, "text": "yes yes", "words": [
        {"start": 0.1, "end": 0.5, "word": "yes"}, {"start": 0.75, "end": 1, "word": "yes"}]}
    keys = emphasis_zoom_keyframes([cue], {"emphasis_words": "yes"}, 2)
    assert motion_at({"keyframes": keys}, 0.665)["zoom"] == pytest.approx(1.0375)
    capped = emphasis_zoom_keyframes([cue], {"emphasis_words": "yes"}, 2, {"zoom": 2.9})
    assert motion_at({"keyframes": capped}, 0.05)["zoom"] == 3


def test_timing_validation_and_draft_truncation_preserve_saved_input():
    from pivocut.core.composition import bound_effects, validate_effect_timing

    fx = validate_effects({"segments": [{"start": 0, "end": 12}], "overlays": [
        {"kind": "text", "text": "late", "start": 8, "end": 12}],
        "keyframes": [{"time": 0, "zoom": 1}, {"time": 12, "zoom": 2}]})
    with pytest.raises(ValueError, match="beyond"):
        validate_effect_timing(fx, 10)
    bounded = bound_effects(fx, 10)
    validate_effect_timing(bounded, 10)
    assert bounded["segments"][0]["end"] == 10
    assert bounded["overlays"][0]["end"] == 10
    assert fx["overlays"][0]["end"] == 12


def test_draft_keeps_all_64_motion_keys_when_no_truncation_is_needed():
    from pivocut.core.composition import bound_effects

    fx = validate_effects({"keyframes": [{"time": i / 10, "zoom": 1 + i / 64} for i in range(64)]})
    assert validate_effects(bound_effects(fx, 10)) == fx


def test_builtin_stickers_are_vector_layers_with_timed_position_and_alpha():
    from pivocut.core.subtitles import build_overlay_ass

    ass = build_overlay_ass([{"kind": "sticker", "text": "star", "start": 0.5, "end": 1,
                             "x": 0.25, "y": 0.5, "size": 90, "opacity": 0.5}], 2)
    assert r"\p1" in ass and r"\pos(270,960)" in ass and r"\alpha&H80&" in ass
    assert "0:00:00.50,0:00:01.00" in ass


def test_composition_rejects_unresolved_media_before_running_ffmpeg(tmp_path, monkeypatch):
    from pivocut.core.composition import render_composition

    called = []
    monkeypatch.setattr("pivocut.core.cutter.subprocess.run", lambda *args, **kwargs: called.append(args))
    with pytest.raises(ValueError, match="unavailable"):
        render_composition(tmp_path / "base.mp4", 0, 3, tmp_path / "out.mp4", framing="center",
                           crop_x=0.5, crop_y=0.5, draft=True,
                           effects={"segments": [{"source": "local:missing", "start": 0, "end": 2}]})
    assert not called


def test_large_motion_filter_falls_back_only_after_an_unsupported_option(tmp_path, monkeypatch):
    from pivocut.core import cutter

    commands = []
    def encode(command, **kwargs):
        commands.append(command[:])
        if "-/filter:v" in command:
            return subprocess.CompletedProcess(command, 1, "", "Unrecognized option '/filter:v'.")
        assert "-filter_script:v" in command
        Path(command[-1]).write_bytes(b"rendered")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(cutter, "has_audio", lambda _: False)
    monkeypatch.setattr(cutter, "_valid_render", lambda *args, **kwargs: True)
    monkeypatch.setattr(cutter.subprocess, "run", encode)
    keys = [{"time": index / 50, "zoom": 1, "x": 0.5, "y": 0.5} for index in range(101)]
    output = cutter.cut_clip(tmp_path / "source.mp4", 0, 2, tmp_path / "out.mp4", draft=True,
                             effects={}, motion_keys=keys)
    assert output.read_bytes() == b"rendered" and len(commands) == 2
    assert not list(tmp_path.glob(".*.filters"))
