"""Probe media and build compact previews (a frame grid for videos) to send for analysis."""
from __future__ import annotations

import io
import json
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

try:  # optional HEIC support
    import pillow_heif

    pillow_heif.register_heif_opener()
except ImportError:  # pragma: no cover
    pass


@dataclass
class Probe:
    duration: float | None = None
    width: int | None = None
    height: int | None = None
    created: datetime | None = None
    has_audio: bool = False


def _run(cmd: list[str], timeout: int = 120) -> bytes:
    return subprocess.run(cmd, capture_output=True, check=True, timeout=timeout).stdout


def probe_video(path: Path) -> Probe:
    out = _run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    info = json.loads(out)
    p = Probe()
    fmt = info.get("format", {})
    if fmt.get("duration"):
        p.duration = float(fmt["duration"])
    for s in info.get("streams", []):
        if s.get("codec_type") == "video" and p.width is None:
            p.width, p.height = s.get("width"), s.get("height")
            rot = _rotation(s)
            if rot in (90, 270) and p.width and p.height:
                p.width, p.height = p.height, p.width
        if s.get("codec_type") == "audio":
            p.has_audio = True
    ct = (fmt.get("tags") or {}).get("creation_time")
    if ct:
        try:
            p.created = datetime.fromisoformat(ct.replace("Z", "+00:00"))
        except ValueError:
            pass
    return p


def _rotation(stream: dict) -> int:
    rot = (stream.get("tags") or {}).get("rotate")
    if rot is None:
        for sd in stream.get("side_data_list", []) or []:
            if "rotation" in sd:
                rot = sd["rotation"]
    try:
        return abs(int(float(rot))) % 360 if rot is not None else 0
    except ValueError:
        return 0


def _grab_frame(path: Path, t: float, width: int) -> Image.Image | None:
    try:
        data = _run([
            "ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1",
            "-vf", f"scale={width}:-2", "-f", "image2pipe", "-vcodec", "mjpeg", "-",
        ], timeout=60)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None
    if not data:
        return None
    return Image.open(io.BytesIO(data)).convert("RGB")


def video_contact_sheet(path: Path, duration: float | None, frames: int = 6, tile_width: int = 512) -> Image.Image:
    """Grab `frames` evenly spaced frames and lay them out in a grid with timestamps."""
    duration = duration or 1.0
    times = [duration * (i + 0.5) / frames for i in range(frames)]
    tiles = [(t, img) for t in times if (img := _grab_frame(path, t, tile_width)) is not None]
    if not tiles:
        raise RuntimeError("could not decode any frame")
    cols = 3 if len(tiles) > 4 else 2 if len(tiles) > 1 else 1
    rows = -(-len(tiles) // cols)
    tw = max(img.width for _, img in tiles)
    th = max(img.height for _, img in tiles)
    sheet = Image.new("RGB", (cols * tw, rows * th), "black")
    draw = ImageDraw.Draw(sheet)
    for i, (t, img) in enumerate(tiles):
        x, y = (i % cols) * tw, (i // cols) * th
        sheet.paste(img, (x, y))
        label = f"{int(t // 60)}:{int(t % 60):02d}"
        draw.rectangle([x, y, x + 52, y + 18], fill="black")
        draw.text((x + 4, y + 3), label, fill="white")
    return sheet


def open_image(path: Path) -> Image.Image:
    try:
        img = Image.open(path)
        img = ImageOps.exif_transpose(img)
        return img.convert("RGB")
    except Exception:
        # e.g. HEIC without pillow-heif: let ffmpeg decode it
        data = _run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1",
                     "-f", "image2pipe", "-vcodec", "mjpeg", "-"])
        return Image.open(io.BytesIO(data)).convert("RGB")


def image_taken_at(img_path: Path) -> datetime | None:
    try:
        exif = Image.open(img_path).getexif()
        raw = exif.get_ifd(0x8769).get(36867) or exif.get(306)
        return datetime.strptime(raw, "%Y:%m:%d %H:%M:%S") if raw else None
    except Exception:
        return None


def to_jpeg(img: Image.Image, max_side: int, quality: int = 80) -> bytes:
    img = img.copy()
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()
