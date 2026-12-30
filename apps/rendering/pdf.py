"""Draws resolved instances. Makes no editorial decisions: what the instance says is what is drawn."""
import hashlib
import math
import io
import os
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import pypdfium2
from PIL import Image
from reportlab import rl_config
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from . import text as typography
from .images import LibrarySource, contain_frame, cropped_jpeg, load_assets, oriented
from .units import PageSpace, pt

rl_config.useA85 = 0
def renderer_version():
    """Changes whenever drawing code changes, so cached previews can never disagree with an export."""
    folder = Path(__file__).parent
    return hashlib.sha256(b"".join((folder / f"{n}.py").read_bytes() for n in ("pdf", "text", "images", "units", "optical"))).hexdigest()[:12]


RENDERER_VERSION = renderer_version()


@lru_cache(maxsize=256)
def _file_hash(path, changed):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]


def drawings(instance):
    """Names the drawings on a page as they are now ("" without any): one drawn again under the same name makes a new picture of
    the page. By what is in the file, never by its date: a new version of the site gives every file another date."""
    from django.conf import settings
    paths = [settings.TEMPLATE_LIBRARY / e.src for e in instance.elements if e.type == "art"]
    return "".join(_file_hash(str(p), p.stat().st_mtime_ns) for p in paths if p.is_file())


PDFIUM = threading.Lock()  # PDFium is not thread-safe



MM_PT = 72 / 25.4
GLOW_REACH = 0.16               # how far the shadow round the letters reaches, in em
GLOW_RINGS = (0.35, 0.7, 1.0)   # the rings it is drawn in, as parts of that reach
GLOW_TURNS = 12                 # places on each ring
GLOW_OVERLAP = 0.35             # the part of all those that cover one point beside a letter
_L = ["0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011"]
_G = ["".join("1" if c == "0" else "0" for c in code)[::-1] for code in _L]
_R = ["".join("1" if c == "0" else "0" for c in code) for code in _L]
_PARITY = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"]


def ean13_modules(digits):
    """The 95 modules of an EAN-13 code: (dark, part of a guard)."""
    out = [(c == "1", True) for c in "101"]
    for d, side in zip(digits[1:7], _PARITY[int(digits[0])]):
        out += [(c == "1", False) for c in (_L if side == "L" else _G)[int(d)]]
    out += [(c == "1", True) for c in "01010"]
    for d in digits[7:]:
        out += [(c == "1", False) for c in _R[int(d)]]
    return out + [(c == "1", True) for c in "101"]


SAMPLE = 0.46       # how strongly blind text is drawn: its shape can be judged, but nobody takes it for finished words


@dataclass
class Face:
    """One page of the magazine on a sheet: `x` is where its trimmed left edge stands, and nothing of it is drawn outside low..high.
    All in millimetres from the left edge of the sheet, bleed included."""
    instance: object
    half: int = 0
    x: float = 0
    low: float = 0
    high: float = 0


@dataclass
class Sheet:
    """One page of a PDF. Usually one page of the magazine; for the cover two of them with the spine between."""
    width: float            # trimmed
    height: float
    bleed: float
    faces: list


def single_sheets(instances):
    """Every page for itself, in reading order."""
    return [Sheet(i.trim_mm.width, i.trim_mm.height, i.bleed_mm, [Face(i, half, i.bleed_mm, 0, i.trim_mm.width + 2 * i.bleed_mm)])
            for i in instances for half in range(i.span)]


def inside_sheets(instances):
    """Without the four faces of the cover, which are printed apart."""
    return single_sheets(instances)[2:-2]


def cover_sheets(instances, spine):
    """Outside: back, spine, front. Inside: the page behind the front at the left, the one before the back at the right, and a spine
    without ink, which is where the glue goes. A spine is a few millimetres wide: the pictures of both sides go on over it, each to
    its middle, as far as they were drawn for trimming."""
    pages = single_sheets(instances)
    first, second, before, last = (pages[i].faces[0] for i in (0, 1, -2, -1))
    trim, height, bleed = pages[0].width, pages[0].height, pages[0].bleed
    total, fold, right = 2 * trim + spine, bleed + trim, bleed + trim + spine
    reach = min(spine / 2, bleed)
    outside = [Face(last.instance, last.half, bleed, 0, fold + reach), Face(first.instance, first.half, right, right - reach, total + 2 * bleed)]
    inside = [Face(second.instance, second.half, bleed, 0, fold), Face(before.instance, before.half, right, right, total + 2 * bleed)]
    return [Sheet(total, height, bleed, outside), Sheet(total, height, bleed, inside)]


class PdfRenderer:
    """The replaceable rendering interface: render(instances, target)."""

    def __init__(self, source=None, assets=None, paper=True):
        self.source = source or LibrarySource("proxy")
        self.assets = assets
        self.paper = paper          # without it only the elements themselves are drawn, on nothing
        self.images = {}

    def render(self, instances, target, metadata=None, on_page=lambda done, total: None, sheets=None):
        """`sheets`: which pages to draw and how they stand together; without it every page for itself."""
        instances = list(instances)
        sheets = single_sheets(instances) if sheets is None else sheets
        if self.assets is None:
            self.assets = load_assets(e.asset_id for i in instances for e in i.elements if e.type == "image")
        canvas = Canvas(str(target) if isinstance(target, Path) else target, pageCompression=1)
        metadata = metadata or {}
        canvas.setTitle(metadata.get("title", "Chique Magazine"))
        canvas.setAuthor(metadata.get("author", ""))
        canvas.setSubject(metadata.get("subject", "Personal magazine"))
        canvas.setCreator("Chique Magazine")
        total = len(sheets)
        for done, sheet in enumerate(sheets):
            on_page(done, total)
            here = {id(f.instance) for f in sheet.faces}            # a spread is cut once for both its pages
            self.images = {key: image for key, image in self.images.items() if key[0] in here}
            space = PageSpace(sheet.width, sheet.height, sheet.bleed)
            canvas.setPageSize((space.width, space.height))
            canvas.setTrimBox(space.trim_box)
            canvas.setBleedBox(space.bleed_box)
            for face in sheet.faces:
                self._face(canvas, face)
            canvas.showPage()
        canvas.save()
        on_page(total, total)

    def _face(self, canvas, face):
        instance = self.instance = face.instance
        space = PageSpace(instance.trim_mm.width, instance.trim_mm.height, instance.bleed_mm, face.half)
        canvas.saveState()
        clip = canvas.beginPath()
        clip.rect(pt(face.low), 0, pt(face.high - face.low), space.height)
        canvas.clipPath(clip, stroke=0, fill=0)
        if face.x != instance.bleed_mm:
            canvas.translate(pt(face.x - instance.bleed_mm), 0)
        if self.paper:
            canvas.setFillColor(HexColor(instance.background))
            canvas.rect(0, 0, space.width, space.height, stroke=0, fill=1)
        low, high = space.offset - space.bleed, space.offset + space.trim_w + space.bleed
        for element in instance.elements:
            # Text belongs to one page; only pictures and shapes continue across the fold.
            reach = element.reach_mm if element.type == "image" else element.frame_mm
            if reach.right <= low or reach.x >= high:
                continue
            if element.type in ("text", "contents"):
                centre = element.frame_mm.x + element.frame_mm.w / 2
                if not space.offset <= centre < space.offset + space.trim_w:
                    continue
            canvas.saveState()
            getattr(self, f"_{element.type}")(canvas, space, element)
            canvas.restoreState()
        canvas.restoreState()

    def _lean(self, canvas, space, degrees, x, y):
        """What is drawn next leans round this point of the page (mm), clockwise."""
        canvas.translate(space.x(x), space.y(y))
        canvas.rotate(-degrees)
        canvas.translate(-space.x(x), -space.y(y))

    def _card(self, canvas, space, e):
        """The white card of a polaroid with its soft shadow; the picture and its words are drawn on it."""
        f = e.frame_mm
        self._lean(canvas, space, e.tilt, f.x + f.w / 2, f.y + f.h / 2)
        x, y, w, h = space.rect(e.card_mm)
        canvas.setFillColor(HexColor("#000000"))
        for step in range(8):
            out = pt(0.3 * step)
            canvas.setFillAlpha(0.035)
            canvas.roundRect(x - out + pt(0.4), y - out - pt(0.9), w + 2 * out, h + 2 * out, pt(0.4) + out, stroke=0, fill=1)
        canvas.setFillAlpha(1)
        canvas.setFillColor(HexColor("#FFFFFF"))
        canvas.roundRect(x, y, w, h, pt(0.5), stroke=0, fill=1)

    def _image(self, canvas, space, e):
        if e.polaroid:
            self._card(canvas, space, e)
        if e.asset_id is None or e.asset_id not in self.assets:
            canvas.setFillColor(HexColor("#D9D4CB"))
            canvas.rect(*space.rect(e.frame_mm), stroke=0, fill=1)
            return
        asset = self.assets[e.asset_id]
        key = (id(self.instance), e.id)
        if key not in self.images:
            self.images[key] = ImageReader(cropped_jpeg(self.source.open(asset), e))
        width, height = oriented(asset.width, asset.height, e.turn)
        frame = contain_frame(e.frame_mm, width / height) if e.fit == "contain" else e.frame_mm
        canvas.drawImage(self.images[key], *space.rect(frame))
        if e.polaroid:              # a leaning picture has rough edges on a screen: the white of the card is drawn over them
            canvas.setStrokeColor(HexColor("#FFFFFF"))
            canvas.setLineWidth(pt(0.9))
            canvas.rect(*space.rect(frame), stroke=1, fill=0)

    def _text(self, canvas, space, e):
        if e.lean:
            self._lean(canvas, space, e.lean.degrees, e.lean.x, e.lean.y)
        head = typography.Head(e.head.font, e.head.scale, e.head.uppercase, e.head.color) if e.head else None
        layout = typography.lay_out(
            e.text, e.font, e.size_pt, e.leading_pt, e.tracking, e.frame_mm.w, e.frame_mm.h,
            align=e.align, valign=e.valign, columns=e.columns, gap_mm=e.column_gap_mm, max_lines=e.max_lines,
            ascent=e.ascent, descent=e.descent, even=e.even, drop=e.drop, head=head)
        if e.shadow and e.shadow_strength and not e.sample:
            self._glow(canvas, space, e, layout)
        canvas.setFillColor(HexColor(e.color))
        if e.sample:
            canvas.setFillAlpha(SAMPLE)
        if cap := layout.cap:
            canvas.saveState()
            canvas.setFillColor(HexColor(e.drop.color))
            typography.draw_line(canvas, cap.text, cap.font, cap.size, 0, space.x(e.frame_mm.x + cap.x_mm), space.y(e.frame_mm.y + cap.baseline_mm))
            canvas.restoreState()
        for line in layout.lines:
            if line.head:               # a subhead: its own font and colour
                canvas.saveState()
                canvas.setFillColor(HexColor(head.color))
                typography.draw_line(canvas, line.text, head.font, e.size_pt * head.scale, e.tracking,
                                     space.x(e.frame_mm.x + line.x_mm), space.y(e.frame_mm.y + line.baseline_mm), even=e.even)
                canvas.restoreState()
                continue
            typography.draw_line(canvas, line.text, e.font, e.size_pt, e.tracking,
                                 space.x(e.frame_mm.x + line.x_mm), space.y(e.frame_mm.y + line.baseline_mm), even=e.even)

    def _glow(self, canvas, space, e, layout):
        """A soft shadow round the letters themselves, not a box: the lines drawn again in rings around their place, each
        faint, so that together they cover the photograph right beside the letters and fade further out."""
        reach = e.size_pt * GLOW_REACH
        k = len(GLOW_RINGS) * GLOW_TURNS
        alpha = min(1 - (1 - e.shadow_strength) ** (1 / (k * GLOW_OVERLAP)), 0.6)
        canvas.saveState()
        canvas.setFillColor(HexColor(e.shadow))
        canvas.setFillAlpha(alpha)
        for ring in GLOW_RINGS:
            for n in range(GLOW_TURNS):
                dx, dy = reach * ring * math.cos(2 * math.pi * n / GLOW_TURNS), reach * ring * math.sin(2 * math.pi * n / GLOW_TURNS)
                for line in layout.lines:
                    typography.draw_line(canvas, line.text, e.font, e.size_pt, e.tracking, space.x(e.frame_mm.x + line.x_mm) + dx,
                                         space.y(e.frame_mm.y + line.baseline_mm) + dy, even=e.even)
        canvas.restoreState()

    def _contents(self, canvas, space, e):
        f = e.frame_mm
        for i, row in enumerate(e.rows):
            top = f.y + i * e.row_mm
            if top + e.row_mm > f.bottom + 0.01:
                break
            base = space.y(top + e.row_mm * 0.66)
            canvas.setFillAlpha(SAMPLE if row.sample else 1)
            if e.numbers == "only":
                canvas.setFillColor(HexColor(e.number_color))
                typography.draw_line(canvas, f"{row.page:02d}", e.font, e.number_pt, 0, space.x(f.x), space.y(f.y + e.number_pt * 0.72 / MM_PT))
                break
            if e.numbers == "left" and e.title_font:
                big = e.number_pt or e.row_mm * 2.2
                canvas.setFillColor(HexColor(e.number_color))
                typography.draw_line(canvas, f"{row.page:02d}", e.font, big, 0, space.x(f.x), space.y(top + big * 0.72 / MM_PT))
                left, line = space.x(f.x + e.number_mm), top + e.title_size * 0.78 / MM_PT
                canvas.setFillColor(HexColor(e.color))
                for i, text in enumerate(row.lines or [row.title.upper() if e.title_upper else row.title]):
                    typography.draw_line(canvas, text, e.title_font, e.title_size, 0, left, space.y(line + i * e.title_size * 1.2 / MM_PT))
                line += (len(row.lines or [1]) - 1) * e.title_size * 1.2 / MM_PT
                canvas.setFillColor(HexColor(e.note_color))
                line += (e.title_size * 0.5 + e.note_size) / MM_PT
                for text in row.note:
                    typography.draw_line(canvas, text, e.note_font, e.note_size, 0, left, space.y(line))
                    line += e.note_leading / MM_PT
                continue
            if e.numbers == "left":
                big = e.row_mm * 2.2
                canvas.setFillColor(HexColor(e.number_color))
                typography.draw_line(canvas, f"{row.page:02d}", e.font, big, 0, space.x(f.x), space.y(top + e.row_mm * 0.8))
                canvas.setFillColor(HexColor(e.color))
                typography.draw_line(canvas, row.title, e.font, e.size_pt, 0, space.x(f.x + e.number_mm), base)
                continue
            canvas.setFillColor(HexColor(e.color))
            typography.draw_line(canvas, row.title, e.font, e.size_pt, 0, space.x(f.x), base)
            number = str(row.page)
            typography.draw_line(canvas, number, e.font, e.size_pt, 0,
                                 space.x(f.right) - typography.width_pt(number, e.font, e.size_pt), base)
            canvas.setStrokeColor(HexColor(e.rule_color))
            canvas.setLineWidth(0.4)
            canvas.line(space.x(f.x), space.y(top + e.row_mm), space.x(f.right), space.y(top + e.row_mm))

    def _art(self, canvas, space, e):
        from django.conf import settings

        path = (settings.TEMPLATE_LIBRARY / e.src).resolve()
        if not path.is_relative_to(settings.TEMPLATE_LIBRARY.resolve()) or not path.exists():
            return
        if e.fit != "cover":
            canvas.drawImage(ImageReader(str(path)), *space.rect(e.frame_mm), mask="auto", preserveAspectRatio=True, anchor="c")
            return
        # as large as the place, cut by its edges: the picture scaled to cover it, its anchor kept in view
        picture = ImageReader(str(path))
        iw, ih = picture.getSize()
        x, y, w, h = space.rect(e.frame_mm)
        scale = max(w / iw, h / ih) * e.zoom
        dw, dh = iw * scale, ih * scale
        canvas.saveState()
        clip = canvas.beginPath()
        clip.rect(x, y, w, h)
        canvas.clipPath(clip, stroke=0, fill=0)
        left, bottom = x - (dw - w) * e.anchor.x, y - (dh - h) * (1 - e.anchor.y)
        if e.mirror:                                    # the side the photograph cut it on, on the page's edge
            canvas.translate(left + dw, bottom)
            canvas.scale(-1, 1)
            left, bottom = 0, 0
        canvas.drawImage(picture, left, bottom, dw, dh, mask="auto")
        canvas.restoreState()

    def _circle(self, canvas, space, e):
        canvas.setFillColor(HexColor(e.color))
        canvas.setFillAlpha(e.opacity)
        x, y, w, h = space.rect(e.frame_mm)
        canvas.circle(x + w / 2, y + h / 2, w / 2, stroke=0, fill=1)

    def _rect(self, canvas, space, e):
        canvas.setFillColor(HexColor(e.color))
        canvas.setFillAlpha(e.opacity)
        if e.radius_mm:
            canvas.roundRect(*space.rect(e.frame_mm), pt(e.radius_mm), stroke=0, fill=1)
        else:
            canvas.rect(*space.rect(e.frame_mm), stroke=0, fill=1)

    def _barcode(self, canvas, space, e):
        """EAN-13 on a white label: the first digit beside the bars, six under each half, guard bars a little longer.
        Drawn in the label's own coordinates, so that it can stand upright along an edge as well."""
        f, pad, size = e.frame_mm, 1.6, 7.0
        canvas.saveState()
        if e.vertical:                                      # read from bottom to top, like the spine of a book
            canvas.translate(space.x(f.right), space.y(f.bottom))
            canvas.rotate(90)
            w, h = f.h, f.w
        else:
            canvas.translate(space.x(f.x), space.y(f.bottom))
            w, h = f.w, f.h
        canvas.setFillAlpha(1)
        canvas.setFillColor(HexColor("#FFFFFF"))
        canvas.rect(0, 0, w * MM_PT, h * MM_PT, stroke=0, fill=1)
        first = 2.4                                         # room for the first digit, left of the bars
        module = (w - 2 * pad - first) / 95
        figures = size * 25.4 / 72 * 0.8                    # height of the digits under the bars
        canvas.setFillColor(HexColor("#000000"))
        for i, (bit, guard) in enumerate(ean13_modules(e.digits)):
            if bit:
                low = pad + figures * (0.45 if guard else 1)
                canvas.rect((pad + first + i * module) * MM_PT, low * MM_PT, module * MM_PT, (h - pad - low) * MM_PT,
                            stroke=0, fill=1)
        font = "FiraSans-Regular"
        typography.draw_line(canvas, e.digits[0], font, size, 0, pad * MM_PT, pad * MM_PT)
        for half, digits in ((3, e.digits[1:7]), (50, e.digits[7:])):
            left, width = pad + first + half * module, 42 * module
            for j, d in enumerate(digits):
                x = (left + (j + 0.5) * width / 6) * MM_PT - typography.width_pt(d, font, size) / 2
                typography.draw_line(canvas, d, font, size, 0, x, pad * MM_PT)
        canvas.restoreState()

    def _rule(self, canvas, space, e):
        canvas.setFillColor(HexColor(e.color))
        canvas.rect(*space.rect(e.frame_mm), stroke=0, fill=1)

    def _gradient(self, canvas, space, e):
        """A one-pixel-wide alpha ramp. Stacked translucent strips would show seams."""
        base = HexColor(e.color)
        t = np.linspace(0, 1, 1024)
        t = t * t * (3 - 2 * t)
        ramp = np.empty((1024, 1, 4), dtype=np.uint8)
        ramp[..., :3] = [round(v * 255) for v in base.rgb()]
        ramp[:, 0, 3] = np.round((e.top_opacity + (e.bottom_opacity - e.top_opacity) * t) * 255)
        canvas.drawImage(ImageReader(Image.fromarray(ramp, "RGBA")), *space.rect(e.frame_mm), mask="auto")


def render_bytes(instances, source=None, assets=None, metadata=None, paper=True):
    buffer = io.BytesIO()
    PdfRenderer(source, assets, paper).render(instances, buffer, metadata)
    return buffer.getvalue()


def rasterise(pdf, page=0, dpi=72, trim=True, paper=True):
    """Render a finished PDF page to a Pillow image."""
    with PDFIUM:
        document = pypdfium2.PdfDocument(pdf if isinstance(pdf, bytes) else str(pdf))
        try:
            sheet = document[page]
            if trim:
                # PDFium renders the crop box; show the page as it looks after trimming.
                sheet.set_cropbox(*sheet.get_trimbox())
            if not paper:
                return sheet.render(scale=dpi / 72, fill_color=(0, 0, 0, 0)).to_pil().convert("RGBA")
            return sheet.render(scale=dpi / 72).to_pil().convert("RGB")
        finally:
            document.close()


def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f"{path.name}.{threading.get_ident()}.{os.getpid()}.tmp")
    temp.write_bytes(data)
    for _ in range(40):
        try:
            os.replace(temp, path)
            return
        except PermissionError:         # on Windows, while another request reads or writes the same file
            time.sleep(.025)
    temp.unlink(missing_ok=True)
    if not path.exists():
        raise PermissionError(f"{path.name} could not be written.")
