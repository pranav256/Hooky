"""Editor validation and output identity regressions."""
import hashlib
from pathlib import Path
import subprocess

import pytest

from pivocut.core.editor import clip_identity, validate_effects, validate_subtitle_layout


def test_legacy_output_identity_is_unchanged():
    payload = {"url": "local:source", "start": 1, "end": 2}
    expected = hashlib.sha256(b"local:source:1:2").hexdigest()[:16]
    assert clip_identity(payload) == clip_identity({**payload, "effects": None}) == expected


def test_editor_identity_normalizes_equivalent_numeric_values():
    payload = {"url": "local:source", "start": 1, "end": 2,
               "effects": {"zoom": 1}, "subtitle_layout": {"font_size": 60},
               "crop_x": 0, "caption_edits": [{"start": 1, "end": 2, "text": "Hello"}]}
    equivalent = {**payload, "start": 1.0, "end": 2.0, "crop_x": -0.0,
                  "effects": {"zoom": 1.0}, "subtitle_layout": {"font_size": 60.0},
                  "caption_edits": [{"start": 1.0, "end": 2.0, "text": "Hello"}]}
    assert clip_identity(payload) == clip_identity(equivalent)
    assert clip_identity(payload) != clip_identity({**payload, "effects": {"zoom": 2}})


def test_preset_vertical_margin_can_be_kept_on_first_layout_edit():
    assert validate_subtitle_layout({"margin_y": 560 / 1920})["margin_y"] == 560 / 1920


@pytest.mark.parametrize("settings", [[], True, {"zoom": True}, {"zoom": float("nan")},
    {"audio_volume": 3}, {"text_position": "side"}, {"text_overlay": "x" * 121},
    {"text_overlay": "hidden\x00text"}])
def test_invalid_effect_settings_are_rejected(settings):
    with pytest.raises(ValueError):
        validate_effects(settings)


@pytest.mark.parametrize("settings", [[], {"bold": 1}, {"text_color": "red"},
    {"margin_x": 0.3}, {"margin_y": 0.36}, {"font_size": float("inf")}])
def test_invalid_subtitle_layouts_are_rejected(settings):
    with pytest.raises(ValueError):
        validate_subtitle_layout(settings)


def test_overlay_retains_unicode_and_supported_whitespace():
    text = "你好 café 🥳\r\nSecond\tline"
    assert validate_effects({"text_overlay": text})["text_overlay"] == text


def test_text_overlay_uses_wrapped_subtitle_rendering_and_cleans_up(tmp_path, monkeypatch):
    from pivocut.core import cutter

    observed = {}
    def encode(command, **kwargs):
        overlay = next(tmp_path.glob(".*.ass"))
        observed["text"] = overlay.read_text(encoding="utf-8")
        observed["filter"] = command[command.index("-vf") + 1]
        Path(command[-1]).write_bytes(b"rendered")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(cutter, "has_audio", lambda _: False)
    monkeypatch.setattr(cutter, "_valid_render", lambda *args, **kwargs: True)
    monkeypatch.setattr(cutter.subprocess, "run", encode)
    result = cutter.cut_clip(tmp_path / "source.mp4", 1, 3, tmp_path / "clip.mp4",
                             effects={"text_overlay": "你好 café\r\nSecond line"})
    assert result.read_bytes() == b"rendered"
    assert "WrapStyle: 0" in observed["text"]
    assert "你好 café\\NSecond line" in observed["text"]
    assert ",60," in observed["text"] and ",8,86,86,230,1" in observed["text"]
    assert "subtitles=" in observed["filter"]
    assert not list(tmp_path.glob(".*.ass"))
