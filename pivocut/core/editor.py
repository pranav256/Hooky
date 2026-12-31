"""Validated editor overrides shared by Studio requests, projects and renders."""
from __future__ import annotations

import hashlib
import json
import math
import re

POSITIONS = frozenset({"top", "middle", "bottom"})
ANIMATIONS = frozenset({"none", "pop", "bounce", "slide", "scale"})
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


def _text(data: dict, key: str, default: str = "", limit: int = 120) -> str:
    value = data.get(key, default)
    if (not isinstance(value, str) or len(value) > limit
            or any((ord(char) < 0x20 and char not in "\n\t\r")
                   or 0x7f <= ord(char) <= 0x9f for char in value)):
        raise ValueError(f"'{key}' must be text of at most {limit} characters without control characters.")
    return value


def _items(data: dict, key: str, maximum: int) -> list[dict]:
    value = data.get(key, [])
    if not isinstance(value, list) or len(value) > maximum or any(not isinstance(item, dict) for item in value):
        raise ValueError(f"'{key}' must be a list of at most {maximum} objects.")
    return value


def _source(data: dict) -> dict:
    if "source" not in data or data["source"] == "":
        return {}
    source = _text(data, "source", limit=512)
    if not source.startswith("local:") or any(char.isspace() for char in source) or len(source) < 7:
        raise ValueError("Additional media sources must be imported local sources.")
    return {"source": source}


def _window(data: dict) -> dict:
    start = _number(data, "start", 0, 86400, 0)
    end = _number(data, "end", 0, 86400, 0)
    if end <= start:
        raise ValueError("Layer or segment end must be after its start.")
    return {"start": start, "end": end}


def _creative_effects(value: dict) -> dict:
    result = {}
    overlays = []
    for item in _items(value, "overlays", 24):
        kind = _choice(item, "kind", frozenset({"text", "emoji", "sticker"}), "text")
        text = _text(item, "text")
        if not text.strip() or (kind == "sticker" and text not in {"star", "heart", "arrow", "spark"}):
            raise ValueError("An overlay needs text, an emoji or a supported sticker.")
        overlays.append({"kind": kind, "text": text, **_window(item),
                         "x": _number(item, "x", 0, 1, 0.5), "y": _number(item, "y", 0, 1, 0.5),
                         "size": _number(item, "size", 24, 240, 72),
                         "color": _color(item, "color", "#FFFFFF"),
                         "opacity": _number(item, "opacity", 0, 1, 1),
                         "animation": _choice(item, "animation", ANIMATIONS, "none")})
    if overlays:
        result["overlays"] = overlays
    frames = []
    for item in _items(value, "keyframes", 64):
        frame = {"time": _number(item, "time", 0, 86400, 0),
                 "zoom": _number(item, "zoom", 1, 3, 1),
                 "x": _number(item, "x", 0, 1, 0.5), "y": _number(item, "y", 0, 1, 0.5)}
        if frames and frame["time"] <= frames[-1]["time"]:
            raise ValueError("Motion keyframes need increasing, distinct times.")
        frames.append(frame)
    if frames:
        result["keyframes"] = frames
    if _boolean(value, "auto_zoom", False):
        result["auto_zoom"] = True
    segments = [{**_window(item), **_source(item)} for item in _items(value, "segments", 12)]
    if segments:
        result["segments"] = segments
    transition = _choice(value, "transition", frozenset({"cut", "fade", "slide"}), "cut")
    transition_duration = _number(value, "transition_duration", 0.05, 2, 0.3)
    if transition != "cut":
        result.update(transition=transition, transition_duration=transition_duration)
    tracks = []
    for item in _items(value, "tracks", 12):
        tracks.append({"kind": _choice(item, "kind", frozenset({"video", "audio"}), "video"),
                       **_window(item), **_source(item),
                       "source_start": _number(item, "source_start", 0, 86400, 0),
                       "x": _number(item, "x", 0, 1, 0.5), "y": _number(item, "y", 0, 1, 0.5),
                       "width": _number(item, "width", 0.1, 1, 0.35),
                       "volume": _number(item, "volume", 0, 2, 1),
                       "opacity": _number(item, "opacity", 0, 1, 1)})
    if tracks:
        result["tracks"] = tracks
    return result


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
    creative = {
        "animation": _choice(value, "animation", ANIMATIONS, "none"),
        "highlight_words": _boolean(value, "highlight_words", False),
        "highlight_color": _color(value, "highlight_color", "#FFD93D"),
        "emphasis_words": _text(value, "emphasis_words", limit=500),
        "emphasis_color": _color(value, "emphasis_color", "#FFD93D"),
    }
    defaults = {"animation": "none", "highlight_words": False, "highlight_color": "#FFD93D",
                "emphasis_words": "", "emphasis_color": "#FFD93D"}
    layout.update({key: item for key, item in creative.items() if item != defaults[key]})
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
        **_creative_effects(value),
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
