"""Find media files in a folder or in Google Takeout archives, and read Takeout metadata."""
from __future__ import annotations

import json
import re
import tarfile
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".3gp", ".webm", ".mts", ".m2ts", ".mpg", ".mpeg"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".gif", ".dng", ".tif", ".tiff"}
ARCHIVE_SUFFIXES = (".zip", ".tgz", ".tar.gz")


@dataclass
class Sidecar:
    taken_at: datetime | None = None
    lat: float | None = None
    lon: float | None = None
    description: str = ""
    album: str = ""


def media_kind(path: Path) -> str | None:
    ext = path.suffix.lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext in IMAGE_EXT:
        return "image"
    return None


def _is_archive(path: Path) -> bool:
    return path.is_file() and path.name.lower().endswith(ARCHIVE_SUFFIXES)


def _safe_extract_zip(zf: zipfile.ZipFile, dest: Path) -> None:
    dest = dest.resolve()
    for member in zf.infolist():
        target = (dest / member.filename).resolve()
        if not target.is_relative_to(dest):
            raise ValueError(f"unsafe path in archive: {member.filename}")
        if member.is_dir():
            continue
        if target.exists() and target.stat().st_size == member.file_size:
            continue  # already extracted on a previous run
        target.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(member) as src, open(target, "wb") as out:
            while chunk := src.read(1 << 20):
                out.write(chunk)


def prepare_sources(sources: list[Path], workdir: Path, log=print) -> list[Path]:
    """Return folders to scan. Takeout archives are extracted under workdir/extracted/."""
    roots: list[Path] = []
    for src in sources:
        src = src.expanduser()
        if src.is_dir():
            archives = sorted(p for p in src.iterdir() if _is_archive(p))
            if archives:
                for a in archives:
                    roots.append(_extract(a, workdir, log))
            roots.append(src)
        elif _is_archive(src):
            roots.append(_extract(src, workdir, log))
        else:
            raise FileNotFoundError(f"not a folder or Takeout archive: {src}")
    return roots


def _extract(archive: Path, workdir: Path, log) -> Path:
    name = re.sub(r"(\.tar\.gz|\.tgz|\.zip)$", "", archive.name, flags=re.I)
    dest = workdir / "extracted" / name
    dest.mkdir(parents=True, exist_ok=True)
    log(f"extracting {archive.name} -> {dest}")
    if archive.name.lower().endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            _safe_extract_zip(zf, dest)
    else:
        with tarfile.open(archive) as tf:
            tf.extractall(dest, filter="data")
    return dest


def iter_media(roots: list[Path]):
    seen: set[Path] = set()
    for root in roots:
        for p in sorted(root.rglob("*")):
            if p.is_file() and media_kind(p) and not p.name.startswith("."):
                rp = p.resolve()
                if rp not in seen:
                    seen.add(rp)
                    yield rp


@lru_cache(maxsize=4096)
def _jsons_in(directory: Path) -> tuple[str, ...]:
    return tuple(sorted(p.name for p in directory.glob("*.json")))


_EDIT_SUFFIX = re.compile(r"-(edited|bearbeitet|modifié|editado|ערוך)(?=\.[^.]+$)", re.I)
_DUP_SUFFIX = re.compile(r"^(.*?)(\(\d+\))(\.[^.]+)$")


def find_sidecar(path: Path) -> Path | None:
    """Locate the Takeout JSON for a media file (handles truncated/edited/duplicate names)."""
    names = _jsons_in(path.parent)
    if not names:
        return None
    base = _EDIT_SUFFIX.sub("", path.name)
    candidates = [f"{base}.json", f"{base}.supplemental-metadata.json"]
    m = _DUP_SUFFIX.match(base)  # IMG(1).jpg -> IMG.jpg(1).json
    if m:
        candidates.append(f"{m.group(1)}{m.group(3)}{m.group(2)}.json")
        candidates.append(f"{m.group(1)}{m.group(3)}.supplemental-metadata{m.group(2)}.json")
    for c in candidates:
        if c in names:
            return path.parent / c
    # Takeout truncates long json names (~46-51 chars). Match on the longest common prefix.
    best, best_len = None, 0
    for n in names:
        stem = n[:-5]  # drop .json
        stem = stem.split(".supplemental-metadata")[0] if ".supplemental-metadata" in stem else stem
        if len(stem) >= 8 and base.startswith(stem) and len(stem) > best_len:
            best, best_len = n, len(stem)
        elif len(stem) >= 8 and stem.startswith(base[: len(stem)]) and n.startswith(base[:20]) and len(stem) > best_len:
            best, best_len = n, len(stem)
    return path.parent / best if best else None


def read_sidecar(path: Path) -> Sidecar:
    sc = Sidecar()
    j = find_sidecar(path)
    if not j:
        return sc
    try:
        data = json.loads(j.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return sc
    ts = (data.get("photoTakenTime") or {}).get("timestamp")
    if ts:
        try:
            sc.taken_at = datetime.fromtimestamp(int(ts), tz=timezone.utc)
        except (ValueError, OSError):
            pass
    geo = data.get("geoData") or data.get("geoDataExif") or {}
    lat, lon = geo.get("latitude"), geo.get("longitude")
    if lat or lon:
        sc.lat, sc.lon = float(lat), float(lon)
    sc.description = (data.get("description") or "").strip()
    # Takeout puts each album in its own folder; "Photos from 2023" is not a real album.
    folder = path.parent.name
    if not re.match(r"^(Photos from \d{4}|תמונות מ-?\d{4})$", folder):
        sc.album = folder
    return sc
