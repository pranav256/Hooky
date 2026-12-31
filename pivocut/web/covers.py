"""Portrait cover rendering for local Studio exports."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import subprocess

from PIL import Image, ImageDraw, ImageFont, ImageOps

from pivocut.core.lowspec import lowspec_input_args


def _font(script: bool):
    options = ("georgiai.ttf", "Georgia Italic.ttf", "DejaVuSerif-Italic.ttf", "LiberationSerif-Italic.ttf") if script else (
        "ariblk.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf")
    for name in options:
        try:
            return ImageFont.truetype(name, 210)
        except OSError:
            continue
    return ImageFont.load_default(size=210)


def _headline(image, lines, script, color, bottom, height):
    font = _font(script)
    for row, line in enumerate(reversed(lines)):
        if not line:
            continue
        left, top, right, base = font.getbbox(line)
        if right <= left or base <= top:
            continue
        mask = Image.new("L", (right - left, base - top))
        ImageDraw.Draw(mask).text((-left, -top), line, font=font, fill=255)
        width = min(970, round(mask.width * height / mask.height))
        mask = mask.resize((max(1, width), height), Image.Resampling.LANCZOS)
        if script:
            mask = mask.rotate(5, expand=True, resample=Image.Resampling.BICUBIC)
        x = (1080 - mask.width) // 2 if script else 55
        y = bottom - row * (height + 26) - mask.height
        image.paste(color, (x, y, x + mask.width, y + mask.height), mask)


def render_cover(path: Path, time: float, title: str, style: str, x: int) -> bytes:
    """Use the same PNG bytes for preview and download. Do not write into a job."""
    script = style == "script"
    print_style = style == "print"
    # Portrait exports still need horizontal room to move the crop.
    size = (1080, 875) if print_style else (1210, 2150)
    try:
        result = subprocess.run([
            "ffmpeg", "-nostdin", "-v", "error", *lowspec_input_args(),
            "-ss", f"{time:.3f}", "-i", str(path), "-map", "0:v:0", "-frames:v", "1",
            "-vf", "scale=2160:2160:force_original_aspect_ratio=decrease",
            "-f", "image2pipe", "-c:v", "png", "pipe:1",
        ], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30, check=True)
        with Image.open(BytesIO(result.stdout)) as frame:
            photo = ImageOps.fit(frame.convert("RGB"), size, centering=(x / 100, 0.5))
            if not print_style:
                offset = round(130 * x / 100)
                photo = photo.crop((offset, 115, offset + 1080, 2035))
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise RuntimeError("Cannot read this video frame") from exc

    words = title.split()
    if print_style:
        words = [word.upper() for word in words]
    if print_style or len(words) > 3:
        split = (len(words) + 1) // 2
        words = [" ".join(words[:split]), " ".join(words[split:])]
    if print_style:
        result_image = Image.new("RGB", (1080, 1920), "#b61331")
        result_image.paste(photo, (0, 655))
        _headline(result_image, [w for w in words if w], False, "#ffebce", 585, 175)
    else:
        gradient = Image.linear_gradient("L").resize(photo.size).point(lambda p: max(0, (p - 88) * 1.45))
        result_image = Image.composite(Image.new("RGB", photo.size, "#34001e" if script else "black"), photo, gradient)
        _headline(result_image, words, script, "#ffbadf" if script else "#ffb48b", 1540, 150)
    output = BytesIO()
    result_image.save(output, format="PNG")
    return output.getvalue()
