"""Inspection of finished PDFs. Reads the file back instead of trusting the plan."""
import re
import unicodedata

import numpy as np
from django.conf import settings
from pypdf import PdfReader

from apps.layouts.constraints import ERROR, SERIOUS, WARNING, Finding, intersect

from .images import LibrarySource
from .pdf import rasterise, render_bytes, single_sheets
from .units import mm, pt


def luminance(rgb):
    c = np.asarray(rgb, dtype=np.float64) / 255
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return c @ np.array([0.2126, 0.7152, 0.0722])


def contrast_findings(instance, assets, first_page):
    """Measure type against the actual picture behind it, as rendered without the type."""
    images = [e for e in instance.elements if e.type == "image"]
    texts = [e for e in instance.elements if e.type == "text"
             and any(intersect(e.frame_mm, i.frame_mm) for i in images)]
    if not texts:
        return []
    bare = instance.model_copy(update={"elements": [e for e in instance.elements if e.type != "text"]})
    pdf = render_bytes([bare], LibrarySource("proxy"), assets)
    found, dpi = [], 36
    pages = [np.asarray(rasterise(pdf, i, dpi)) for i in range(instance.span)]
    for e in texts:
        index = int(e.frame_mm.x + e.frame_mm.w / 2 >= instance.trim_mm.width) if instance.span == 2 else 0
        page, scale = pages[index], dpi / 25.4
        x = e.frame_mm.x - index * instance.trim_mm.width
        area = page[int(e.frame_mm.y * scale):int(e.frame_mm.bottom * scale) + 1,
                    int(x * scale):int((x + e.frame_mm.w) * scale) + 1]
        if not area.size:
            continue
        ink = luminance([int(e.color[i:i + 2], 16) for i in (1, 3, 5)])
        back = luminance(area.reshape(-1, 3))
        ratio = np.where(back > ink, (back + 0.05) / (ink + 0.05), (ink + 0.05) / (back + 0.05))
        worst = float(np.percentile(ratio, 10))
        if worst < (3 if e.size_pt >= 18 else 4.5):
            found.append(Finding("low_contrast", WARNING, "A text over a photo may be hard to read "
                                 f"(contrast {worst:.1f}:1).", first_page + index, e.id))
    return found


def _plain(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", text))


def _printed_words(text):
    """The words a text puts on paper: without its marks of style (<i>, <b>, <u>) or the "## " that makes a paragraph a subhead."""
    from .text import HEAD, plain
    return " ".join(line.removeprefix(HEAD) for line in plain(text).split("\n")).split()


def inspect(path, instances, sheets=None):
    """Returns (findings, facts) for a finished file. `sheets`: as it was drawn, see PdfRenderer.render()."""
    found = []
    reader = PdfReader(str(path))
    sheets = single_sheets(instances) if sheets is None else sheets
    expected = len(sheets)
    if len(reader.pages) != expected:
        found.append(Finding("pdf_pages", ERROR, f"The file has {len(reader.pages)} pages instead of {expected}."))
    fonts, spaces, boxes, ink_pages = {}, set(), set(), 0
    for number, (page, sheet) in enumerate(zip(reader.pages, sheets), 1):
        want = (pt(sheet.width), pt(sheet.height))
        trim, bleed, media = page.trimbox, page.bleedbox, page.mediabox
        got = (float(trim.width), float(trim.height))
        b = pt(sheet.bleed)
        if max(abs(got[0] - want[0]), abs(got[1] - want[1])) > 0.1:
            found.append(Finding("pdf_trim", ERROR, f"The trimmed size is {mm(got[0]):.1f} × {mm(got[1]):.1f} mm.", number))
        if abs(float(trim.left) - float(bleed.left) - b) > 0.1 or abs(float(bleed.width) - want[0] - 2 * b) > 0.1:
            found.append(Finding("pdf_bleed", ERROR, "The bleed area is wrong.", number))
        boxes.add(tuple(round(mm(float(v)), 2) for v in (media.width, media.height, bleed.width, bleed.height, *got)))
        resources = page.get("/Resources", {})
        for ref in (resources.get("/Font") or {}).values():
            font = ref.get_object()
            descriptor = font.get("/FontDescriptor")
            descriptor = descriptor.get_object() if descriptor else {}
            embedded = any(k in descriptor for k in ("/FontFile", "/FontFile2", "/FontFile3"))
            fonts[re.sub(r"^/?([A-Z]{6}\+)?", "", str(font.get("/BaseFont")))] = embedded
        for ref in (resources.get("/XObject") or {}).values():
            item = ref.get_object()
            if item.get("/Subtype") == "/Image":
                space = item.get("/ColorSpace")
                spaces.add(str(space if isinstance(space, str) else space[0]).strip("/"))
        wanted = [e for f in sheet.faces for e in f.instance.elements if e.type == "text" and (f.instance.span == 1 or int(
            e.frame_mm.x + e.frame_mm.w / 2 >= f.instance.trim_mm.width) == f.half)]
        if wanted:
            printed = _plain(page.extract_text())
            for e in wanted:
                if any(_plain(word) not in printed for word in _printed_words(e.text)):
                    found.append(Finding("pdf_text", ERROR, "Some text is missing from the PDF.",
                                         number, e.id))
        raster = np.asarray(rasterise(path, number - 1, 18))
        if raster.std() < 0.4:
            found.append(Finding("blank", WARNING, "The page looks blank.", number))
        else:
            ink_pages += 1
    # ReportLab lists the base-14 Helvetica in every document even when no text uses it.
    unembedded = sorted(n for n, ok in fonts.items() if not ok and not n.startswith("Helvetica"))
    if unembedded:
        found.append(Finding("pdf_fonts", ERROR, f"Fonts not embedded: {', '.join(unembedded)}"))
    facts = {
        "pages": len(reader.pages), "file_mb": round(path.stat().st_size / 1e6, 1), "pages_with_ink": ink_pages,
        "boxes_mm": [dict(zip(("media_w", "media_h", "bleed_w", "bleed_h", "trim_w", "trim_h"), b)) for b in sorted(boxes)],
        "fonts": [{"name": n, "embedded": ok} for n, ok in sorted(fonts.items()) if ok or not n.startswith("Helvetica")],
        "image_colour_spaces": sorted(spaces),
        "ppi_target": settings.PPI_TARGET, "ppi_serious": settings.PPI_SERIOUS,
        "title": str((reader.metadata or {}).get("/Title", "")),
    }
    return found, facts


def summarise(findings):
    counts = {s: sum(f.severity == s for f in findings) for s in (ERROR, SERIOUS, WARNING)}
    order = {ERROR: 0, SERIOUS: 1, WARNING: 2}
    return {"counts": counts, "blocked": counts[ERROR] > 0,
            "findings": [f.as_dict() for f in sorted(findings, key=lambda f: (order.get(f.severity, 3), f.page or 0))]}
