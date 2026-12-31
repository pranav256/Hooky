"""Clip-relative edit timing and local media composition."""
from __future__ import annotations

from pathlib import Path

from .editor import validate_effects


def composition_duration(start: float, end: float, effects: dict | None = None) -> float:
    segments = (effects or {}).get("segments", [])
    return sum(item["end"] - item["start"] for item in segments) if segments else end - start


def validate_effect_timing(effects: dict | None, duration: float) -> None:
    if duration <= 0:
        raise ValueError("Composition needs a positive duration.")
    for key in ("overlays", "tracks"):
        if any(item["end"] > duration + 0.000001 for item in (effects or {}).get(key, [])):
            raise ValueError(f"A {key[:-1]} extends beyond the composition. Adjust its timing.")
    if any(item["time"] > duration + 0.000001 for item in (effects or {}).get("keyframes", [])):
        raise ValueError("A motion keyframe extends beyond the composition.")


def bound_effects(effects: dict | None, duration: float) -> dict | None:
    if effects is None:
        return None
    bounded = dict(effects)
    for key in ("overlays", "tracks"):
        if key in bounded:
            bounded[key] = [{**item, "end": min(duration, item["end"])}
                            for item in bounded[key] if item["start"] < duration]
    if "keyframes" in bounded:
        frames = bounded["keyframes"]
        bounded["keyframes"] = [dict(item) for item in frames if item["time"] < duration]
        if frames and frames[-1]["time"] >= duration:
            bounded["keyframes"].append({"time": duration, **motion_at(effects, duration)})
    if "segments" in bounded:
        segments, remaining = [], duration
        for item in bounded["segments"]:
            if remaining <= 0:
                break
            length = min(remaining, item["end"] - item["start"])
            segments.append({**item, "end": item["start"] + length})
            remaining -= length
        bounded["segments"] = segments
    return bounded


def remap_caption_cues(cues: list[dict], start: float, end: float,
                       effects: dict | None = None) -> list[dict]:
    segments = (effects or {}).get("segments") or [{"start": start, "end": end}]
    result, offset = [], 0.0
    for segment in segments:
        if not segment.get("source"):
            for cue in cues:
                a, b = max(cue["start"], segment["start"]), min(cue["end"], segment["end"])
                if b <= a:
                    continue
                mapped = {**cue, "start": offset + (a - segment["start"]),
                          "end": offset + (b - segment["start"])}
                if cue.get("words"):
                    kept = [(index, word) for index, word in enumerate(cue["words"])
                            if word["end"] > a and word["start"] < b]
                    mapped["words"] = [{**word, "start": offset + (max(a, word["start"]) - segment["start"]),
                                        "end": offset + (min(b, word["end"]) - segment["start"])}
                                       for _, word in kept]
                    indices = cue.get("_word_indices", list(range(len(cue["words"]))))
                    mapped["_word_indices"] = [indices[index] for index, _ in kept]
                result.append(mapped)
        offset += segment["end"] - segment["start"]
    return sorted(result, key=lambda item: (item["start"], item["end"]))


def motion_at(effects: dict, time: float) -> dict:
    frames = effects.get("keyframes", [])
    if not frames:
        return {"zoom": effects.get("zoom", 1), "x": 0.5, "y": 0.5}
    if time <= frames[0]["time"]:
        return {key: frames[0][key] for key in ("zoom", "x", "y")}
    for left, right in zip(frames, frames[1:]):
        if time <= right["time"]:
            amount = (time - left["time"]) / (right["time"] - left["time"])
            return {key: left[key] + (right[key] - left[key]) * amount for key in ("zoom", "x", "y")}
    return {key: frames[-1][key] for key in ("zoom", "x", "y")}


def emphasis_zoom_keyframes(cues: list[dict], layout: dict | None, duration: float,
                            effects: dict | None = None) -> list[dict]:
    from .source_text import validate_caption_words
    from .subtitles import emphasis_tokens

    effects = effects or {}
    emphasis = emphasis_tokens((layout or {}).get("emphasis_words", ""))
    pulses = []
    for cue in cues:
        text = cue["text"] if "_word_indices" not in cue else " ".join(word["word"] for word in cue.get("words", []))
        for word in validate_caption_words(cue.get("words", []), cue["start"], cue["end"], text):
            if emphasis_tokens(word["word"]) & emphasis:
                pulses.append((max(0, word["start"] - 0.1), word["start"], word["end"], min(duration, word["end"] + 0.18)))
                if len(pulses) > 4096:
                    raise ValueError("Automatic zoom supports up to 4096 timed emphasis words. Use fewer emphasis terms or split the composition.")
    times = {0.0, duration}
    times.update(frame["time"] for frame in effects.get("keyframes", []) if frame["time"] < duration)
    times.update(time for pulse in pulses for time in pulse)
    def boost_at(pulse: tuple, time: float) -> float:
        a, b, c, d = pulse
        if time < a or time > d:
            return 0.0
        amount = (time-a)/(b-a) if time < b and b > a else (d-time)/(d-c) if time > c and d > c else 1
        return max(0, min(1, amount)) * 0.25

    result = []
    pending = iter(sorted(pulses))
    following = next(pending, None)
    active = []
    knots = sorted(times)
    for index, time in enumerate(knots):
        while following is not None and following[0] <= time:
            active.append(following)
            following = next(pending, None)
        active = [pulse for pulse in active if pulse[3] >= time]
        stop = knots[index+1] if index+1 < len(knots) else time
        points = [time, stop]
        if stop > time and active:
            lines = {0.0: 0.0}
            for pulse in active:
                left, right = boost_at(pulse, time), boost_at(pulse, stop)
                slope = (right-left)/(stop-time)
                lines[slope] = max(lines.get(slope, -float("inf")), left-slope*time)
            hull = []
            for slope, intercept in sorted(lines.items()):
                crossing = -float("inf")
                while hull:
                    crossing = (hull[-1][1]-intercept)/(slope-hull[-1][0])
                    if crossing > hull[-1][2]:
                        break
                    hull.pop()
                hull.append((slope, intercept, crossing if hull else -float("inf")))
            points.extend(crossing for _, _, crossing in hull if time < crossing < stop)
            pieces = sorted(set(points))
            for left, right in zip(pieces, pieces[1:]):
                zoom_left = motion_at(effects, left)["zoom"] + max(boost_at(pulse, left) for pulse in active)
                zoom_right = motion_at(effects, right)["zoom"] + max(boost_at(pulse, right) for pulse in active)
                if (zoom_left-3)*(zoom_right-3) < 0:
                    points.append(left+(3-zoom_left)*(right-left)/(zoom_right-zoom_left))
        for point in sorted(set(points)):
            if point == stop and point != time:
                continue
            state = motion_at(effects, point)
            boost = max((boost_at(pulse, point) for pulse in active), default=0.0)
            result.append({"time": point, **state, "zoom": min(3, state["zoom"]+boost)})
            if len(result) > 32768:
                raise ValueError("Automatic zoom is too complex. Use fewer emphasis terms or split the composition.")
    return result


def motion_filter(effects: dict, width: int, height: int, fps: int) -> str:
    frames = effects.get("keyframes", [])
    if not frames:
        return ""
    def expression(key: str) -> str:
        def interval(first: int, last: int) -> str:
            if first == last:
                left, right = frames[first], frames[first + 1]
                return f"{left[key]}+({right[key]}-{left[key]})*max(0,min(1,(it-{left['time']})/{right['time']-left['time']}))"
            middle = (first + last) // 2
            return f"if(lt(it,{frames[middle+1]['time']}),{interval(first,middle)},{interval(middle+1,last)})"
        return interval(0, len(frames)-2) if len(frames) > 1 else str(frames[0][key])
    return (f",fps={fps},zoompan=z='{expression('zoom')}':d=1:"
            f"x='max(0,min(iw-iw/zoom,iw*({expression('x')})-iw/zoom/2))':"
            f"y='max(0,min(ih-ih/zoom,ih*({expression('y')})-ih/zoom/2))':s={width}x{height}:fps={fps}")


def render_composition(video_path: Path, start: float, end: float, out_path: Path, *,
                       framing: str, crop_x: float, crop_y: float, draft: bool,
                       effects: dict, source_paths: dict[str, Path] | None = None,
                       motion_keys: list[dict] | None = None) -> tuple[Path, float]:
    from .cutter import (_VIDEO_ARGS, _ffmpeg_error, _primary_video_filters, _run_filter_command,
                         _valid_render, IncompleteRenderError)
    from .lowspec import AUDIO_BITRATE
    from .utils import get_stream_durations, has_audio, vertical_crop_filter

    fx = validate_effects(effects)
    duration = composition_duration(start, end, fx)
    validate_effect_timing(fx, duration)
    primary = _primary_video_filters(fx, duration, draft, motion_keys)
    segments = fx.get("segments") or [{"start": start, "end": end}]
    paths = {"": video_path, **(source_paths or {})}
    for source in {item.get("source", "") for item in [*segments, *fx.get("tracks", [])]}:
        if source not in paths or not paths[source].is_file():
            raise ValueError("A composition source is unavailable. Relink the imported media.")
    for item in [*segments, *fx.get("tracks", [])]:
        source = paths[item.get("source", "")]
        streams = get_stream_durations(source)
        length = item["end"] - item["start"]
        stop = item["end"] if item in segments else item.get("source_start", 0) + length
        stream = "audio" if item.get("kind") == "audio" else "video"
        if streams.get(stream, 0) + 0.05 < stop:
            raise ValueError(f"A composition source has insufficient {stream} for the selected range.")
    width, height, fps = (360, 640, 24) if draft else (1080, 1920, 30)
    inputs, filters, audio = [], [], []
    require_audio = any(has_audio(paths[item.get("source", "")]) for item in [*segments, *fx.get("tracks", [])])
    for index, segment in enumerate(segments):
        length = segment["end"] - segment["start"]
        inputs += ["-ss", str(segment["start"]), "-t", str(length), "-i", str(paths[segment.get("source", "")])]
        video = (f"[{index}:v]setpts=PTS-STARTPTS,{vertical_crop_filter(framing, 0, crop_x, crop_y)},"
                 f"scale={width}:{height},setsar=1,fps={fps},format=yuv420p")
        for label in ("a", "b", "bg", "fg"):
            video = video.replace(f"[{label}]", f"[{label}{index}]")
        half = min(fx.get("transition_duration", 0.3) / 2, length / 2)
        if fx.get("transition") == "fade":
            if index:
                video += f",fade=t=in:st=0:d={half}"
            if index + 1 < len(segments):
                video += f",fade=t=out:st={length - half}:d={half}"
        if fx.get("transition") == "slide":
            x = str(width)
            if index:
                x = f"if(lt(t,{half}),{width}*t/{half},{x})"
            if index + 1 < len(segments):
                x = f"if(gt(t,{length-half}),{width}+{width}*(t-{length-half})/{half},{x})"
            video += f",pad={width*3}:{height}:{width}:0:black,crop={width}:{height}:x='{x}':y=0"
        filters.append(video + f"[v{index}]")
        if require_audio:
            if has_audio(paths[segment.get("source", "")]):
                filters.append(f"[{index}:a]asetpts=PTS-STARTPTS,aresample=44100,aformat=channel_layouts=stereo,apad,atrim=duration={length}[a{index}]")
            else:
                filters.append(f"anullsrc=r=44100:cl=stereo,atrim=duration={length}[a{index}]")
    concatenate = "".join(f"[v{index}]" + (f"[a{index}]" if require_audio else "") for index in range(len(segments)))
    filters.append(concatenate + f"concat=n={len(segments)}:v=1:a={1 if require_audio else 0}[base]" + ("[original]" if require_audio else ""))
    current = "base"
    if primary:
        filters.append(f"[base]{primary.removeprefix(',')}[primary]")
        current = "primary"
    if require_audio:
        original_fx = f"[original]volume={fx['audio_volume']}"
        if fx["audio_fade_in"]:
            original_fx += f",afade=t=in:st=0:d={min(duration, fx['audio_fade_in'])}"
        if fx["audio_fade_out"]:
            fade = min(duration, fx["audio_fade_out"])
            original_fx += f",afade=t=out:st={duration-fade}:d={fade}"
        filters.append(original_fx + "[original_fx]")
        audio.append("original_fx")
    for number, track in enumerate(fx.get("tracks", [])):
        index = len(segments) + number
        length = track["end"] - track["start"]
        inputs += ["-ss", str(track["source_start"]), "-t", str(length), "-i", str(paths[track.get("source", "")])]
        if track["kind"] == "video":
            filters.append(f"[{index}:v]setpts=PTS-STARTPTS+{track['start']}/TB,scale={max(2,round(width*track['width']/2)*2)}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,format=rgba,colorchannelmixer=aa={track['opacity']}[track{number}]")
            filters.append(f"[{current}][track{number}]overlay=x='max(0,min(W-w,W*{track['x']}-w/2))':y='max(0,min(H-h,H*{track['y']}-h/2))':enable='gte(t,{track['start']})*lt(t,{track['end']})':eof_action=pass[next{number}]")
            current = f"next{number}"
        if track["kind"] == "audio" or has_audio(paths[track.get("source", "")]):
            delay = round(track["start"] * 1000)
            filters.append(f"[{index}:a]asetpts=PTS-STARTPTS,aresample=44100,aformat=channel_layouts=stereo,volume={track['volume']},adelay={delay}|{delay}[audio{number}]")
            audio.append(f"audio{number}")
    if require_audio:
        filters.append("".join(f"[{item}]" for item in audio) + f"amix=inputs={len(audio)}:duration=longest:normalize=0,alimiter=limit=0.98:latency=1,apad,atrim=duration={duration}[mixed]")
    command = ["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(filters), "-map", f"[{current}]", "-t", str(duration), *_VIDEO_ARGS]
    if require_audio:
        command += ["-map", "[mixed]", "-c:a", "aac", "-b:a", AUDIO_BITRATE, "-ar", "44100", "-ac", "2"]
    command.append(str(out_path))
    result = _run_filter_command(command, "-filter_complex")
    if result.returncode:
        raise _ffmpeg_error(result, "compose", out_path.name)
    if not _valid_render(out_path, duration, require_audio=require_audio):
        raise IncompleteRenderError("Composition did not preserve the required media duration.")
    return out_path, duration
