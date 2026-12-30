"""Checks on a resolved instance. Used after editing and before export."""
from dataclasses import asdict, dataclass

from django.conf import settings

from apps.rendering.images import effective_ppi, oriented
from apps.rendering.text import missing_glyphs

from .schema import RUNNING, RUNNING_EDGE_MM

ERROR, SERIOUS, WARNING, INFO = "error", "serious", "warning", "info"
TOLERANCE = 0.3  # mm


@dataclass
class Finding:
    code: str
    severity: str
    message: str
    page: int | None = None
    element: str = ""

    def as_dict(self):
        return asdict(self)


def intersect(a, b):
    return (min(a.right, b.right) - max(a.x, b.x) > TOLERANCE
            and min(a.bottom, b.bottom) - max(a.y, b.y) > TOLERANCE)


def inked(e):
    """Where an element stands on the page: a list of contents only as deep as its rows (what is placed beneath it stands
    beneath its rows, resolver: boxes), and not at all without rows; its big numbers alone fill their frame."""
    if e.type == "contents" and e.numbers != "only":
        return e.frame_mm.model_copy(update={"h": min(e.frame_mm.h, e.row_mm * len(e.rows))}) if e.rows else None
    if e.type == "image":
        return e.reach_mm
    return e.frame_mm


def check(instance, assets, first_page=1):
    found = []
    trim_w, trim_h, width = instance.trim_mm.width, instance.trim_mm.height, instance.canvas_width
    bleed, safe = instance.bleed_mm, instance.safe_margin_mm

    def add(code, severity, message, element=None):
        page = first_page
        if element and instance.span == 2 and element.frame_mm.x + element.frame_mm.w / 2 >= trim_w:
            page += 1
        found.append(Finding(code, severity, message, page, element.id if element else ""))

    for slot in instance.missing_text:
        add("missing_text", ERROR, "The main text of this page is missing.")
    if not any(e.type in ("image", "text", "contents") for e in instance.elements):
        add("empty_page", ERROR, "The page is empty.")

    for e in instance.elements:
        f = e.frame_mm
        if (f.x < -bleed - TOLERANCE or f.y < -bleed - TOLERANCE
                or f.right > width + bleed + TOLERANCE or f.bottom > trim_h + bleed + TOLERANCE):
            add("out_of_bounds", ERROR, f"“{e.id}” leaves the bleed area.", e)

        if e.type in ("text", "contents"):
            if e.overflow:
                add("overflow", ERROR, "A text does not fit in its place. Shorten it.", e)
            edge = RUNNING_EDGE_MM if getattr(e, "slot", "") in RUNNING else safe    # the title and the numbers: in the margin
            if (f.x < edge - TOLERANCE or f.y < edge - TOLERANCE
                    or f.right > width - edge + TOLERANCE or f.bottom > trim_h - edge + TOLERANCE):
                add("safe_margin", ERROR, f"“{e.id}” is too close to the trimmed edge.", e)
            if instance.span == 2 and f.x < trim_w + instance.gutter_mm - TOLERANCE \
                    and f.right > trim_w - instance.gutter_mm + TOLERANCE:
                add("gutter", ERROR, f"“{e.id}” runs into the fold.", e)
            value = e.text if e.type == "text" else " ".join(r.title for r in e.rows)
            lost = missing_glyphs(value, e.font)
            if lost:
                add("missing_glyph", ERROR, f"The font does not have these characters: {' '.join(lost)}", e)

        if e.type == "image":
            asset = assets.get(e.asset_id)
            if e.asset_id is None:
                add("missing_photo", ERROR, "A photo is missing.", e)
            elif asset is None:
                add("missing_photo", ERROR, "A photo no longer exists.", e)
            else:
                ppi = effective_ppi(*oriented(asset.width, asset.height, e.turn), f, (e.crop.x, e.crop.y), e.zoom, e.fit)
                if ppi < settings.PPI_SERIOUS:
                    add("low_ppi", SERIOUS, f"{asset.label} has only {ppi:.0f} PPI at this size and will look soft in print.", e)
                elif ppi < settings.PPI_TARGET:
                    add("low_ppi", WARNING, f"{asset.label} has {ppi:.0f} PPI at this size, below "
                                            f"the {settings.PPI_TARGET:.0f} recommended for print.", e)

    solid = [e for e in instance.elements if e.type in ("image", "text", "contents", "barcode")]
    for i, a in enumerate(solid):
        for b in solid[i + 1:]:
            if b.id in a.overlaps or a.id in b.overlaps:
                continue
            if (fa := inked(a)) and (fb := inked(b)) and intersect(fa, fb):
                add("overlap", ERROR, f"“{a.id}” and “{b.id}” overlap.", b)
    return found


def check_sequence(units, page_count):
    """units: (first_page, span, kind) in reading order."""
    found, expected = [], 1
    for first, span, kind in units:
        if first != expected:
            found.append(Finding("sequence", ERROR, f"Page {expected} is missing or repeated.", expected))
            expected = first
        if span == 2 and first % 2:
            found.append(Finding("spread_parity", ERROR, "A spread must start on a left-hand page.", first))
        if span == 2 and first in (2, page_count - 2):
            found.append(Finding("cover_stock", WARNING, "This spread joins the cover and the inside. If "
                                 "the cover is printed separately, the halves may not line up exactly.", first))
        if (kind == "cover") != (first == 1):
            found.append(Finding("cover", ERROR, "The cover must be page 1.", first))
        expected += span
    if expected - 1 != page_count:
        found.append(Finding("page_count", ERROR, f"The magazine has {expected - 1} pages instead of {page_count}."))
    if page_count % 4:
        found.append(Finding("page_count", ERROR, "The number of pages must be a multiple of four."))
    return found
