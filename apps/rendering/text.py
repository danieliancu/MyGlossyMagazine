"""Text measurement and line breaking with the fonts' own kerning.

The resolver and the renderer call the same `lay_out`, so what was checked is what is drawn.
"""
import math
import threading
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

import uharfbuzz as hb
from django.conf import settings
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from .units import mm, pt

# Room above the first baseline and below the last one, in em. Covers stacked accents such as Ă.
ASCENT, DESCENT = 0.95, 0.27
FEATURES = {"kern": True, "liga": False, "clig": False, "dlig": False, "calt": False}
_lock = threading.Lock()
_fonts = {}


class UnknownFont(ValueError):
    pass


@lru_cache(maxsize=1)
def font_files():
    return {p.stem: p for p in sorted(settings.FONT_DIR.glob("*/*.ttf"))}


def load_font(name):
    """Register with ReportLab once and return (harfbuzz font, units per em, glyph map)."""
    if name in _fonts:
        return _fonts[name]
    with _lock:
        if name not in _fonts:
            path = font_files().get(name)
            if path is None:
                raise UnknownFont(name)
            font = TTFont(name, str(path))
            pdfmetrics.registerFont(font)
            face = hb.Face(hb.Blob(path.read_bytes()))
            _fonts[name] = (hb.Font(face), face.upem, font.face.charToGlyph)
    return _fonts[name]


def clean(text):
    """Compose accents, so ș is one glyph, and drop characters that cannot be printed."""
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " "))
    return "".join(c for c in text if c == "\n" or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co", "Cn"))


def missing_glyphs(text, font):
    glyphs = load_font(font)[2]
    return sorted({c for c in text if c != "\n" and ord(c) not in glyphs})


@lru_cache(maxsize=50_000)
def advances(text, font):
    """Kerned advance of each character, in em."""
    shaper, upem, _ = load_font(font)
    out = [0.0] * len(text)
    if text:
        buffer = hb.Buffer()
        buffer.add_str(text)
        buffer.guess_segment_properties()
        hb.shape(shaper, buffer, FEATURES)
        for info, position in zip(buffer.glyph_infos, buffer.glyph_positions):
            out[info.cluster] += position.x_advance / upem
    return tuple(out)


def placed(text, font, tracking=0, even=False):
    """The advance of each character as it is drawn, without the tracking: kerned by the font, or spaced by eye (optical.py)."""
    if not even:
        return advances(text, font)
    from .optical import spacing

    return tuple(advances(c, font)[0] + change for c, change in zip(text, spacing(text, name=font, tracking=tracking)))


def width_pt(text, font, size, tracking=0, even=False):
    """Tracking applies between characters, not after the last one."""
    return (sum(placed(text, font, tracking, even)) + tracking * max(len(text) - 1, 0)) * size


@dataclass(frozen=True)
class Line:
    text: str
    x_mm: float      # relative to the frame
    baseline_mm: float
    head: bool = False      # a subhead within running text


HEAD = "## "        # a paragraph that begins so is a subhead of the running text around it


@dataclass(frozen=True)
class Head:
    """How the subheads of a running text are set: their own font, the text's size times `scale`, and a colour."""
    font: str
    scale: float = 1.0
    uppercase: bool = False
    color: str = "#000000"


@dataclass(frozen=True)
class Layout:
    lines: tuple
    height_mm: float
    fits: bool
    line_count: int
    cap: object = None      # the large first letter


@dataclass(frozen=True)
class Cap:
    text: str
    font: str
    size: float
    x_mm: float
    baseline_mm: float
    beside: float       # points taken from the lines it stands beside


@lru_cache(maxsize=2000)
def _ink(letter, font):
    """(left, right, top, bottom) of what is seen of a letter, in em."""
    shaper, upem, glyphs = load_font(font)
    seen = shaper.get_glyph_extents(glyphs[ord(letter)])
    return seen.x_bearing / upem, (seen.x_bearing + seen.width) / upem, seen.y_bearing / upem, (seen.y_bearing + seen.height) / upem


def may_drop(text, font):
    """Whether a text begins with a letter that can stand large."""
    return text[:1].isalpha() and not missing_glyphs(text[:1].upper(), font) and len(text[:1].upper()) == 1


def drop_cap(text, font, size, leading, cap, ascent):
    """The first letter as tall as the lines beside it: from the top of the first one's capitals to the last one's baseline.
    An accent, or the tail of a Q, stays within that height. `cap` is the DropCap of the style pack."""
    letter = text[0].upper()
    height = (cap.lines - 1) * leading + _ink("H", font)[2] * size
    left, right, top, bottom = _ink(letter, cap.font)
    flat = _ink("H", cap.font)[2]
    top, tail = top if top > flat * 1.08 else flat, -bottom if bottom < -flat * 0.08 else 0       # a round letter only overshoots
    em = height / (top + tail)
    return Cap(letter, cap.font, em, -mm(left * em), mm(ascent * size + (cap.lines - 1) * leading - tail * em), (right - left) * em + 0.55 * size)


def paragraphs(text, head=None):
    """[(paragraph, is a subhead)]. Without a Head the marks stay plain text; a subhead with nothing after it is left out."""
    found = [p for p in text.split("\n") if p.strip()]
    marked = [(p[len(HEAD):].strip() if head and p.startswith(HEAD) else p, bool(head) and p.startswith(HEAD)) for p in found]
    marked = [(p, h) for p, h in marked if p]
    while marked and marked[-1][1]:
        marked.pop()
    return marked


def break_lines(text, font, size, tracking, width, indent=0, even=False, beside=0, beside_lines=0, head=None):
    """Greedy, ragged-right. Returns ([(line, indent, is a subhead)], whether every word fits the measure).

    `indent` (points) marks the first line of every paragraph after the first, except after a subhead. The first
    `beside_lines` lines leave room for a drop cap, `beside` points. A subhead (Head) has an empty line before it.
    """
    lines, ok, after_head = [], True, False
    for number, (paragraph, is_head) in enumerate(paragraphs(text, head)):
        face, scale = (head.font, size * head.scale) if is_head else (font, size)
        if is_head:
            paragraph = paragraph.upper() if head.uppercase else paragraph
            if lines:
                lines.append(("", 0, False))
        start = indent if number and not is_head and not after_head else 0
        after_head = is_head
        current, inset = "", max(start, beside if len(lines) < beside_lines else 0)
        for word in paragraph.split(" "):
            if not word:
                continue
            trial = f"{current} {word}" if current else word
            if current and width_pt(trial, face, scale, tracking, even) > width - inset + 0.01:
                lines.append((current, inset, is_head))
                current, inset = word, beside if len(lines) < beside_lines else 0
            else:
                current = trial
            if current == word and width_pt(word, face, scale, tracking, even) > width - inset + 0.01:
                ok = False
        lines.append((current, inset, is_head))
    return lines, ok


@lru_cache(maxsize=None)
def cap_height(name):
    """How tall a font's capitals stand, in em (from the font itself; 0.7 when it does not say)."""
    load_font(name)
    height = getattr(pdfmetrics.getFont(name).face, "capHeight", 0) or 0
    return round(height / 1000, 3) if 0.4 < height / 1000 < 1 else 0.7


def block_height(lines, size, leading, ascent=ASCENT, descent=DESCENT):
    """Height in mm of a number of lines."""
    return mm((ascent + descent) * size + max(lines - 1, 0) * leading) if lines else 0


def lay_out(text, font, size, leading, tracking, width_mm, height_mm, *,
            align="left", valign="top", columns=1, gap_mm=5, max_lines=200, ascent=ASCENT, descent=DESCENT, even=False, drop=None,
            head=None):
    col_w = (width_mm - gap_mm * (columns - 1)) / columns
    if col_w <= 1:
        return Layout((), 0, False, 0)
    # Running text marks paragraphs with an indent; short display text does not need one.
    indent = 1.3 * size if max_lines > 20 and align == "left" else 0
    cap = drop_cap(text, font, size, leading, drop, ascent) if drop else None
    lines, ok = break_lines(text[1:] if cap else text, font, size, tracking, pt(col_w), indent, even,
                            cap.beside if cap else 0, drop.lines if cap else 0, head)
    room = math.floor((pt(height_mm) + 0.05 - (ascent + descent) * size) / leading) + 1
    per_column = max(math.ceil(len(lines) / columns), 1)
    fits = ok and per_column <= room and len(lines) <= max_lines
    height = block_height(min(per_column, len(lines)), size, leading, ascent, descent)
    top = max(height_mm - height, 0) if valign == "bottom" else 0
    set_lines = []
    for index, (line, inset, is_head) in enumerate(lines):
        column, row = divmod(index, per_column)
        if not line:
            continue
        face, scale = (head.font, size * head.scale) if is_head else (font, size)
        slack = col_w - mm(width_pt(line, face, scale, tracking, even))
        shift = {"left": mm(inset), "center": slack / 2, "right": slack}[align]
        set_lines.append(Line(line, column * (col_w + gap_mm) + shift, top + mm(ascent * size + row * leading), is_head))
    return Layout(tuple(set_lines), height, fits, len(lines), cap)


def fit(text, font, sizes, leading_ratio, tracking, width_mm, height_mm, **options):
    """Largest size in the permitted range that fits. Never goes below it and never cuts text."""
    low, high = sizes
    size = high
    while True:
        layout = lay_out(text, font, size, size * leading_ratio, tracking, width_mm, height_mm, **options)
        if layout.fits or size <= low:
            return size, layout
        size = max(low, size - (0.25 if size <= 14 else 1))


def draw_line(canvas, text, font, size, tracking, x, y, even=False):
    """Draw one kerned line at a PDF position. Runs without kerning stay whole, so text remains selectable."""
    load_font(font)
    face = pdfmetrics.getFont(font).face
    widths, default = face.charWidths, face.defaultWidth
    out = canvas.beginText()
    out.setFont(font, size)
    out.setCharSpace(tracking * size)
    start = cursor = x
    run = ""
    for char, advance in zip(text, placed(text, font, tracking, even)):
        run += char
        cursor += (advance + tracking) * size
        if abs(advance - widths.get(ord(char), default) / 1000) > 0.002:
            out.setTextOrigin(start, y)
            out.textOut(run)
            run, start = "", cursor
    if run:
        out.setTextOrigin(start, y)
        out.textOut(run)
    out.setCharSpace(0)
    canvas.drawText(out)


def split_to_fit(text, fits, whole_sentences=False):
    """Largest leading part, ending at a paragraph, sentence or word, for which fits(part) is true."""
    import re

    patterns = (r"\n+", r"(?<=[.!?…])\s+", r"\s+")
    for pattern in patterns[1:2] if whole_sentences else patterns:
        cuts = [m.start() for m in re.finditer(pattern, text)]
        low, high = 0, len(cuts)
        while low < high:
            middle = (low + high + 1) // 2
            if fits(text[:cuts[middle - 1]]):
                low = middle
            else:
                high = middle - 1
        if low and (cuts[low - 1] > len(text) * 0.15 or pattern == r"\s+" or whole_sentences):
            return text[:cuts[low - 1]].rstrip(), text[cuts[low - 1]:].lstrip()
    return "", text
