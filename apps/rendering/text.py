"""Text measurement and line breaking with the fonts' own kerning.

The resolver and the renderer call the same `lay_out`, so what was checked is what is drawn.
"""
import math
import re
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


@lru_cache(maxsize=20_000)
def clean(text):
    """Compose accents, so ș is one glyph, and drop characters that cannot be printed."""
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " "))
    return "".join(c for c in text if c == "\n" or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co", "Cn"))


# Words set bold, italic or underlined by the owner in the editor: <b>, <i> and <u> around them, nothing else.
TAG = re.compile(r"</?([biu])>", re.IGNORECASE)
SLANT = 0.21                # a face without an italic leans this much (tan 12 degrees)
BOLDER = 0.035              # and one without a bold is drawn with an outline this thick, in em
BOLD_FACES = ("Bold", "SemiBold", "ExtraBold", "Black")


def plain(text):
    """The words without their marks of style."""
    return TAG.sub("", text)


def tidy(text):
    """Only <b>, <i> and <u>, each closed where it was opened: what the editor sends, safe to keep."""
    text = re.sub(r"<(/?)(strong|em)>", lambda m: f"<{m.group(1)}{'b' if m.group(2) == 'strong' else 'i'}>", text, flags=re.I)
    text = re.sub(r"<(?!/?[biu]>)[^>]*>", "", text, flags=re.I)
    out, state = [], []
    for part in re.split(r"(</?[biu]>)", text, flags=re.I):
        found = TAG.fullmatch(part)
        if not found:
            out.append(part)
            continue
        tag = found.group(1).lower()
        if part[1] != "/" and tag not in state:
            state.append(tag)
            out.append(f"<{tag}>")
        elif part[1] == "/" and tag in state:
            state.remove(tag)
            out.append(f"</{tag}>")
    out += [f"</{t}>" for t in reversed(state)]
    joined = "".join(out)
    while (shorter := re.sub(r"<([biu])></\1>", "", joined)) != joined:
        joined = shorter
    return joined


def runs(text, start=frozenset()):
    """[(words, styles)] in order, `styles` the set of b, i and u they are set in; `start`: the styles open before."""
    out, state, at = [], set(start), 0
    for found in TAG.finditer(text):
        if found.start() > at:
            out.append((text[at:found.start()], frozenset(state)))
        tag = found.group(1).lower()
        (state.discard if found.group(0)[1] == "/" else state.add)(tag)
        at = found.end()
    if at < len(text):
        out.append((text[at:], frozenset(state)))
    return out


@lru_cache(maxsize=None)
def variant(font, bold, italic):
    """(font, drawn bolder, drawn leaning): the face of the same family for bold or italic words, or the face itself made
    so when the family has none."""
    family, _, weight = font.partition("-")
    weight = weight or "Regular"
    leaning = "Italic" in weight
    upright = weight.replace("Italic", "") or "Regular"
    heavy = upright in BOLD_FACES
    files = font_files()
    italic, bold = bool(italic and not leaning), bool(bold and not heavy)
    heavier = BOLD_FACES + ("Medium",) if upright in ("Regular", "Light", "ExtraLight") else BOLD_FACES

    def face(w, slant):
        return f"{family}-{'' if w == 'Regular' and slant else w}{'Italic' if slant else ''}"

    slant = italic or leaning
    for w in (heavier if bold else (upright,)):        # the face itself, in its family's files
        if face(w, slant) in files or (not slant and w == upright):
            return (face(w, slant) if face(w, slant) in files else font), False, False
    if bold and face(upright, slant) in files:            # italic, but no bold italic: the italic drawn bolder
        return face(upright, slant), True, False
    if italic and bold:                                  # bold, but no bold italic: the bold leaning
        for w in heavier:
            if face(w, False) in files:
                return face(w, False), False, True
    return font, bold, italic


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


@lru_cache(maxsize=200_000)
def width_pt(text, font, size, tracking=0, even=False):
    """Tracking applies between characters, not after the last one. Words in <b>, <i> or <u> are measured in their face."""
    if "<" in text and TAG.search(text):
        parts = [(words, variant(font, "b" in styles, "i" in styles)[0]) for words, styles in runs(text) if words]
        return sum(width_pt(words, face, size, tracking, even) for words, face in parts) + tracking * size * max(len(parts) - 1, 0)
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
    """Whether a text begins with a letter that can stand large (not one the owner set in a style of its own)."""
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
    """[(paragraph, is a subhead)]. Without a Head the marks stay plain text; a subhead with nothing after it is left out.
    An empty line typed between paragraphs stays: an empty line in print. Those before the first words and after the last do not."""
    found = [p if p.strip() else "" for p in text.split("\n")]
    while found and not found[0]:
        found.pop(0)
    while found and not found[-1]:
        found.pop()
    marked = [(p[len(HEAD):].strip() if head and p.startswith(HEAD) else p, bool(head) and p.startswith(HEAD)) for p in found]
    marked = [(p, h) for p, h in marked if p or not h]
    while marked and marked[-1][1]:
        marked.pop()
    return marked


BALANCED = 4        # display text of at most so many lines has lines of even length (the Art Director's)


def _greedy(words, face, scale, tracking, even, width, inset):
    """[(line, inset)] of one paragraph, the first line indented by `inset`, and whether every word fits."""
    out, current, ok = [], "", True
    for word in words:
        if not word:
            continue
        trial = f"{current} {word}" if current else word
        if current and width_pt(trial, face, scale, tracking, even) > width - inset + 0.01:
            out.append((current, inset))
            current, inset = word, 0
        else:
            current = trial
        if current == word and width_pt(word, face, scale, tracking, even) > width - inset + 0.01:
            ok = False
    out.append((current, inset))
    return out, ok


def _tuned(words, face, scale, tracking, even, width, inset, balance):
    """The Art Director's line breaks: a short display text with lines as even as the same number of lines allows
    (never one long line and one short), and no paragraph ending in one word alone when the line above can give it one."""
    para, ok = _greedy(words, face, scale, tracking, even, width, inset)
    if balance and ok and 2 <= len(para) <= BALANCED:
        low, high = width / len(para) * 0.8, width
        for _ in range(14):                 # the narrowest measure that keeps the same number of lines
            middle = (low + high) / 2
            trial, good = _greedy(words, face, scale, tracking, even, middle, inset)
            if good and len(trial) == len(para):
                para, high = trial, middle
            else:
                low = middle
    if len(para) >= 2 and " " not in para[-1][0] and para[-2][0].count(" ") >= 2:
        rest, moved = para[-2][0].rsplit(" ", 1)
        last = f"{moved} {para[-1][0]}"
        if width_pt(last, face, scale, tracking, even) <= width - para[-1][1] + 0.01:
            para[-2:] = [(rest, para[-2][1]), (last, para[-1][1])]
    return para, ok


OPENING = "“‘\"'«„"


def _hanging(line):
    """The opening quotation mark a line begins with, which the Art Director lets hang in the margin, or ''."""
    bare = TAG.sub("", line)
    return bare[0] if bare[:1] and bare[0] in OPENING and len(bare) > 1 else ""


def break_lines(text, font, size, tracking, width, indent=0, even=False, beside=0, beside_lines=0, head=None, balance=False):
    """Ragged-right. Returns ([(line, indent, is a subhead)], whether every word fits the measure).

    `indent` (points) marks the first line of every paragraph after the first, except after a subhead. The first
    `beside_lines` lines leave room for a drop cap, `beside` points. A subhead (Head) has an empty line before it.
    `balance`: a short display text, whose lines are made even. Beside a drop cap the lines are broken greedily.
    """
    lines, ok, after_head = [], True, False
    state = frozenset()             # the styles still open where a paragraph begins
    for number, (paragraph, is_head) in enumerate(paragraphs(text, head)):
        face, scale = (head.font, size * head.scale) if is_head else (font, size)
        if is_head:
            paragraph = paragraph.upper() if head.uppercase else paragraph
            if lines:
                lines.append(("", 0, False))
        start = indent if number and not is_head and not after_head else 0
        after_head = is_head or not paragraph          # nor after an empty line
        current, inset = "", max(start, beside if len(lines) < beside_lines else 0)
        words, state = _whole(paragraph, state)
        if len(lines) >= beside_lines:          # clear of a drop cap: the Art Director's breaks
            para, good = _tuned(words, face, scale, tracking, even, width, start, balance)
            ok = ok and good
            lines.extend((line, at, is_head) for line, at in para)
            continue
        for word in words:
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
    return [(_joined(line), inset, is_head) for line, inset, is_head in lines], ok


def _whole(paragraph, state):
    """The words of a paragraph, each with the marks of its styles around it, so that any line of them stands by itself;
    and the styles still open at its end."""
    if "<" not in paragraph and not state:
        return paragraph.split(" "), state
    words = []
    for word in paragraph.split(" "):
        parts = runs(word, state)
        state = frozenset(state if not parts else _after(word, state))
        words.append("".join(_marked(w, styles) for w, styles in parts))
    return words, state


def _after(text, state):
    state = set(state)
    for found in TAG.finditer(text):
        (state.discard if found.group(0)[1] == "/" else state.add)(found.group(1).lower())
    return state


def _marked(words, styles):
    order = [t for t in "biu" if t in styles]
    return "".join(f"<{t}>" for t in order) + words + "".join(f"</{t}>" for t in reversed(order))


def _joined(line):
    """One run of a style across the spaces between its words."""
    if "<" not in line:
        return line
    while (shorter := re.sub(r"((?:</[biu]>)+) ((?:<[biu]>)+)", lambda m: " " if _same(m.group(1), m.group(2)) else m.group(0), line)) != line:
        line = shorter
    return re.sub(r"<([biu])></\1>", "", line)


def _same(closed, opened):
    return sorted(re.findall(r"[biu]", closed)) == sorted(re.findall(r"[biu]", opened))


@lru_cache(maxsize=None)
def cap_height(name):
    """How tall a font's capitals stand, in em (from the font itself; 0.7 when it does not say)."""
    load_font(name)
    height = getattr(pdfmetrics.getFont(name).face, "capHeight", 0) or 0
    return round(height / 1000, 3) if 0.4 < height / 1000 < 1 else 0.7


def block_height(lines, size, leading, ascent=ASCENT, descent=DESCENT):
    """Height in mm of a number of lines."""
    return mm((ascent + descent) * size + max(lines - 1, 0) * leading) if lines else 0


def _columns(lines, columns):
    """(column, row) of every line: the columns share the lines evenly, but a subhead never ends a column (it goes on
    with its words), and a column never starts with the empty line before a subhead."""
    count = len(lines)
    per = max(math.ceil(count / columns), 1)
    starts = [0]
    for k in range(1, columns):
        cut = max(k * per, starts[-1] + 1)
        if cut >= count:
            break
        while cut - 1 > starts[-1] and lines[cut - 1][2]:
            cut -= 1
        starts.append(cut)
    placed = [None] * count
    for k, start in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else count
        row = 0
        for index in range(start, end):
            if row == 0 and not lines[index][0]:
                placed[index] = (k, 0)          # an empty line at the head of a column takes no room
                continue
            placed[index] = (k, row)
            row += 1
    return placed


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
                            cap.beside if cap else 0, drop.lines if cap else 0, head,
                            balance=max_lines <= BALANCED and columns == 1 and not indent)
    room = math.floor((pt(height_mm) + 0.05 - (ascent + descent) * size) / leading) + 1
    placed = _columns(lines, columns)
    per_column = max(max((row for _, row in placed), default=0) + 1, 1)
    fits = ok and per_column <= room and len(lines) <= max_lines
    height = block_height(min(per_column, len(lines)), size, leading, ascent, descent)
    top = max(height_mm - height, 0) if valign == "bottom" else 0
    set_lines = []
    for (line, inset, is_head), (column, row) in zip(lines, placed):
        if not line:
            continue
        face, scale = (head.font, size * head.scale) if is_head else (font, size)
        slack = col_w - mm(width_pt(line, face, scale, tracking, even))
        shift = {"left": mm(inset), "center": slack / 2, "right": slack}[align]
        if align == "left" and (mark := _hanging(line)):     # the quotation mark hangs in the margin: the letters stay in line
            shift -= mm(width_pt(mark, face, scale, tracking, even))
        set_lines.append(Line(line, column * (col_w + gap_mm) + shift, top + mm(ascent * size + row * leading), is_head))
    return Layout(tuple(set_lines), height, fits, len(lines), cap)


def fit(text, font, sizes, leading_ratio, tracking, width_mm, height_mm, leading_pt=None, **options):
    """Largest size in the permitted range that fits. Never goes below it and never cuts text. `leading_pt`: the same
    leading at every size (running text on the baseline grid), in place of `leading_ratio`."""
    low, high = sizes
    size = high
    while True:
        layout = lay_out(text, font, size, leading_pt or size * leading_ratio, tracking, width_mm, height_mm, **options)
        if layout.fits or size <= low:
            return size, layout
        size = max(low, size - (0.25 if size <= 14 else 1))


def draw_line(canvas, text, font, size, tracking, x, y, even=False):
    """Draw one kerned line at a PDF position. Runs without kerning stay whole, so text remains selectable. Words in <b>,
    <i> or <u> are drawn in their face, made bolder or leaning where the family has none, and underlined."""
    if "<" in text and TAG.search(text):
        for words, styles in runs(text):
            if not words:
                continue
            face, bolder, leaning = variant(font, "b" in styles, "i" in styles)
            wide = width_pt(words, face, size, tracking, even)
            canvas.saveState()
            canvas.setStrokeColor(canvas._fillColorObj)
            if leaning:
                canvas.transform(1, 0, SLANT, 1, -SLANT * y, 0)
            if bolder:
                canvas.setLineWidth(BOLDER * size)
            _draw(canvas, words, face, size, tracking, x, y, even, 2 if bolder else 0)
            canvas.restoreState()
            if "u" in styles:
                canvas.saveState()
                canvas.setStrokeColor(canvas._fillColorObj)
                canvas.setLineWidth(size * 0.05)
                canvas.line(x, y - size * 0.12, x + wide, y - size * 0.12)
                canvas.restoreState()
            x += wide + tracking * size
        return
    _draw(canvas, text, font, size, tracking, x, y, even)


def _draw(canvas, text, font, size, tracking, x, y, even=False, mode=0):
    load_font(font)
    face = pdfmetrics.getFont(font).face
    widths, default = face.charWidths, face.defaultWidth
    out = canvas.beginText()
    out.setFont(font, size)
    if mode:
        out.setTextRenderMode(mode)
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
