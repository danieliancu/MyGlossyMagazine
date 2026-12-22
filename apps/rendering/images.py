"""Crop arithmetic and image loading. Pixels are never invented: nothing here upscales."""
import io
from dataclasses import dataclass

from django.conf import settings
from PIL import Image, ImageCms, ImageOps

from .units import MM_PER_INCH

_SRGB = ImageCms.createProfile("sRGB")


def to_srgb(image):
    """Convert using the embedded profile when there is a usable one."""
    profile = image.info.get("icc_profile")
    if not profile or image.mode not in ("RGB", "CMYK", "L"):
        return image
    try:
        return ImageCms.profileToProfile(image, ImageCms.ImageCmsProfile(io.BytesIO(profile)), _SRGB, outputMode="RGB")
    except (ImageCms.PyCMSError, OSError, ValueError):
        return image


TURNS = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}   # PIL turns anticlockwise


def oriented(width, height, turn=0):
    """The size of a photograph once turned (clockwise, in degrees)."""
    return (height, width) if turn in (90, 270) else (width, height)


def orient(image, turn=0, mirror=False):
    """The photograph as the user set it: turned clockwise, then left and right changed over."""
    if turn in TURNS:
        image = image.transpose(TURNS[turn])
    return image.transpose(Image.Transpose.FLIP_LEFT_RIGHT) if mirror else image


def turned_point(x, y, turn=0, mirror=False):
    """A point given in 0..1 of the photograph, where it lies once the photograph is turned and mirrored."""
    x, y = {90: (1 - y, x), 180: (1 - x, 1 - y), 270: (y, 1 - x)}.get(turn, (x, y))
    return (1 - x, y) if mirror else (x, y)


def turned_box(x1, y1, x2, y2, turn=0, mirror=False, back=False):
    """A box in 0..1 of the photograph, once turned; `back`: from the turned photograph to the one on disk."""
    def point(x, y):
        if not back:
            return turned_point(x, y, turn, mirror)
        return turned_point(1 - x if mirror else x, y, (360 - turn) % 360)
    (a, b), (c, d) = point(x1, y1), point(x2, y2)
    return min(a, c), min(b, d), max(a, c), max(b, d)


def crop_box(width, height, frame_aspect, anchor_x=0.5, anchor_y=0.5, zoom=1.0):
    """Largest box of `frame_aspect` inside the image, divided by zoom, placed by the anchor (0..1)."""
    if min(width, height, frame_aspect, zoom) <= 0:
        raise ValueError("sizes must be positive")
    if width / height > frame_aspect:
        h, w = height, height * frame_aspect
    else:
        w, h = width, width / frame_aspect
    w, h = w / zoom, h / zoom
    left = min(max(anchor_x * width - w / 2, 0), width - w)
    top = min(max(anchor_y * height - h / 2, 0), height - h)
    return left, top, left + w, top + h


def window(low, high, size, wanted):
    """Start of a stretch of `size` within 0..1, centred on `wanted` but covering low..high as far as it can."""
    start = wanted - size / 2
    if high - low <= size:
        start = min(max(start, high - size), low)
    else:
        start = (low + high - size) / 2
    return min(max(start, 0), 1 - size)


def best_anchor(width, height, frame_aspect, focus, keep=(), zoom=1.0):
    """Where to centre the crop: on the focus point, moved so that the parts to keep stay inside.

    `keep`: (kind, x1, y1, x2, y2) in 0..1. When not everything fits, faces go before the rest.
    """
    left, top, right, bottom = crop_box(width, height, frame_aspect, 0.5, 0.5, zoom)
    w, h = (right - left) / width, (bottom - top) / height
    faces = [k for k in keep if k[0] == "face"]
    x, y = focus
    for group in (list(keep), faces):
        if not group:
            continue
        x1, y1 = min(k[1] for k in group), min(k[2] for k in group)
        x2, y2 = max(k[3] for k in group), max(k[4] for k in group)
        if (x2 - x1 <= w + 1e-6 and y2 - y1 <= h + 1e-6) or group is faces:
            return window(x1, x2, w, x) + w / 2, window(y1, y2, h, y) + h / 2
    return window(x, x, w, x) + w / 2, window(y, y, h, y) + h / 2


def cut_away(width, height, frame_aspect, anchor, keep, zoom=1.0):
    """Largest share of any part to keep that the crop loses; people and faces count in full, the rest half."""
    left, top, right, bottom = crop_box(width, height, frame_aspect, *anchor, zoom)
    left, right, top, bottom = left / width, right / width, top / height, bottom / height
    worst = 0
    for kind, x1, y1, x2, y2 in keep:
        area = (x2 - x1) * (y2 - y1)
        seen = max(min(x2, right) - max(x1, left), 0) * max(min(y2, bottom) - max(y1, top), 0)
        if area > 0:
            worst = max(worst, (1 - seen / area) * (1 if kind in ("face", "person") else 0.5))
    return worst


def contain_frame(frame, aspect):
    """Centre an uncropped photograph inside a frame."""
    from apps.layouts.schema import Frame

    if aspect > frame.w / frame.h:
        w, h = frame.w, frame.w / aspect
    else:
        w, h = frame.h * aspect, frame.h
    return Frame(x=frame.x + (frame.w - w) / 2, y=frame.y + (frame.h - h) / 2, w=w, h=h)


def effective_ppi(width, height, frame, anchor=(0.5, 0.5), zoom=1.0, fit="cover"):
    """Source pixels per printed inch, after cropping."""
    if fit == "contain":
        return width / (contain_frame(frame, width / height).w / MM_PER_INCH)
    left, _, right, _ = crop_box(width, height, frame.w / frame.h, *anchor, zoom)
    return (right - left) / (frame.w / MM_PER_INCH)


class MissingSource(Exception):
    pass


@dataclass
class Asset:
    """What rendering needs to know about a photograph."""
    id: str
    width: int
    height: int
    rel_path: str
    sha256: str = ""
    file_size: int = 0
    file_mtime: float = 0
    origin: str = "folder"
    name: str = ""
    original_path: str = ""         # the file for print, where the browser sent a smaller copy first
    original_size: int = 0

    @property
    def label(self):
        return self.name or self.rel_path


def load_assets(ids):
    from apps.library.models import Photo

    photos = Photo.objects.filter(pk__in={i for i in ids if i})
    return {str(p.pk): Asset(str(p.pk), p.width, p.height, p.rel_path, p.sha256, p.file_size, p.file_mtime, p.origin, p.name, p.original_path, p.original_size)
            for p in photos if not p.error}


class LibrarySource:
    """`proxy` reads working copies for speed; `source` reads the untouched originals for export."""

    def __init__(self, profile="proxy"):
        self.profile = profile

    def open(self, asset):
        from apps.library.importer import flatten, safe_path, working_copy

        path = safe_path(asset.original_path or asset.rel_path, asset.origin) if self.profile == "source" else working_copy(asset.id)
        try:
            with Image.open(path) as image:
                return flatten(to_srgb(ImageOps.exif_transpose(image)))
        except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
            raise MissingSource(f"{asset.rel_path} cannot be read") from exc


def cropped_jpeg(image, drawn):
    """Crop, reduce only if far beyond print resolution, and encode."""
    frame = drawn.frame_mm
    image = orient(image, getattr(drawn, "turn", 0), getattr(drawn, "mirror", False))
    if drawn.fit == "cover":
        box = crop_box(image.width, image.height, frame.w / frame.h, drawn.crop.x, drawn.crop.y, drawn.zoom)
        image = image.crop(tuple(round(v) for v in box))
    limit = round(max(frame.w, frame.h) / MM_PER_INCH * settings.PPI_EMBED_MAX)
    if max(image.size) > limit:
        image.thumbnail((limit, limit), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=93, subsampling=0, optimize=True)
    buffer.seek(0)
    return buffer
