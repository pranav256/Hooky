"""The selective download/subtitle/render path shared by clip export and make."""
from __future__ import annotations

import asyncio
import math
import re
import subprocess
import sys
from pathlib import Path

from pivocut.config import OUTPUT_DIR
from pivocut.core.cutter import IncompleteRenderError, cut_clip
from pivocut.core.composition import (bound_effects, composition_duration, emphasis_zoom_keyframes,
                                    remap_caption_cues, validate_effect_timing)
from pivocut.core.downloader import _format_string, _pick_height, yt_dlp_auth_args
from pivocut.core.editor import clip_identity, validate_effects, validate_subtitle_layout
from pivocut.core.source_text import apply_caption_edits
from pivocut.core.subtitles import build_phrase_ass
from pivocut.core.utils import format_timestamp, get_stream_durations
from pivocut.web.analyzer import extract_youtube_id, prepare_source, extract_ranked_scenes, _caption_cues
from pivocut.web.sources import local_source, probe_video


def sanitize_folder_name(name: str, fallback: str = "video_reels") -> str:
    cleaned = re.sub(r'[\\/*?:"<>|]', '', str(name))
    return re.sub(r"\s+", " ", cleaned).strip(". ")[:60].rstrip(". ") or fallback


async def render_clip(payload: dict, job: dict, cache: Path, cues: list[dict] | None = None, *, progress_range=(0, 100)) -> str:
    def report_progress(percent: int, step: str) -> None:
        batch = (job.get("result") or {}).get("batch")
        if batch:
            batch["clip_progress"] = max(batch["clip_progress"], percent)
            step = f"Clip {batch['current']} of {batch['total']}. {step}"
        progress = int(progress_range[0] + (progress_range[1] - progress_range[0]) * percent / 100)
        job.update(progress=max(job.get("progress", 0), progress), step=step)

    url, start, end = payload["url"], payload["start"], payload["end"]
    if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
        raise ValueError("Invalid selected clip timestamps.")
    style, framing = payload["style"], payload["framing"]
    layout = validate_subtitle_layout(payload.get("subtitle_layout"))
    effects = validate_effects(payload.get("effects"))
    duration = composition_duration(start, end, effects)
    validate_effect_timing(effects, duration)
    if payload.get("draft"):
        effects = bound_effects(effects, min(10, duration))
        if not (effects or {}).get("segments"):
            end = min(end, start + 10)
        duration = composition_duration(start, end, effects)
    title = payload.get("title") or "Pivocut Reel"
    source_title = payload.get("video_title") or payload.get("source_title")
    if cues is None:
        metadata, cues = await prepare_source(url, cache, job)
        source_title = source_title or metadata.get("title", "Video")
        payload = {**payload, "source_duration": metadata.get("duration")}
    if payload.get("source_duration") and end > payload["source_duration"] + 0.05:
        raise ValueError("Clip end exceeds the source duration. Adjust its timing.")
    source_title = source_title or "Video"
    if payload.get("caption_edits") or payload.get("caption_track"):
        cues = apply_caption_edits(cues, payload.get("caption_edits", []), payload.get("caption_track"))
        if payload.get("source_duration") and any(cue["end"] > payload["source_duration"] for cue in cues):
            raise ValueError("Caption end exceeds the source duration. Adjust its timing.")
    clean_name = re.sub(r"[^\w-]", "_", title.lower())[:32].strip("_") or "clip"
    identity = clip_identity(payload, source=url)
    effects = dict(effects) if effects is not None else None
    if effects:
        for key in ("segments", "tracks"):
            if key in effects:
                effects[key] = [{key: value for key, value in item.items() if key != "source" or value != url}
                                for item in effects[key]]
    source_paths = {}
    for item in [*(effects or {}).get("segments", []), *(effects or {}).get("tracks", [])]:
        if item.get("source") and item["source"] not in source_paths:
            source_paths[item["source"]] = local_source(item["source"])
    ranges = [(item["start"], item["end"]) for item in (effects or {}).get("segments", []) if not item.get("source")]
    if not (effects or {}).get("segments"):
        ranges.append((start, end))
    ranges.extend((item["source_start"], item["source_start"] + item["end"] - item["start"])
                  for item in (effects or {}).get("tracks", []) if not item.get("source"))
    downloaded_start = math.floor(min((a for a, _ in ranges), default=start))
    downloaded_end = max((b for _, b in ranges), default=end)
    if payload.get("source_duration") and downloaded_end > payload["source_duration"] + 0.05:
        raise ValueError("A source range exceeds the source duration. Adjust its timing.")
    snippet = cache / f"snippet_{identity}.mp4"
    cache.mkdir(parents=True, exist_ok=True)
    is_local = url.startswith("local:")
    if is_local:
        snippet = local_source(url)
        downloaded_start = 0
    relative = remap_caption_cues(cues, start, end, effects)
    ass_path = None
    if relative:
        ass_file = cache / f"subs_{identity}_{style}.ass"
        draft_size = {"width": 360, "height": 640} if payload.get("draft") else {}
        phrase_ass = build_phrase_ass(relative, 0, duration, style, layout, **draft_size)
        if phrase_ass:
            ass_path = ass_file
            ass_path.write_text(phrase_ass, encoding="utf-8")
    folder = sanitize_folder_name(source_title)
    output_dir = OUTPUT_DIR / folder
    if not payload.get("draft"):
        output_dir.mkdir(parents=True, exist_ok=True)
    filename = f"reel_{clean_name}_{job['id']}_{identity}.mp4"
    output = output_dir / filename
    staged = cache / ("draft.mp4" if payload.get("draft") else filename)
    offset = start - downloaded_start
    options = {key: payload[key] for key in ("crop_x", "crop_y", "draft") if key in payload}
    if effects is not None:
        options["effects"] = {**effects}
        if not is_local:
            for key in ("segments", "tracks"):
                if key in effects:
                    rebased = []
                    for item in effects[key]:
                        item = dict(item)
                        if not item.get("source"):
                            field = "start" if key == "segments" else "source_start"
                            item[field] -= downloaded_start
                            if key == "segments":
                                item["end"] -= downloaded_start
                        rebased.append(item)
                    options["effects"][key] = rebased
        if effects.get("auto_zoom"):
            options["motion_keys"] = emphasis_zoom_keyframes(relative, layout, duration, effects)
    if source_paths:
        options["source_paths"] = source_paths
    if payload.get("draft") and framing == "fit":
        options["background_height"] = 320
    for attempt in range(2):
        if not is_local and not (snippet.exists() and snippet.stat().st_size > 1000):
            report_progress(25, "Downloading selected footage...")
            print(f"[downloader] Fetching {end - start:.2f}s section from {url}", flush=True)
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "yt_dlp", *yt_dlp_auth_args(), "--download-sections", f"*{downloaded_start}-{downloaded_end + 1}",
                "--no-playlist", "--force-keyframes-at-cuts", "-f", _format_string(_pick_height(payload.get("source_duration"))),
                "--merge-output-format", "mp4", "-o", str(snippet), "--", url,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            _, error = await process.communicate()
            if process.returncode != 0 or not snippet.exists():
                snippet.unlink(missing_ok=True)
                if not attempt:
                    print("[downloader] Section download failed; requesting fresh media links and retrying once.", flush=True)
                    continue
                raise RuntimeError(f"Section download failed: {error.decode('utf-8', errors='replace')[-500:]}")
        report_progress(75, "Encoding draft preview..." if payload.get("draft") else "Encoding vertical reel...")
        print(f"[ffmpeg] Encoding {filename} ({style}, {framing})", flush=True)
        try:
            if not is_local:
                try:
                    available = (await asyncio.to_thread(probe_video, snippet))["duration"]
                except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                    raise IncompleteRenderError(f"Downloaded section is unreadable: {exc}") from exc
                required = downloaded_end - downloaded_start
                if available < required - 0.1:
                    raise IncompleteRenderError(f"Downloaded section is too short (need {required:.3f}s, got {available:.3f}s)")
            await asyncio.to_thread(cut_clip, video_path=snippet, start=offset, end=offset + end - start, out_path=staged, ass_path=ass_path, framing=framing, **options)
            break
        except IncompleteRenderError as exc:
            if is_local or attempt:
                raise
            snippet.unlink(missing_ok=True)
            print(f"[ffmpeg] {exc}. Downloading fresh footage and retrying once.", flush=True)
    if not staged.exists() or staged.stat().st_size <= 1000:
        raise RuntimeError("FFmpeg render failed: no complete output file was created.")
    if payload.get("draft"):
        return "draft.mp4"
    staged.replace(output)
    if not is_local:
        snippet.unlink(missing_ok=True)
    return f"{folder}/{filename}"


async def render_batch(payload: dict, job: dict, cache: Path, checkpoint=None, *, prepared=None) -> list[str]:
    metadata, cues = prepared if prepared is not None else await prepare_source(payload["url"], cache, job)
    outcomes, outputs = [], []
    total = len(payload["clips"])
    base = min(95, max(35, job.get("progress", 0)))
    span = (95 - base) / total
    summary = {"processed": 0, "saved": 0, "total": total, "current": 0, "clip_progress": 0}
    job["result"] = {**(job.get("result") or {}), "clips": outcomes, "batch": summary}
    job["progress"] = base
    if checkpoint:
        checkpoint()
    for index, clip in enumerate(payload["clips"]):
        progress_range = (base + span * index, base + span * (index + 1))
        summary.update(current=index + 1, clip_progress=0)
        job.update(step=f"Exporting selected clip {index + 1}/{total}...", progress=progress_range[0])
        try:
            output = await render_clip({**clip, "source_duration": metadata.get("duration")}, job, cache / str(index), cues,
                                       progress_range=progress_range)
            streams = await asyncio.to_thread(get_stream_durations, OUTPUT_DIR / output)
            outputs.append(output)
            outcomes.append({"index": index, "title": clip["title"], "status": "completed", "output_file": output,
                             "streams": list(streams)})
            job.update(output_files=outputs[:], output_file=outputs[0])
        except Exception as exc:
            outcomes.append({"index": index, "title": clip["title"], "status": "failed", "error": str(exc)[:1000]})
            print(f"[batch] Clip {index + 1} failed: {exc}", flush=True)
        summary.update(processed=index + 1, saved=len(outputs), clip_progress=100)
        job.update(progress=progress_range[1], step=f"{index + 1}/{total} clips processed, {len(outputs)} saved")
        if checkpoint:
            checkpoint()
    failed = sum(item["status"] == "failed" for item in outcomes)
    if failed:
        raise RuntimeError(f"{failed} clips failed; {len(outputs)} finished clips remain in Output Gallery. Retry exports only unfinished clips.")
    return outputs


async def make_url(payload: dict, job: dict, cache: Path, checkpoint=None) -> list[str]:
    url = payload["target"]
    metadata, cues = await prepare_source(url, cache, job)
    duration = metadata.get("duration", 0)
    hooks = extract_ranked_scenes(cues, duration,
                                  max_clips=min(10, max(4, int(duration // 240) + 1)) if duration else 6)
    if not hooks:
        raise RuntimeError("No usable speech clips were found; analyze another source or select a clip manually.")
    job["result"] = {
        "status": "success", "url": url, "video_title": metadata.get("title", "Video"),
        "video_id": metadata.get("id") or extract_youtube_id(url), "duration_fmt": format_timestamp(duration),
        "recommended_framing": payload["framing"], "recommended_style": payload["style"],
        "source_width": metadata.get("width"), "source_height": metadata.get("height"),
        "hooks": [{**hook, "duration": f"{hook['end'] - hook['start']:.1f}s",
                   "cues": _caption_cues(cues, hook["start"], hook["end"])} for hook in hooks],
    }
    job["status"] = "running"
    clips = [{**payload, "url": url, "start": hook["start"], "end": hook["end"],
              "title": hook["title"], "video_title": metadata.get("title", "Video")}
             for hook in hooks]
    return await render_batch({"url": url, "clips": clips}, job, cache, checkpoint,
                              prepared=(metadata, cues))
