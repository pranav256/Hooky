"""Source-derived editing decisions for the automatic engine path."""
from __future__ import annotations

import math
import re
import textwrap

from .editor import validate_effects, validate_subtitle_layout
from .source_text import CueIndex, caption_words
from .subtitles import STYLES, _positive_override


def _word_cues(words: list[dict], max_words: int) -> list[dict]:
    joined = []
    for word in words:
        if joined and word["word"].startswith("-") and len(word["word"]) > 1:
            joined[-1] = {**joined[-1], "word": joined[-1]["word"] + word["word"], "end": word["end"]}
        else:
            joined.append(word)
    cues, group = [], []
    for word in joined:
        if group and word["start"] - group[-1]["end"] > 0.5:
            cues.append(group)
            group = []
        group.append(word)
        if len(group) == max_words or word["word"].rstrip('"”)').endswith((".", "?", "!")):
            cues.append(group)
            group = []
    if group:
        cues.append(group)
    return [{"start": group[0]["start"], "end": group[-1]["end"],
             "text": " ".join(w["word"] for w in group), "words": group}
            for group in cues]


def plan_edit(clip: dict, words: list[dict], *,
              phrase_cues: list[dict] | None = None, sub_style: str = "hormozi",
              source_size: tuple[int, int] | None = None) -> dict:
    """Keep narration intact and quote complete short numerical statements."""
    start, end = float(clip["start"]), float(clip["end"])
    if end <= start:
        raise ValueError("An edit needs a positive clip duration.")
    duration = end - start
    style = STYLES[sub_style]
    selected = [{**word, "start": max(start, word["start"]),
                 "end": min(end, word["end"])}
                for word in CueIndex(words).overlapping(start, end)]
    precise = phrase_cues is None and all(
        a["end"] <= b["start"] for a, b in zip(selected, selected[1:]))
    if phrase_cues is None:
        cues = _word_cues(selected, _positive_override("SUB_MAX_WORDS") or style["max_words"])
        if not precise:
            cues = [{k: v for k, v in cue.items() if k != "words"} for cue in cues]
    else:
        windows = {}
        for cue in CueIndex(phrase_cues).overlapping(start, end):
            text = cue["text"]
            if cue["start"] < start or cue["end"] > end:
                text = " ".join(w["word"] for w in CueIndex(caption_words([cue])).overlapping(
                    max(start, cue["start"]), min(end, cue["end"])))
            if text.strip():
                key = (max(start, cue["start"]), min(end, cue["end"]))
                if text not in windows.setdefault(key, []):
                    windows[key].append(text)
        cues = [{"start": a, "end": b, "text": "\n".join(texts)}
                for (a, b), texts in windows.items()]

    sentences, group = [], []
    for word in words:
        group.append(word)
        if word["word"].rstrip('"”)').endswith((".", "?", "!")):
            sentences.append(group)
            group = []
    # An unfinished sentence cannot establish a fact for a callout.
    beats = []
    limit = min(8, max(1, int(duration / 5) + 1))
    for sentence in sentences:
        if sentence[0]["start"] < start or sentence[-1]["end"] > end:
            continue
        text = " ".join(w["word"] for w in sentence)
        if len(text) > 64 or not re.search(r"\d", text):
            continue
        at = round(sentence[0]["start"] - start, 3)
        stop = min(duration, round(at + max(1.7, len(text) / 16), 3))
        if stop - at < 1.2 or (beats and at < beats[-1]["end"] + 0.12):
            continue
        beats.append({"start": at, "end": stop, "text": text,
                      "reason": "Complete numerical statement from the source"})
        if len(beats) == limit:
            break
    overlays = []
    if (clip.get("framing") == "fit" and source_size
            and all(math.isfinite(v) and v > 0 for v in source_size)
            and (1920 - min(1920, 1080 * source_size[1] / source_size[0])) / 2 >= 576):
        for beat in beats:
            rows = textwrap.wrap(beat["text"], width=8, break_long_words=False, break_on_hyphens=False)
            if len(rows) > 3 or any(len(row) > 8 for row in rows):
                continue
            overlays.append({"text": "\n".join(rows), "start": beat["start"], "end": beat["end"],
                             "x": 0.26, "y": 0.21, "size": 48,
                             "color": "#F8D568", "animation": "none"})
    effects = {"overlays": overlays, "audio_fade_in": min(0.02, duration),
               "audio_fade_out": min(0.05, duration)}
    if beats and clip.get("framing", "center") == "center":
        frames = {0.0: 1.0, duration: 1.0}
        for beat in beats:
            a, b = beat["start"], beat["end"]
            frames.update({a: 1.0, round(a + 0.25, 3): 1.055,
                           round(b - 0.25, 3): 1.055, b: 1.0})
        effects["keyframes"] = [{"time": t, "zoom": z, "x": 0.5, "y": 0.5}
                                for t, z in sorted(frames.items())]
    emphasis = " ".join(dict.fromkeys(w["word"].strip(".,!?")
                                      for w in selected if re.search(r"\d", w["word"])))
    colors = {key: "#" + value[-2:] + value[-4:-2] + value[-6:-4]
              for key, value in style.items() if key in {"primary", "secondary", "outline_color"}}
    font_size = _positive_override("SUB_FONT_SIZE") or style["font_size"]
    # Keep legacy engine font sizes in preset phrase mode outside the editor range.
    layout = validate_subtitle_layout({"font_size": font_size,
        "bold": style["bold"], "outline_width": style["outline"],
        "text_color": colors["secondary"], "outline_color": colors["outline_color"], "margin_x": 0.1,
        "margin_y": 0.16, "animation": "pop", "highlight_words": precise,
        "highlight_color": colors["primary"], "emphasis_words": emphasis[:160] if precise else "",
        "emphasis_color": colors["primary"]}) if 24 <= font_size <= 100 else None
    return {"version": 1, "timing_source": "word" if precise else "phrase",
            "beats": beats, "cues": cues, "subtitle_layout": layout,
            "effects": validate_effects(effects)}
