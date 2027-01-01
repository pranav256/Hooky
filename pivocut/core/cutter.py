"""Render selected windows as Instagram-ready vertical clips.

The lean renderer deliberately has one visual path: every clip is cut from the
master, center-cropped to 1080x1920, and encoded as high-quality H.264 with
AAC audio. The optional ASS file is burned in during that same encode.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from uuid import uuid4
from pathlib import Path

from ..config import AUDIO_NORMALIZATION, CLIP_HEIGHT, CLIP_WIDTH, OUTPUT_DIR, TARGET_FPS
from .editor import DEFAULT_SUBTITLE_LAYOUT, validate_effects, validate_subtitle_layout
from .lowspec import (AUDIO_BITRATE, X264_CRF, X264_PRESET,
                      lowspec_encode_args, lowspec_input_args)
from .source_text import CueIndex, validate_caption_edits
from .subtitles import (build_ass, build_phrase_ass, words_to_captions,
                        _positive_override, FONT_OVERRIDE, STYLES)
from .utils import format_timestamp, has_audio, vertical_crop_filter, get_stream_durations
from .checkpoints import atomic_json, digest, file_revision, source_id, clip_id


def _subtitles_filter(ass_path: Path) -> str:
    """Return an ffmpeg subtitles filter with a safely escaped filename."""
    escaped = str(ass_path).replace("\\", "\\\\")
    for char in ("'", ":", ",", "[", "]"):
        escaped = escaped.replace(char, "\\" + char)
    return f"subtitles=filename='{escaped}'"


def _drawtext_path(path: Path) -> str:
    escaped = path.as_posix()
    for char in ("'", ":", ",", "[", "]", ";"):
        escaped = escaped.replace(char, "\\" + char)
    return escaped


def _drawtext_fontfile(bold: bool = False) -> str:
    if os.name == "nt":
        fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        candidates = ("arialbd.ttf", "arial.ttf") if bold else ("arial.ttf",)
        for name in candidates:
            font = fonts / name
            if font.is_file():
                return f"fontfile='{_drawtext_path(font)}':"
    return ""


def _effect_number(value: float) -> str:
    return f"{float(value):.6f}".rstrip("0").rstrip(".")


_VIDEO_ARGS = [
    "-r", str(TARGET_FPS),
    "-c:v", "libx264",
    "-preset", X264_PRESET,
    "-crf", X264_CRF,
    "-pix_fmt", "yuv420p",
    "-profile:v", "high",
    "-level:v", "4.1",
    "-video_track_timescale", "15360",
    *lowspec_encode_args(),
]


def _ffmpeg_error(result: subprocess.CompletedProcess[str], action: str,
                  name: str) -> RuntimeError:
    detail = (result.stderr or "")[-2000:]
    print(f"[clip] ffmpeg error ({action}):\n{detail}", file=sys.stderr)
    return RuntimeError(f"ffmpeg failed for {name}")


class IncompleteRenderError(RuntimeError):
    """A successful FFmpeg process did not produce a complete clip."""


def _run_filter_command(cmd: list[str], option: str) -> subprocess.CompletedProcess[str]:
    position = cmd.index(option)
    graph = cmd[position + 1]
    if len(graph) <= 12000:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    output = Path(cmd[-1])
    path = output.with_name(f".{uuid4().hex}.filters")
    name, fallback = (("filter:v", "-filter_script:v") if option == "-vf" else
                      ("filter_complex", "-filter_complex_script"))
    cmd[position:position+2] = [f"-/{name}", str(path)]
    try:
        path.write_text(graph, encoding="utf-8")
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        if result.returncode and not output.exists() and f"Unrecognized option '/{name}'" in (result.stderr or ""):
            cmd[position] = fallback
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        return result
    finally:
        path.unlink(missing_ok=True)


def _primary_video_filters(fx: dict, duration: float, draft: bool, motion_keys: list[dict] | None) -> str:
    from .composition import motion_filter

    if motion_keys is not None:
        if not isinstance(motion_keys, list) or len(motion_keys) > 32768:
            raise ValueError("Resolved motion exceeds the supported envelope size.")
        from .editor import _number

        previous = -1.0
        resolved = []
        for frame in motion_keys:
            if not isinstance(frame, dict):
                raise ValueError("Resolved motion keyframes must be objects.")
            time = _number(frame, "time", 0, duration, 0)
            if time <= previous:
                raise ValueError("Resolved motion keyframes need increasing times.")
            previous = time
            item = {"time": time}
            for key, low, high in (("zoom", 1, 3), ("x", 0, 1), ("y", 0, 1)):
                item[key] = _number(frame, key, low, high, 0.5 if key != "zoom" else 1)
            resolved.append(item)
        if resolved:
            fx = {**fx, "keyframes": resolved}
    vf = ""
    if fx["zoom"] != 1 and not fx.get("keyframes"):
        zoom_width = max(2, round(CLIP_WIDTH * fx["zoom"] / 2) * 2)
        zoom_height = max(2, round(CLIP_HEIGHT * fx["zoom"] / 2) * 2)
        vf += f",scale={zoom_width}:{zoom_height}:flags=bicubic,crop={CLIP_WIDTH}:{CLIP_HEIGHT}"
    if draft:
        vf += ",scale=360:640"
    vf += motion_filter(fx, 360 if draft else CLIP_WIDTH, 640 if draft else CLIP_HEIGHT, 24 if draft else TARGET_FPS)
    if fx["brightness"] != 0 or fx["contrast"] != 1 or fx["saturation"] != 1:
        vf += (f",eq=brightness={_effect_number(fx['brightness'])}"
               f":contrast={_effect_number(fx['contrast'])}"
               f":saturation={_effect_number(fx['saturation'])}")
    fade_in = min(fx["video_fade_in"], duration)
    fade_out = min(fx["video_fade_out"], duration)
    if fade_in > 0:
        vf += f",fade=t=in:st=0:d={fade_in:.3f}"
    if fade_out > 0:
        vf += f",fade=t=out:st={max(0.0, duration - fade_out):.3f}:d={fade_out:.3f}"
    return vf


def cut_clip(video_path: Path, start: float, end: float, out_path: Path,
              ass_path: Path | None = None, framing: str = "center",
              background_height: int = 0, label: str = "", *,
              crop_x: float = 0.5, crop_y: float = 0.5, draft: bool = False,
              effects: dict | None = None, source_paths: dict[str, Path] | None = None,
              motion_keys: list[dict] | None = None) -> Path:
    """Render ``[start, end]`` from the master as a centered 9:16 Reel."""
    if end <= start:
        raise ValueError("clip end must be greater than clip start")
    duration = end - start
    fx = validate_effects(effects)
    if fx and (fx.get("segments") or fx.get("tracks")):
        from .composition import render_composition

        out_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="pivocut-compose-", dir=out_path.parent) as directory:
            composed, composed_duration = render_composition(
                video_path, start, end, Path(directory) / "composition.mp4", framing=framing,
                crop_x=crop_x, crop_y=crop_y, draft=draft, effects=fx, source_paths=source_paths,
                motion_keys=motion_keys,
            )
            final_effects = {key: fx[key] for key in ("text_overlay", "text_position", "overlays") if key in fx}
            return cut_clip(composed, 0, composed_duration, out_path, ass_path, framing="center",
                            label=label, draft=draft, effects=final_effects)
    if fx is None and motion_keys is not None:
        fx = validate_effects({})
    if fx:
        from .composition import validate_effect_timing

        validate_effect_timing(fx, duration)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    vf = vertical_crop_filter(framing, background_height, crop_x, crop_y)
    if fx:
        vf = "setpts=PTS-STARTPTS," + vf + _primary_video_filters(fx, duration, draft, motion_keys)
    elif draft:
        vf += ",scale=360:640"
    vf += ",setsar=1"
    if ass_path is not None:
        vf += f",{_subtitles_filter(ass_path)}"
    if label:
        # The parts renderer supplies only a numeric series label, not source text.
        if not all(char.isdigit() or char in "Part /" for char in label):
            raise ValueError("Unsupported part label")
        vf += (f",drawtext={_drawtext_fontfile()}text='{label}':fontsize=64:fontcolor=white:"
               "borderw=3:bordercolor=black:x=(w-tw)/2:y=h*0.08")
    overlay_path: Path | None = None
    overlay_ass = ""
    if fx and (fx["text_overlay"].strip() or fx.get("overlays")):
        overlay_path = out_path.with_name(f".{out_path.stem}.{uuid4().hex}.ass")
        overlay_ass = build_phrase_ass(
            [{"start": 0, "end": duration, "text": fx["text_overlay"]}], 0, duration, "clean",
            {**DEFAULT_SUBTITLE_LAYOUT, "position": fx["text_position"]},
            width=360 if draft else CLIP_WIDTH, height=640 if draft else CLIP_HEIGHT,
        )
        if fx.get("overlays"):
            from .subtitles import build_overlay_ass

            timed_ass = build_overlay_ass(fx["overlays"], duration, width=360 if draft else CLIP_WIDTH,
                                         height=640 if draft else CLIP_HEIGHT)
            if overlay_ass:
                overlay_ass += "\n".join(line for line in timed_ass.splitlines() if line.startswith("Dialogue:")) + "\n"
            else:
                overlay_ass = timed_ass
        vf += f",{_subtitles_filter(overlay_path)}"

    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        *lowspec_input_args(),
        "-ss", f"{max(0.0, start):.3f}", "-i", str(video_path),
        "-t", f"{duration:.3f}",
        "-map", "0:v:0", "-vf", vf,
        *(_VIDEO_ARGS if not draft else ["-r", "24", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p", *lowspec_encode_args()]),
        "-movflags", "+faststart",
    ]
    require_audio = has_audio(video_path)
    if require_audio:
        cmd += [
            "-map", "0:a:0?",
            "-c:a", "aac", "-b:a", AUDIO_BITRATE,
            "-ar", "44100", "-ac", "2",
        ]
        audio_filters = ["asetpts=PTS-STARTPTS"] if fx else []
        if AUDIO_NORMALIZATION:
            audio_filters.append("loudnorm=I=-14:TP=-1.0:LRA=9")
        if fx:
            if fx["audio_volume"] != 1:
                audio_filters.append(f"volume={_effect_number(fx['audio_volume'])}")
            audio_in = min(fx["audio_fade_in"], duration)
            audio_out = min(fx["audio_fade_out"], duration)
            if audio_in > 0:
                audio_filters.append(f"afade=t=in:st=0:d={audio_in:.3f}")
            if audio_out > 0:
                audio_filters.append(f"afade=t=out:st={max(0.0, duration - audio_out):.3f}:d={audio_out:.3f}")
        if audio_filters:
            cmd += ["-af", ",".join(audio_filters)]
    temporary = out_path.with_name(f".{out_path.stem}.{uuid4().hex}.tmp.mp4")
    cmd.append(str(temporary))

    print(f"[clip] Cutting {format_timestamp(start)} -> "
          f"{format_timestamp(end)} ({duration:.1f}s)"
          f"{' +subs' if ass_path else ''} ...")
    try:
        if overlay_path is not None:
            overlay_path.write_text(overlay_ass, encoding="utf-8", newline="\n")
        result = _run_filter_command(cmd, "-vf")
        if result.returncode != 0:
            raise _ffmpeg_error(result, "render", out_path.name)
        if not temporary.exists() or not _valid_render(temporary, duration, require_audio=require_audio):
            try:
                observed = ", ".join(f"{kind} {seconds:.3f}s" for kind, seconds in get_stream_durations(temporary).items())
                detail = f"expected {duration:.3f}s, got {observed or 'no media streams'}"
            except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                detail = f"could not verify output: {exc}"
            if result.stderr:
                print(f"[clip] ffmpeg output:\n{result.stderr[-2000:]}", file=sys.stderr)
            raise IncompleteRenderError(f"ffmpeg produced incomplete output for {out_path.name} ({detail})")
        temporary.replace(out_path)
    finally:
        temporary.unlink(missing_ok=True)
        if overlay_path is not None:
            overlay_path.unlink(missing_ok=True)
    print(f"[clip] Saved {out_path.name} "
          f"({out_path.stat().st_size / (1024 * 1024):.1f} MB)")
    return out_path


def encoding_profile() -> dict:
    """Cache identity shared by single-window clips and multi-window parts."""
    return {"video_args": _VIDEO_ARGS, "audio_bitrate": AUDIO_BITRATE,
            "audio_normalization": AUDIO_NORMALIZATION, "font": FONT_OVERRIDE,
            "canvas": [CLIP_WIDTH, CLIP_HEIGHT],
            **{name: size for name in ("SUB_FONT_SIZE", "SUB_MAX_WORDS")
               if (size := _positive_override(name))}}


def make_cover(video_path: Path, timestamp: float, out_path: Path,
               framing: str = "center") -> Path:
    """Generate a 1080x1920 JPEG cover from the master."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        *lowspec_input_args(),
        "-ss", f"{max(0.0, timestamp):.3f}", "-i", str(video_path),
        "-frames:v", "1", "-vf", vertical_crop_filter(framing),
        "-q:v", "3", str(out_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise _ffmpeg_error(result, "cover", out_path.name)
    return out_path


def _load_render_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _valid_render(path: Path, duration: float, *, require_audio: bool = False) -> bool:
    try:
        streams = get_stream_durations(path)
        return (path.stat().st_size > 0 and "video" in streams
                and (not require_audio or "audio" in streams)
                and all(abs(seconds - duration) < 0.5 for seconds in streams.values()))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return False


def cut_all_clips(video_path: Path, clips: list[dict], output_dir: Path | None = None,
                  make_covers: bool = True, words: list[dict] | None = None,
                  sub_style: str = "hormozi") -> list[dict]:
    """Render all selected windows from ``video_path`` using the master file.

    ``words`` are global source-time word timings. They are converted to a
    local ASS timeline for each selected window before being burned in.
    """
    output_dir = output_dir or OUTPUT_DIR
    output_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []
    source_signature = file_revision(video_path)
    render_state_path = output_dir / "render_state.json"
    render_state = _load_render_state(render_state_path)
    transcript = CueIndex(words or [])

    for i, clip in enumerate(clips, start=1):
        start, end = float(clip["start"]), float(clip["end"])
        selected_words = transcript.overlapping(start, end)
        edit = clip.get("edit")
        effects, layout, cues, paths = None, None, None, {}
        duration = end - start
        if edit is not None:
            from .composition import composition_duration, remap_caption_cues, validate_effect_timing

            if not isinstance(edit, dict):
                raise ValueError("A clip edit must be an object.")
            effects = validate_effects(edit.get("effects"))
            duration = composition_duration(start, end, effects)
            validate_effect_timing(effects or {}, duration)
            layout = validate_subtitle_layout(edit.get("subtitle_layout"))
            if "cues" in edit:
                cues = validate_caption_edits(edit["cues"], max_phrases=max(200, len(words or [])))
                if any(c["start"] < start or c["end"] > start + duration + 0.001 for c in cues):
                    raise ValueError("Caption timing extends beyond the composition.")
            elif layout is not None or (effects or {}).get("segments"):
                relative = remap_caption_cues(words_to_captions(words or []), start, end, effects)
                cues = words_to_captions([{**w, "start": start + w["start"],
                                           "end": start + w["end"]}
                                          for cue in relative for w in cue.get("words", [])])
            sources = edit.get("source_paths", {})
            if not isinstance(sources, dict):
                raise ValueError("Composition sources must be a local path mapping.")
            for item in [*(effects or {}).get("segments", []), *(effects or {}).get("tracks", [])]:
                key = item.get("source", "")
                if key:
                    if key not in sources or not isinstance(sources[key], (str, Path)):
                        raise ValueError("A composition source is unavailable. Relink the imported media.")
                    paths[key] = Path(sources[key])
        identity = clip.get("clip_id") or clip_id(source_id(video_path), start, end)
        signature = {
            "version": 4, **source_signature,
            "start": round(start, 3), "end": round(end, 3),
            "framing": clip.get("framing", "center"),
            "sub_style": STYLES[sub_style],
            "words": digest(selected_words) if selected_words else "",
            **encoding_profile(),
        }
        if edit is not None:
            signature["edit"] = {"version": 1, "effects": effects, "layout": layout,
                "cues": cues, "sources": {key: file_revision(path) for key, path in paths.items()}}
        stem = f"reel_{identity}_{digest(signature)[:8]}"
        clip_path = output_dir / f"{stem}.mp4"
        cover_path = output_dir / f"{stem}_cover.jpg"
        ass_path: Path | None = None
        if words or cues:
            ass_text = (build_phrase_ass(cues, start, start + duration, sub_style, layout)
                        if cues is not None else build_ass(selected_words, start, end, sub_style))
            if ass_text:
                ass_path = output_dir / f"{stem}.ass"
                ass_path.write_text(ass_text, encoding="utf-8")

        segments = (effects or {}).get("segments") or [{}]
        media_paths = {"": video_path, **paths}
        audio_sources = {item.get("source", "")
                         for item in [*segments, *(effects or {}).get("tracks", [])]}
        cached = render_state.get(stem, {})
        can_resume = (cached.get("signature") == signature
                      and _valid_render(clip_path, duration, require_audio=any(
                          has_audio(media_paths[key]) for key in audio_sources)))
        if not can_resume:
            framing = clip.get("framing", "center")
            cut_kwargs = {"ass_path": ass_path, "framing": framing}
            if effects is not None:
                cut_kwargs["effects"] = effects
            if paths:
                cut_kwargs["source_paths"] = paths
            if framing == "fit":
                cut_kwargs["background_height"] = 480
            cut_clip(video_path, start, end, clip_path, **cut_kwargs)
            # Commit video completion before optional cover work so it can resume independently.
            render_state[stem] = {"signature": signature}
            atomic_json(render_state_path, render_state)
        else:
            print(f"[clip] Reusing completed {clip_path.name}")
        entry: dict = {
            "index": i, "clip_id": identity,
            "start": start,
            "end": end,
            "reason": clip.get("reason", ""),
            "framing": clip.get("framing", "center"),
            "path": clip_path,
            "subtitled": bool(ass_path),
        }

        if make_covers:
            try:
                if not (can_resume and cover_path.exists() and cover_path.stat().st_size > 0):
                    make_cover(clip_path if edit is not None else video_path,
                               min(0.4, duration / 2) if edit is not None else start + 0.4,
                               cover_path, framing="center" if edit is not None else clip.get("framing", "center"))
                entry["cover"] = cover_path
            except RuntimeError as exc:
                print(f"[cover] Skipping cover: {exc}", file=sys.stderr)
                entry["cover"] = None
        else:
            entry["cover"] = None
        results.append(entry)
    return results

