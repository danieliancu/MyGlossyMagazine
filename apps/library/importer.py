"""Folder scan. Reads originals, writes only to the working directory."""
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath

import numpy as np
from django.conf import settings
from PIL import Image, ImageOps

from .models import Photo

try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
    HEIC = True
except ImportError:
    HEIC = False

Image.MAX_IMAGE_PIXELS = 200_000_000
SUPPORTED = {".jpg", ".jpeg", ".png", ".webp"} | ({".heic", ".heif"} if HEIC else set())
KNOWN_UNSUPPORTED = {".heic", ".heif", ".tif", ".tiff", ".gif", ".bmp", ".cr2", ".nef", ".arw", ".dng"} - SUPPORTED
PROXY_PX, THUMB_PX = 2000, 480


class UnsafePath(ValueError):
    pass


def _is_link(entry: Path):
    return entry.is_symlink() or entry.is_junction()


def safe_path(rel_path: str, origin: str = Photo.FOLDER) -> Path:
    """Resolve a stored relative path, refusing anything that leaves the root of its kind."""
    for path in (PureWindowsPath(rel_path), PurePosixPath(rel_path)):     # by the rules of both, wherever this runs
        if path.drive or path.root or ".." in path.parts:
            raise UnsafePath(rel_path)
    root = (settings.UPLOAD_ROOT if origin == Photo.UPLOAD else settings.IMPORT_ROOT).resolve()
    candidate = root / rel_path
    if not candidate.resolve().is_relative_to(root):
        raise UnsafePath(rel_path)
    return candidate


def walk(root: Path):
    """Yield files under root, without following links. Names starting with . or _ are left out."""
    stack = [root]
    while stack:
        folder = stack.pop()
        try:
            entries = sorted(folder.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for entry in entries:
            if _is_link(entry) or entry.name[0] in "._":
                continue
            if entry.is_dir():
                stack.append(entry)
            elif entry.is_file():
                yield entry


def derived_path(photo_id, kind) -> Path:
    """Where a copy made here is written: "proxy", the working copy, or "thumb"."""
    key = str(photo_id)
    return settings.WORKING_DIR / kind / key[:2] / f"{key}.{'webp' if kind == 'proxy' else 'jpg'}"


def working_copy(photo_id) -> Path:
    """The working copy to read: WebP, or the JPEG that was made for older photographs."""
    path = derived_path(photo_id, "proxy")
    older = path.with_suffix(".jpg")
    return older if older.exists() and not path.exists() else path


def sha256_of(path: Path):
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def capture_date(raw):
    """The moment of capture as EXIF writes it ("2024:06:01 18:30:00"), or None when it is not a believable one."""
    try:
        # Stored as the camera's wall-clock time: EXIF normally has no time zone.
        taken = datetime.strptime(str(raw).strip("\x00 "), "%Y:%m:%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None
    # A camera whose clock was never set reports its first day, and no photograph comes from the future.
    return taken if taken.year >= 1990 and taken < datetime.now(timezone.utc) + timedelta(days=1) else None


def _exif_date(image):
    try:
        # Only the moment of capture counts; 0x0132 is when a program last saved the file.
        return capture_date(image.getexif().get_ifd(0x8769).get(0x9003))
    except (AttributeError, KeyError, OSError):
        return None


def flatten(image):
    """RGB on white, whatever the source mode."""
    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        image = image.convert("RGBA")
        base = Image.new("RGBA", image.size, "white")
        base.alpha_composite(image)
        image = base
    return image.convert("RGB")


def measure(image):
    """Sharpness and a visual-weight focus point."""
    grey = image.convert("L")
    small = grey.copy()
    small.thumbnail((1000, 1000))
    a = np.asarray(small, dtype=np.float32)
    if min(a.shape) < 3:
        return 0.0, 0.5, 0.45
    lap = a[:-2, 1:-1] + a[2:, 1:-1] + a[1:-1, :-2] + a[1:-1, 2:] - 4 * a[1:-1, 1:-1]
    energy = np.abs(lap)
    energy = np.where(energy > np.percentile(energy, 75), energy, 0)
    total = float(energy.sum())
    fx, fy = 0.5, 0.45
    if total > 0:
        h, w = energy.shape
        cx = float((energy.sum(0) * np.arange(w)).sum() / total / w)
        cy = float((energy.sum(1) * np.arange(h)).sum() / total / h)
        # Pull gently towards detail; a centroid alone is not a reliable subject detector.
        fx, fy = 0.5 + (cx - 0.5) * 0.8, 0.45 + (cy - 0.45) * 0.6
    return float(lap.var()), min(max(fx, 0), 1), min(max(fy, 0), 1)


def looks(image):
    """(contrast, 64-bit difference hash): near duplicates have almost the same hash."""
    grey = image.convert("L")
    small = np.asarray(grey.resize((9, 8), Image.Resampling.LANCZOS), dtype=np.int16)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    return float(np.asarray(grey).std()), f"{int(''.join('1' if b else '0' for b in bits), 2):016x}"


def _save(image, path, quality):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    if path.suffix == ".webp":
        image.save(temp, "WEBP", quality=quality, method=4)
    else:
        image.save(temp, "JPEG", quality=quality, optimize=True)
    os.replace(temp, path)


def ingest(photo, path):
    from apps.rendering.images import to_srgb

    with Image.open(path) as image:
        swapped = image.getexif().get(0x0112, 1) in (5, 6, 7, 8)
        w, h = image.size
        photo.width, photo.height = (h, w) if swapped else (w, h)
        photo.captured_at = _exif_date(image)
        image.draft("RGB", (PROXY_PX, PROXY_PX))  # decode JPEGs small: keeps memory flat
        image = flatten(to_srgb(ImageOps.exif_transpose(image)))
        image.thumbnail((PROXY_PX, PROXY_PX), Image.Resampling.LANCZOS)
    photo.sharpness, photo.focus_x, photo.focus_y = measure(image)
    photo.contrast, photo.dhash = looks(image)
    proxy = derived_path(photo.id, "proxy")
    _save(image, proxy, 88)
    proxy.with_suffix(".jpg").unlink(missing_ok=True)       # made from an earlier version of the file
    image.thumbnail((THUMB_PX, THUMB_PX), Image.Resampling.LANCZOS)
    _save(image, derived_path(photo.id, "thumb"), 80)


def read_sidecars(root: Path):
    """captions.json in any folder, keyed by filename relative to that folder."""
    notes, warnings = {}, []
    for path in walk(root):
        if path.name.lower() != "captions.json":
            continue
        base = path.parent.relative_to(root).as_posix()
        base = "" if base == "." else base + "/"
        try:
            data = json.loads(path.read_text("utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("expected an object keyed by filename")
        except (ValueError, OSError) as exc:
            warnings.append(f"{base}captions.json was ignored: {exc}")
            continue
        for name, value in data.items():
            value = {"caption": value} if isinstance(value, str) else value
            if isinstance(value, dict):
                notes[base + name.replace("\\", "/")] = str(value.get("caption", ""))[:2000]
    return notes, warnings


def scan(progress=lambda fraction, message: None):
    """Synchronise the Photo table with the import root. Nothing is ever deleted, and uploads are not touched."""
    root = settings.IMPORT_ROOT.resolve()
    notes, warnings = read_sidecars(root)
    files = []
    for path in walk(root):
        ext = path.suffix.lower()
        if ext in SUPPORTED:
            files.append(path)
        elif ext in KNOWN_UNSUPPORTED:
            warnings.append(f"{path.relative_to(root).as_posix()}: {ext} is not supported here")
    existing = {p.rel_path: p for p in Photo.objects.filter(origin=Photo.FOLDER)}
    present = {p.relative_to(root).as_posix() for p in files}
    lost = {p.sha256: p for rel, p in existing.items() if rel not in present and p.sha256}
    result = {"found": len(files), "added": 0, "updated": 0, "failed": 0}

    for index, path in enumerate(files):
        rel = path.relative_to(root).as_posix()
        progress(index / max(len(files), 1), f"Reading {rel}")
        photo = existing.get(rel)
        try:
            stat = path.stat()
            unchanged = photo and photo.file_size == stat.st_size and photo.file_mtime == stat.st_mtime
            fresh = bool(unchanged and (photo.error or photo.dhash and working_copy(photo.id).exists()))
            if not fresh:
                digest = sha256_of(path)
                if photo is None:
                    photo = lost.pop(digest, None)  # moved or renamed: keep identity
                    result["updated" if photo else "added"] += 1
                    photo = photo or Photo()
                else:
                    result["updated"] += 1
                photo.rel_path = rel
                photo.sha256, photo.file_size, photo.file_mtime = digest, stat.st_size, stat.st_mtime
                photo.error = ""
                try:
                    ingest(photo, path)
                except Exception as exc:  # any decoder failure means one unusable file, not a failed scan
                    photo.error = f"Cannot read this image ({type(exc).__name__})"
        except OSError as exc:
            warnings.append(f"{rel}: {exc.strerror or exc}")
            continue
        folder = path.parent.relative_to(root).as_posix()
        photo.folder = "" if folder == "." else folder
        photo.missing = False
        photo.caption = notes.get(rel, "")
        if photo.error:
            result["failed"] += 1
            warnings.append(f"{rel}: {photo.error}")
        photo.save()

    gone = [p.pk for p in Photo.objects.filter(origin=Photo.FOLDER, missing=False).only("pk", "rel_path") if p.rel_path not in present]
    for start in range(0, len(gone), 500):
        Photo.objects.filter(pk__in=gone[start:start + 500]).update(missing=True)
    result["warnings"] = warnings[:200]
    return result
