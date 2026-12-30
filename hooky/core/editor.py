"""Validated editor overrides shared by Studio requests, projects and renders."""
from __future__ import annotations

import hashlib
import json
import math
import re

POSITIONS = frozenset({"top", "middle", "bottom"})
HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_MISSING = object()

DEFAULT_SUBTITLE_LAYOUT = {
    "font_size": 60,
    "bold": True,
    "text_color": "#FFFFFF",
    "outline_color": "#000000",
    "background_color": "#000000",
    "outline_width": 5,
    "background_opacity": 0,
    "position": "bottom",
    "margin_x": 0.08,
    "margin_y": 0.12,
}

DEFAULT_EFFECTS = {
    "zoom": 1,
    "brightness": 0,
    "contrast": 1,
    "saturation": 1,
    "video_fade_in": 0,
    "video_fade_out": 0,
    "audio_fade_in": 0,
    "audio_fade_out": 0,
    "audio_volume": 1,
    "text_overlay": "",
    "text_position": "top",
}


def _number(data: dict, key: str, low: float, high: float, default):
    value = data.get(key, _MISSING)
    if value is _MISSING:
        return default
    try:
        finite = type(value) in {int, float} and math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite or not low <= value <= high:
        raise ValueError(f"'{key}' must be a finite number between {low} and {high}.")
    return value


def _boolean(data: dict, key: str, default: bool) -> bool:
    value = data.get(key, _MISSING)
    if value is _MISSING:
        return default
    if type(value) is not bool:
        raise ValueError(f"'{key}' must be true or false.")
    return value


def _choice(data: dict, key: str, allowed: frozenset[str], default: str) -> str:
    value = data.get(key, _MISSING)
    if value is _MISSING:
        return default
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"'{key}' must be one of {', '.join(sorted(allowed))}.")
    return value


def _color(data: dict, key: str, default: str) -> str:
    value = data.get(key, _MISSING)
    if value is _MISSING:
        return default
    if not isinstance(value, str) or not HEX_COLOR.fullmatch(value):
        raise ValueError(f"'{key}' must be a #RRGGBB hex color.")
    return value


def validate_subtitle_layout(value: object) -> dict | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("Subtitle layout must be an object.")
    layout = {
        "font_size": _number(value, "font_size", 24, 100, 60),
        "bold": _boolean(value, "bold", True),
        "text_color": _color(value, "text_color", "#FFFFFF"),
        "outline_color": _color(value, "outline_color", "#000000"),
        "background_color": _color(value, "background_color", "#000000"),
        "outline_width": _number(value, "outline_width", 0, 10, 5),
        "background_opacity": _number(value, "background_opacity", 0, 1, 0),
        "position": _choice(value, "position", POSITIONS, "bottom"),
        "margin_x": _number(value, "margin_x", 0.04, 0.25, 0.08),
        "margin_y": _number(value, "margin_y", 0.04, 0.35, 0.12),
    }
    return layout


def validate_effects(value: object) -> dict | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("Effects must be an object.")
    text = value.get("text_overlay", "")
    if (not isinstance(text, str) or len(text) > 120
            or any((ord(char) < 0x20 and char not in "\n\t\r")
                   or 0x7f <= ord(char) <= 0x9f for char in text)):
        raise ValueError("'text_overlay' must be text of at most 120 characters without control characters.")
    return {
        "zoom": _number(value, "zoom", 1, 3, 1),
        "brightness": _number(value, "brightness", -1, 1, 0),
        "contrast": _number(value, "contrast", 0, 2, 1),
        "saturation": _number(value, "saturation", 0, 2, 1),
        "video_fade_in": _number(value, "video_fade_in", 0, 5, 0),
        "video_fade_out": _number(value, "video_fade_out", 0, 5, 0),
        "audio_fade_in": _number(value, "audio_fade_in", 0, 5, 0),
        "audio_fade_out": _number(value, "audio_fade_out", 0, 5, 0),
        "audio_volume": _number(value, "audio_volume", 0, 2, 1),
        "text_overlay": text,
        "text_position": _choice(value, "text_position", POSITIONS, "top"),
    }


def validate_hook_style(value: object) -> str | None:
    if value is None:
        return None
    from .subtitles import STYLES

    if not isinstance(value, str) or value not in {*STYLES, "auto"}:
        raise ValueError("Hook style must be a known caption style or 'auto'.")
    return value


def _identity_numbers(value):
    if type(value) in {int, float}:
        return float(value) or 0.0
    if isinstance(value, dict):
        return {key: _identity_numbers(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_identity_numbers(item) for item in value]
    return value


def clip_identity(payload: dict, source: str | None = None) -> str:
    """Stable filename identity; legacy payloads keep their existing hash."""
    url = source if source is not None else payload.get("url", payload.get("target", ""))
    legacy = f"{url}:{payload['start']}:{payload['end']}"
    layout = validate_subtitle_layout(payload.get("subtitle_layout"))
    effects = validate_effects(payload.get("effects"))
    if layout is None and effects is None:
        material = legacy
    else:
        settings = {
            "style": payload.get("style"),
            "framing": payload.get("framing", "center"),
            "crop_x": payload.get("crop_x", 0.5),
            "crop_y": payload.get("crop_y", 0.5),
            "subtitle_layout": layout,
            "effects": effects,
            "caption_edits": payload.get("caption_edits") or [],
            "caption_track": payload.get("caption_track"),
        }
        material = json.dumps(_identity_numbers({"source": url, "start": payload["start"],
                                                "end": payload["end"], **settings}),
                              sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]
