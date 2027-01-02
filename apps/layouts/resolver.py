"""Template + style pack + content -> Instance. All adaptive geometry happens here."""
import json
from functools import lru_cache
import re
import unicodedata
from dataclasses import dataclass, field

from apps.rendering.images import best_anchor, crop_box, oriented, turned_box, turned_point
from apps.rendering.text import HEAD, Head, block_height, cap_height, clean, fit, may_drop, plain, width_pt
from apps.rendering.units import mm

from . import art, rules, spacing
from .constraints import intersect
from .registry import EDITION, EDITION_SLOTS, get_style, get_template, within
from .schema import Lean, RUNNING
from .schema import (Anchor, Content, PhotoPlacement, ContentsRow, DrawnArt, DrawnCircle, DrawnContents, DrawnGradient, DrawnImage, DrawnRect, DrawnBarcode, DrawnRule,
                     DrawnText, Frame, Instance, Subhead)


@dataclass(frozen=True)
class Facts:
    """What is known about a photograph that decides its crop."""
    width: int
    height: int
    focus: tuple = (0.5, 0.45)
    keep: tuple = ()               # (kind, x1, y1, x2, y2) in 0..1


@dataclass
class Setting:
    """Facts about the issue that a page needs but does not own."""
    style_id: str
    bleed_mm: float = 3
    title: str = ""
    contents: list = field(default_factory=list)   # [(title, page)]
    unwritten: frozenset = frozenset()             # first pages of the chapters whose title is still blind text
    inside: list = field(default_factory=list)     # [(page, asset id, turn, mirror)]: the main photograph of every page inside
    facts: dict = field(default_factory=dict)      # asset id -> Facts
    captions: dict = field(default_factory=dict)   # asset id -> words of the user
    suggested: dict = field(default_factory=dict)  # asset id -> caption proposed by the AI, left out when it does not fit
    everywhere: bool = False                       # the proposed captions also stand where otherwise only the user's words do
    masthead: dict = field(default_factory=dict)   # the look's typeface and colour for the name on the cover
    tone: object = None                            # (asset id, box 0..1) -> colours of the patches beneath; None: not known
    barcode_at: str = ""                           # a place the bar code should take when it is free: corner, beside_name...
    barcode: bool = True                           # False: the owner took it off the cover
    colours: str = ""                              # on a cover whose words adapt: "" by themselves, "accent", "light" or "dark"
    accent: str = ""                               # the look's own accent (Wedding: its pink), in place of the design's
    day: str = ""                                  # the day most photographs were taken ("14 June"); "" when the cameras do not say
    accents: tuple = ()                            # the look's accent and its alternatives, for titles that follow a photograph
    horizon: object = None                         # asset id -> height of its horizon (0..1), or None; None: not known
    look: str = ""                                 # the collection: its typography (rules.py), when it has one


@lru_cache(maxsize=64)
def _cut_sides(style_id):
    """{art: [sides]}: where the photograph itself cut an accessory (art/edges.json, written by tools/cutout.py)."""
    from .registry import home
    path = home(style_id) / "art" / "edges.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _mirrored_art(style_id, src, edges, flip):
    """A large accessory is mirrored when a side the photograph cut it on would face the page instead of its edge."""
    outer = {{"left": "right", "right": "left"}.get(edge, edge) if flip else edge for edge in edges}
    cut = set(_cut_sides(style_id).get(src, [])) & {"left", "right"}
    turned = {{"left": "right", "right": "left"}[side] for side in cut}
    return bool(cut - outer) and turned <= outer


def bled(frame, edges, amount, flip=False):
    if flip:
        edges = [{"left": "right", "right": "left"}.get(edge, edge) for edge in edges]
    x, y, right, bottom = frame.x, frame.y, frame.right, frame.bottom
    x -= amount * ("left" in edges)
    y -= amount * ("top" in edges)
    right += amount * ("right" in edges)
    bottom += amount * ("bottom" in edges)
    return Frame(x=x, y=y, w=right - x, h=bottom - y)


@lru_cache(maxsize=20_000)
def _opened(text, leading):
    """The leading of a title in capitals, opened where a mark above or below one of its letters would touch the next line
    ("FETIȚA / ÎMPREUNĂ"): tight capitals leave no room for the marks."""
    marks = {c for c in unicodedata.normalize("NFD", text) if unicodedata.combining(c)}
    below = {c for c in marks if unicodedata.combining(c) in (202, 220)}         # a cedilla, a comma
    return max(leading, 1.15 if below and marks - below else 1.02) if marks else leading


def _accented(value):
    return any(c.isupper() and len(d := unicodedata.normalize("NFD", c)) > 1 and unicodedata.combining(d[1]) == 230
               for c in value)


def _proposed(slot, content, setting):
    if not slot.startswith("caption_") or slot in content.texts:
        return False
    photo = content.photos.get(slot.removeprefix("caption_"))
    return bool(photo) and photo.asset_id not in setting.captions


def text_for(element, content, setting, first_page):
    """A slot's own text, then automatic values, then the placeholder of the preview. Nothing is invented."""
    slot = element.slot
    if content.texts.get(slot) or slot in content.edited:
        return content.texts.get(slot, "")
    if slot.startswith("caption_"):
        photo = content.photos.get(slot.removeprefix("caption_"))
        if photo and photo.asset_id in setting.captions:
            return setting.captions[photo.asset_id]
        if element.own_only:
            return setting.suggested.get(photo.asset_id, "") if photo and setting.everywhere else ""
        return setting.suggested.get(photo.asset_id) or content.placeholder.get(slot, "") if photo else ""
    if slot in ("folio", "folio_left"):
        return str(first_page)
    if slot == "folio_right":
        return str(first_page + 1)
    if slot in ("running_head", "running_head_right"):
        # the name on the cover, as the owner last wrote it, in the face of its logo; the name of the chapter the page is
        # in only where the rules ask for it
        return _chapter(setting, first_page) if rules.typography(setting.look) and rules.rules().running.words == "chapter" else setting.title
    if slot == "running_title":
        return setting.title
    if element.day and setting.day:
        return setting.day
    return content.placeholder.get(slot) or element.default_text


def _chapter(setting, page):
    """The title of the chapter a page belongs to: the last one that begins on it or before; the name on the cover before
    the first."""
    begun = [row for row in setting.contents if row[1] <= page and row[0]]
    return max(begun, key=lambda row: row[1])[0] if begun else setting.title


def _snapped(frame, size, ascent, step_mm, top, valign, room_bottom):
    """The frame of running text moved so that its first baseline stands on the baseline grid (lines `step_mm` apart from
    the top of the type area): down to the next line, or up when going down would take it past what is beneath."""
    import math
    rise = mm(ascent * size)
    first = frame.y + rise
    k = (first - top) / step_mm
    down, up = top + math.ceil(k - 1e-6) * step_mm, top + math.floor(k + 1e-6) * step_mm
    room_above = up >= top + rise - 0.01           # going up never takes its letters above the type area
    shift = up - first if room_above and (valign == "bottom" or frame.bottom + down - first > room_bottom + 0.01) else down - first
    return Frame(x=frame.x, y=frame.y + shift, w=frame.w, h=frame.h)


def _on_grid(drawn, ids, step_mm, top, bottom):
    """The running text on the baseline grid once everything has found its place (a band gone down beneath its photographs,
    words moved off a face or off another text): each first baseline on the line nearest to it that keeps it clear of what
    it was clear of, down first, never out of the type area."""
    import math
    out = list(drawn)
    for index, d in enumerate(out):
        if d.id not in ids or d.overflow:
            continue
        f, rise = d.frame_mm, mm(d.ascent * d.size_pt)
        k = (f.y + rise - top) / step_mm
        if abs(k - round(k)) < 1e-4:
            continue
        clear = [o.frame_mm for o in out if o is not d and o.id not in d.overlaps and d.id not in o.overlaps and o.frame_mm.h > 0.01
                 and o.type in ("text", "image", "art", "contents", "circle") and not intersect(o.frame_mm, f)]
        options = sorted({math.ceil(k), math.floor(k)}, key=lambda n: (n < k, abs(n - k)))
        for n in options:
            y = top + n * step_mm - rise
            moved = Frame(x=f.x, y=y, w=f.w, h=f.h)
            if y >= top - 0.01 and moved.bottom <= bottom + 0.01 and not any(intersect(moved, c) for c in clear):
                out[index] = d.model_copy(update={"frame_mm": moved})
                break
    return out


def _sample(slot, value, content):
    """Whether these words are the blind text of the preview."""
    return bool(value) and not content.texts.get(slot) and slot not in content.edited \
        and value == clean(content.placeholder.get(slot, "")).strip()


LONG = 350      # characters from which a text may begin with a large letter


def _drop_cap(e, value, align, style, leads=None):
    """The large first letter of this text, or None. The main running text of a page (slot body) always begins with one, in
    every magazine; another running text only when it is the one of its page or spread and long enough: one large letter a
    spread.
    Never before a quotation mark or a figure."""
    cap = style.drop_cap
    if not cap or e.style != "body" or not may_drop(value, cap.font):
        return None
    if leads is not None and e.id not in leads:
        return None
    if not main_text(e) and (align != "left" or e.valign != "top" or len(value) < LONG):
        return None
    return cap.model_copy(update={"color": style.colour(cap.color)})


def _light(colour):
    """Whether a colour (#RRGGBB) is a light one, as white words on a dark page."""
    r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b > 140


def main_text(e):
    """Whether a text is the main running text of its page."""
    return e.style == "body" and e.slot == "body"


def _leads(template, texts):
    """The one running text of a page, or of a whole spread, that is set in the design's running face, with its large first
    letter: the main text (slot body) where it stands, otherwise the largest. Any other running text of that page or spread
    is set without serifs: one large letter a spread."""
    running = [e for e in template.texts if e.style == "body" and texts.get(e.slot)]
    if not running:
        return set()
    return {max(running, key=lambda e: (main_text(e), e.frame_mm.w * e.frame_mm.h)).id}


TIP_TITLE_PT = 18      # the most a Top tip's title is set at: large, in capitals, as wide as its badge allows




def _tip(e, frame, style):
    """A Top tip in every magazine: its title large and in capitals, its words as large and as heavy as the subheads of the
    running text (smaller only where they would not fit). The sizes and what changes in the text style, or None."""
    if not re.match(r"^tip_title(_\d+)?$", e.slot or "") and not re.match(r"^tip(_\d+)?$", e.slot or ""):
        return None
    label, body = style.text_styles["label"], style.text_styles["body"]
    if e.slot.startswith("tip_title"):
        most = max(min(TIP_TITLE_PT, frame.h / e.max_lines / max(label.leading, 1) / 0.3528), label.size_pt[0])
        return (label.size_pt[0], round(most, 1)), {"uppercase": True}
    head = round(body.size_pt[1] * Subhead.model_fields["scale"].default, 1)
    return (style.text_styles["caption"].size_pt[0], head), {"font": label.font}


TIP_GAP_MM = 1.5      # between a Top tip's title and its words


def _tips_centred(drawn, template):
    """A Top tip's title and its words stand together, one under the other, and the two of them in the middle of the badge:
    however many lines the words take, no empty room between them and none left only at the bottom."""
    planned = {e.id: e for e in template.elements}
    by_slot = {d.slot: i for i, d in enumerate(drawn) if d.type == "text"}
    for slot, t in list(by_slot.items()):
        found = re.match(r"^tip_title(_\d+)?$", slot)
        if not found:
            continue
        w = by_slot.get(f"tip{found.group(1) or ''}")
        title, words = drawn[t], drawn[w] if w is not None else None
        if title.overflow or words is not None and words.overflow:
            continue
        top = planned[title.id].frame_mm.y
        bottom = max(planned[d.id].frame_mm.bottom for d in (title, words) if d is not None)
        badge = next((e for e in template.elements if e.type == "circle" and e.shown_with == f"tip{found.group(1) or ''}"), None)
        middle = badge.frame_mm.y + badge.frame_mm.h / 2 if badge else (top + bottom) / 2
        height = title.frame_mm.h + (TIP_GAP_MM + words.frame_mm.h if words is not None else 0)
        start = min(max(middle - height / 2, top), max(bottom - height, top))
        drawn[t] = title.model_copy(update={"frame_mm": Frame(x=title.frame_mm.x, y=round(start, 2), w=title.frame_mm.w, h=title.frame_mm.h)})
        if words is not None:
            y = start + title.frame_mm.h + TIP_GAP_MM
            drawn[w] = words.model_copy(update={"frame_mm": Frame(x=words.frame_mm.x, y=round(y, 2), w=words.frame_mm.w, h=words.frame_mm.h)})
    return drawn


SETTLE_MM = 3          # room left beneath the words under the photographs: past this, the photographs grow down over it
BAND_MM = 14           # the words of a band start at most this far beneath the photographs above them
WITH_PHOTO_MM = 30     # a caption or a shade this near a photograph's foot goes down with it


def _settled(drawn, template):
    """Words set in a band beneath the photographs (a headline, its standfirst, an article) that end short of the band's
    foot leave empty paper above the page number: the photographs above grow down by as much, and the words go down with
    them, so the last line stands where the band ends (Christmas Home, pages 8-9: an article kept from another layout,
    shorter than its place). A caption or a shade at a photograph's foot goes down with it. Pages that are not built so
    (words beside the photographs, a photograph beneath the words) and words that do not fit stay as they are."""
    planned = {e.id: e.frame_mm for e in template.elements}
    texts = [d for d in drawn if d.type == "text" and d.slot not in RUNNING and not d.slot.startswith(("caption_", "tip"))
             and d.id in planned]
    images = [d for d in drawn if d.type == "image" and d.id in planned]
    if not texts or not images:
        return drawn
    under = [d for d in texts if not any(intersect(planned[d.id], planned[i.id]) for i in images)]
    if not under:
        return drawn
    top = min(planned[d.id].y for d in under)
    above = [i for i in images if planned[i.id].bottom <= top + 0.5]
    if not above:
        return drawn
    foot = max(planned[i.id].bottom for i in above)
    band = [d for d in under if foot - 0.5 <= planned[d.id].y <= foot + BAND_MM]
    if not band or len(band) != len(under) or any(d.overflow for d in band):
        return drawn
    left, right = min(d.frame_mm.x for d in band), max(d.frame_mm.right for d in band)
    grown = [i for i in above if abs(planned[i.id].bottom - foot) < 1 and i.frame_mm.right > left and i.frame_mm.x < right]
    # nothing else stands in the band: a photograph or a drawing beneath the photographs' foot is another design
    others = [d for d in drawn if d.type in ("image", "art") and d not in grown and d.id in planned and planned[d.id].y >= foot - 0.5
              and d.frame_mm.x < right and d.frame_mm.right > left]
    if not grown or others:
        return drawn
    slack = max(planned[d.id].bottom for d in band) - max(d.frame_mm.bottom for d in band)
    if slack <= SETTLE_MM:
        return drawn
    move = lambda d, dy, dh=0: d.model_copy(update={"frame_mm": Frame(x=d.frame_mm.x, y=round(d.frame_mm.y + dy, 2),
                                                                         w=d.frame_mm.w, h=round(d.frame_mm.h + dh, 2))})
    feet = [i.frame_mm for i in grown]
    at_foot = lambda d: any(f.x - 0.5 <= d.frame_mm.x and d.frame_mm.right <= f.right + 0.5 and f.y <= d.frame_mm.y
                            and f.bottom - WITH_PHOTO_MM <= d.frame_mm.bottom <= f.bottom + 0.5 for f in feet)
    movers = [d for d in drawn if d.type in ("text", "gradient", "rect") and d not in texts and at_foot(d)
              and not (d.type == "text" and d.slot in RUNNING)]
    # nothing else may stand where the photographs grow: a caption set beneath its photograph, another photograph
    for d in drawn:
        if d in grown or d in band or d in movers or d.frame_mm.h <= 0.01:
            continue
        if any(d.frame_mm.x < f.right - 0.5 and d.frame_mm.right > f.x + 0.5 and d.frame_mm.bottom > f.bottom + 0.5
               and d.frame_mm.y < f.bottom + slack for f in feet):
            return drawn
    out = []
    for d in drawn:
        if d in grown:
            out.append(move(d, 0, slack))
        elif d in band:
            out.append(move(d, slack))
        elif d in movers:
            out.append(move(d, slack))
        else:
            out.append(d)
    return out


def _plain_face(style):
    """The face without serifs of a design, for a page's second running text: its captions'."""
    return style.text_styles["caption"].font


def _noted(drawn, e, style, notes):
    """Contents whose titles stand in a text style of their own, with as much of each chapter's standfirst beneath as the
    row holds, cut after a whole word."""
    title, note = style.text_styles[e.title_style], style.text_styles[e.note_style or "caption"]
    width, row = drawn.frame_mm.w - drawn.number_mm, drawn.row_mm
    upper = title.uppercase or e.upper
    shown = [r.title.upper() if upper else r.title for r in drawn.rows]
    small, leading = note.size_pt[1], note.size_pt[1] * note.leading

    def lines(text, font, size, most, tracking=0):
        found, words = [], text.split()
        while words and len(found) < most:
            line = words.pop(0)
            while words and mm(width_pt(f"{line} {words[0]}", font, size, tracking)) <= width:
                line += " " + words.pop(0)
            found.append(line)
        if words and found:
            last = found[-1]
            while last and mm(width_pt(last + "…", font, size, tracking)) > width:
                last = last.rsplit(" ", 1)[0] if " " in last else ""
            found[-1] = last.rstrip(",;:") + "…"
        return found

    def broken(size):
        return [lines(t, title.font, size, 2, title.tracking) for t in shown]

    size = title.size_pt[1]
    while size > title.size_pt[0] and any(len(" ".join(b)) < len(t) or any(mm(width_pt(x, title.font, size, title.tracking)) > width for x in b)
                                          for b, t in zip(broken(size), shown)):
        size -= 0.25
    titles = broken(size)
    overflow = any(not b for b in titles)           # a title too long for two lines ends in an ellipsis, as a note does
    rows = []
    for r, n, b in zip(drawn.rows, notes + [""] * len(drawn.rows), titles):
        room = int((row - mm(size * 1.2) * len(b) - mm(size * 0.5) - 1.5) // mm(leading))
        rows.append(r.model_copy(update={"note": lines(n, note.font, small, max(room, 0)), "lines": b}))
    return drawn.model_copy(update={"rows": rows, "title_font": title.font, "title_size": size, "title_upper": upper,
                                    "note_font": note.font, "note_size": small, "note_leading": leading,
                                    "note_color": style.colour(e.note_color), "overflow": drawn.overflow and not rows or overflow})


def _subhead(e, value, style):
    """How the subheads of this running text are set, or None: only running text that has some."""
    if e.style != "body" or not (value.startswith(HEAD) or f"\n{HEAD}" in value):
        return None
    label, cap = style.text_styles["label"], style.drop_cap
    return Subhead(font=label.font, uppercase=e.subheads_upper, color=style.colour(cap.color if cap else "accent"))


GAP_MM = 4      # kept free between a text that grew and whatever stands beneath it


def _room(e, frame, template, mirrored, texts, content):
    """How far a text may grow when it does not fit: down to what stands beneath it, or the safe margin; up instead when
    it is set from the bottom. What it is meant to lie on (a photograph, a panel) also holds it in."""
    if e.shown_with and e.shown_with.startswith("tip") or re.match(r"^tip(_title)?(_\d+)?$", e.slot or ""):
        return frame                    # the words of a badge stay inside its circle
    width, height, margin = template.canvas_width, template.trim_mm.height, template.safe_margin_mm
    down = e.valign == "top"
    limit = height - margin if down else margin
    for o in template.elements:
        if o.id == e.id or o.id in e.overlaps or e.id in o.overlaps or o.type == "gradient":
            continue
        if o.type == "text" and (not texts.get(o.slot) or o.slot in RUNNING) or o.type == "image" and o.slot not in content.photos:
            continue
        if o.shown_with and not (texts.get(o.shown_with) or o.shown_with in content.photos):
            continue
        f = o.frame_mm
        if o.outer and mirrored:
            f = Frame(x=width - f.right, y=f.y, w=f.w, h=f.h)
        if f.x >= frame.right - 0.5 or f.right <= frame.x + 0.5:
            continue                                    # beside it, not in its way
        if f.y <= frame.y + 0.1 and f.bottom >= frame.bottom - 0.1:
            limit = min(limit, f.bottom) if down else max(limit, f.y)        # it lies on this
        elif down and f.y >= frame.bottom - 0.5:
            limit = min(limit, f.y - GAP_MM)
        elif not down and f.bottom <= frame.y + 0.5:
            limit = max(limit, f.bottom + GAP_MM)
    return Frame(x=frame.x, y=frame.y, w=frame.w, h=max(limit - frame.y, frame.h)) if down else \
        Frame(x=frame.x, y=min(limit, frame.y), w=frame.w, h=max(frame.bottom - limit, frame.h))


def _beneath(frame, drawn, setting):
    """The colours of the photograph under a frame, as it is cropped on the page. None when they are not known."""
    if setting.tone is None:
        return None
    middle = (frame.x + frame.w / 2, frame.y + frame.h / 2)
    for e in reversed(drawn):
        f = e.frame_mm
        if e.type != "image" or not e.asset_id or not (f.x <= middle[0] <= f.right and f.y <= middle[1] <= f.bottom):
            continue
        facts = setting.facts.get(e.asset_id)
        if facts is None:
            return None
        width, height = oriented(facts.width, facts.height, e.turn)
        left, top, right, bottom = crop_box(width, height, f.w / f.h, e.crop.x, e.crop.y, e.zoom)
        u = lambda x: (left + (x - f.x) / f.w * (right - left)) / width
        v = lambda y: (top + (y - f.y) / f.h * (bottom - top)) / height
        box = (max(u(frame.x), 0), max(v(frame.y), 0), min(u(frame.right), 1), min(v(frame.bottom), 1))
        if not (box[2] > box[0] and box[3] > box[1]):
            return None
        if e.turn or e.mirror:                  # the colours are read from the photograph as it is on disk
            box = turned_box(*box, e.turn, e.mirror, back=True)
        return _veiled(setting.tone(e.asset_id, box), frame, drawn)
    return None


def _veiled(patches, frame, drawn, across=12, down=4):
    """The patches as they are seen: with the scrims and tints already laid over the photograph."""
    if not patches or isinstance(patches[0], (int, float)) or len(patches) != across * down:
        return patches
    veils = [v for v in drawn if v.type in ("gradient", "rect")]
    seen = []
    for k, colour in enumerate(patches):
        x, y = frame.x + (k % across + 0.5) * frame.w / across, frame.y + (k // across + 0.5) * frame.h / down
        colour = tuple(float(c) for c in colour)
        for v in veils:
            f = v.frame_mm
            if not (f.x <= x <= f.right and f.y <= y <= f.bottom):
                continue
            if v.type == "gradient":
                t = min(max((y - f.y) / f.h, 0), 1)
                t = t * t * (3 - 2 * t)
                alpha = v.top_opacity + (v.bottom_opacity - v.top_opacity) * t
            else:
                alpha = v.opacity
            over = tuple(int(v.color[i:i + 2], 16) for i in (1, 3, 5))
            colour = tuple(c * (1 - alpha) + o * alpha for c, o in zip(colour, over))
        seen.append(colour)
    return seen


SHADE_MM = 14                           # how far the shade behind a name reaches beyond its letters
SHADES = [n / 100 for n in range(15, 46, 5)]     # its strengths: the weakest that makes the words readable, or the last


def _shade(id_, frame, template, bleed, colour, strength):
    """A soft shade behind a name, fading out SHADE_MM above and below it. Near the top or the bottom of the page it
    runs out to that edge instead, so no band floats in the picture. It spans its page only, never the facing one."""
    width, height = template.trim_mm.width, template.trim_mm.height
    page = min(int(max(frame.x + frame.w / 2, 0) // width), max(round(template.canvas_width / width) - 1, 0))
    left = page * width - (bleed if page == 0 else 0)
    right = (page + 1) * width + (bleed if (page + 1) * width >= template.canvas_width - 0.01 else 0)
    band = lambda top, bottom, a, b, part: DrawnGradient(
        type="gradient", id=f"{id_}_shade{part}", overlaps=[id_], color=colour, top_opacity=a, bottom_opacity=b,
        frame_mm=Frame(x=left, y=top, w=right - left, h=max(bottom - top, 0.1)))
    top, bottom = frame.y - SHADE_MM, frame.bottom + SHADE_MM
    if frame.y < height / 3:
        return [band(-bleed, bottom, strength, 0, "")]
    if frame.bottom > height * 2 / 3:
        return [band(top, height + bleed, 0, strength, "")]
    middle = frame.y + frame.h / 2
    return [band(top, middle, 0, strength, "_above"), band(middle, bottom, strength, 0, "_below")]


def _shaded(drawn, name, template, setting):
    """The page with a shade behind its name, no stronger than the words on it need. The small lines that stand on the shade
    as well (the edition, the date) turn white with the name."""
    from apps.magazines.looks import READABLE, WHITE, legible, shade_for

    beneath = _beneath(name.frame_mm, drawn, setting)
    bands = [s.frame_mm for s in _shade(name.id, name.frame_mm, template, setting.bleed_mm, WHITE, 0)]
    lines = [e for e in drawn if e.type == "text" and e.id != name.id
             and any(intersect(e.frame_mm, b) and b.y <= e.frame_mm.y and e.frame_mm.bottom <= b.bottom for b in bands)]
    places = [(name.frame_mm, beneath)]
    places += [(box, seen) for box in map(_name_box, lines) if (seen := _beneath(box, drawn, setting))]
    for strength in SHADES:
        shade = _shade(name.id, name.frame_mm, template, setting.bleed_mm, shade_for(beneath), strength)
        if all(legible(WHITE, _veiled(seen, box, shade)) >= READABLE for box, seen in places):
            break
    white = {name.id, *(e.id for e in lines)}
    first = next(i for i, e in enumerate(drawn) if e.id in white)
    drawn = [e.model_copy(update={"color": WHITE}) if e.id in white else e for e in drawn]
    for band in shade:
        band.overlaps = [e.id for e in drawn if e.id in white]
    return drawn[:first] + shade + drawn[first:]


def _leaning(drawn, template):
    """The words on the foot of a polaroid lean with it."""
    cards = {e.id: e for e in drawn if e.type == "image" and e.polaroid}
    on = {e.id: cards[e.on_polaroid] for e in template.elements if e.type == "text" and e.on_polaroid in cards}
    middle = lambda f: {"x": f.x + f.w / 2, "y": f.y + f.h / 2}
    return [e.model_copy(update={"lean": Lean(degrees=on[e.id].tilt, **middle(on[e.id].frame_mm))}) if e.id in on else e for e in drawn]


def _following(drawn, ids, setting):
    """The title and standfirst over a photograph in one colour, their own when it reads on it, else white or ink, whichever
    reads better on the worse of their places; where that is not enough the letters get a soft shadow."""
    from apps.magazines.looks import INK, READABLE, WHITE, legible

    seen = {}
    for e in drawn:
        if e.id in ids and (beneath := _beneath(e.frame_mm, drawn, setting)):
            seen[e.id] = [beneath] if isinstance(beneath[0], (int, float)) else beneath
    if not seen:
        return drawn
    own = next(e.color for e in drawn if e.id in seen)
    worst = lambda colour: min(legible(colour, patches) for patches in seen.values())
    colour = own if worst(own) >= READABLE else max((WHITE, INK), key=worst)
    done = []
    for e in drawn:
        if e.id in seen:
            shadow, strength = _shadow_for(colour, seen[e.id], e.frame_mm)
            e = e.model_copy(update={"color": colour, **({"shadow": shadow, "shadow_strength": strength} if strength else {})})
        done.append(e)
    return done


CHOSEN = {"accent": None, "light": "#FFFFFF", "dark": "#12212B"}     # None: the look's own colour
SHADOWS = [n / 100 for n in range(20, 96, 5)]  # strengths of the shadow round letters that nothing else makes readable
NAME_SHADOW = 0.5                                 # by themselves, a name needing a stronger shadow than this takes another colour


def _coloured(drawn, template, setting, accent):
    """The words of a cover that stand on its photograph, in colours that read there.
    By themselves: each column keeps the design where it reads; else it takes one colour, ink or white, whichever reads best
    over all its words, and its titles (designed in the cover's colour) keep that colour where it reads. Chosen by the owner: every word in that colour, the
    cover's own colour being the cover as designed; the scrims turn light under ink and dark under white.
    Whatever the colours, where they do not read the letters get a soft shadow of light or dark, never a box."""
    from apps.magazines.looks import INK, READABLE, WHITE, legible

    designed = {e.id: e for e in template.elements}
    chosen = setting.colours in CHOSEN
    name = lambda e: getattr(e, "slot", "") == "masthead"
    words = [e for e in drawn if e.type in ("text", "rule") and (chosen or not name(e))]   # by themselves, the name chose its colour
    is_title = lambda e: (getattr(designed.get(e.id), "color", "") or "").lower() in (accent.lower(), "accent")
    width = template.trim_mm.width
    colours = {}
    if chosen and CHOSEN[setting.colours]:
        colours = {e.id: CHOSEN[setting.colours] for e in words}
        scrim = "#111111" if CHOSEN[setting.colours] == WHITE else "#FFFFFF"
        drawn = [e.model_copy(update={"color": scrim}) if e.type == "gradient" else e for e in drawn]
    elif chosen:
        colours = {e.id: e.color for e in words}       # as designed
    seen = {}
    for e in words + [e for e in drawn if e.type == "text" and name(e) and e not in words]:
        found = _beneath(_name_box(e) if e.type == "text" else e.frame_mm, drawn, setting)
        if found:
            seen[e.id] = [found] if isinstance(found[0], (int, float)) else found
    if not chosen:
        for left in (True, False):                     # the two columns of the cover, each in one colour
            column = [e for e in words if e.id in seen and (e.frame_mm.x + e.frame_mm.w / 2 < width / 2) == left]
            texts = [e for e in column if e.type == "text"]
            if not texts:
                continue
            others = [e for e in texts if not is_title(e)]
            if all(legible(e.color, seen[e.id]) >= READABLE for e in others):
                plain = None                           # the design reads here: it stays as it is
            else:
                plain = max((INK, WHITE), key=lambda c: min(legible(c, seen[e.id]) for e in texts))
            titles = [e for e in column if is_title(e)]
            title = accent if titles and min(legible(accent, seen[e.id]) for e in titles) >= READABLE else plain
            colours |= {e.id: (title if is_title(e) else plain) or e.color for e in column}
    drawn = [e.model_copy(update={"color": colours[e.id]}) if e.id in colours else e for e in drawn]
    # Where the colours do not read, the letters get a soft shadow of their own, in the shade that sets them off best.
    shadowed = {}
    for e in drawn:
        if e.type != "text" or e.id not in seen:
            continue
        update = {}
        under, strength = _shadow_for(e.color, seen[e.id], _name_box(e))
        if name(e) and not chosen and strength > NAME_SHADOW:      # by themselves: rather another colour than a heavy shadow
            from apps.magazines.looks import readable
            update["color"] = readable(e.color, seen[e.id])
            under, strength = _shadow_for(update["color"], seen[e.id], _name_box(e))
        if strength:
            update |= {"shadow": under, "shadow_strength": strength}
        if update:
            shadowed[e.id] = update
    return [e.model_copy(update=shadowed[e.id]) if e.id in shadowed else e for e in drawn]


ON_ACCESSORY = 0.9    # the glow of the paper round a page number or running head over a large accessory, so it reads on any


def _over_accessories(drawn, paper):
    """A page number or running head standing on a large accessory cut by the page's edge (art set to cover) keeps a soft
    glow of the paper round its letters: it reads on silver, pearls or petals alike."""
    large = [e.frame_mm for e in drawn if e.type == "art" and e.fit == "cover"]
    if not large:
        return drawn
    meets = lambda a, b: a.x < b.right and b.x < a.right and a.y < b.bottom and b.y < a.bottom
    return [e.model_copy(update={"shadow": paper, "shadow_strength": ON_ACCESSORY})
            if e.type == "text" and e.slot in RUNNING and not e.shadow and any(meets(e.frame_mm, f) for f in large) else e for e in drawn]


def _shadow_for(colour, seen, box):
    """(shade, strength) of the weakest shadow round the letters that makes `colour` read on `seen`; strength 0: none needed."""
    from apps.magazines.looks import READABLE, legible

    if legible(colour, seen) >= READABLE:
        return None, 0
    under = max(("#000000", "#FFFFFF"), key=lambda s: legible(colour, [tuple(int(s[i:i + 2], 16) for i in (1, 3, 5))]))
    for strength in SHADOWS:
        glow = DrawnRect(type="rect", id="glow", color=under, opacity=strength, frame_mm=box)     # as it is seen beside the letters
        if legible(colour, _veiled(seen, box, [glow])) >= READABLE:
            break
    return under, strength


def _name_box(name):
    """The part of the name's frame its letters take: a short name leaves room beside it."""
    f = name.frame_mm
    if name.max_lines != 1:
        return f
    wide = min(width_pt(name.text, name.font, name.size_pt, name.tracking, name.even) * 25.4 / 72, f.w)
    x = {"left": f.x, "right": f.right - wide, "center": f.x + (f.w - wide) / 2}[name.align]
    return Frame(x=x, y=f.y, w=wide, h=f.h)


def _barcode_spot(frame, template, drawn, digits, wanted=""):
    """Where the bar code stands on this cover, and whether upright: in a corner (lying, or upright along an edge), beside
    the name or just under it; never in the middle of a side or of the foot. Chosen by the magazine's own number so that covers differ, or the
    place asked for, and always where no text stands. The template's place is the last resort."""
    m, page_w, page_h = template.safe_margin_mm, template.trim_mm.width, template.trim_mm.height
    w, h = frame.w, frame.h
    name = next((d for d in drawn if d.type == "text" and d.slot == "masthead"), None)
    across = lambda x, y: (Frame(x=x, y=y, w=w, h=h), False)
    upright = lambda x, y: (Frame(x=x, y=y, w=h, h=w), True)
    spots = {"corner": across(page_w - m - w, page_h - m - h), "corner_left": across(m, page_h - m - h),
             "edge": upright(page_w - m - h, page_h - m - w), "edge_left": upright(m, page_h - m - w)}
    taken = [d.frame_mm for d in drawn if d.type in ("text", "contents") and d is not name]
    if name:
        box = _name_box(name)       # display type reaches a little past its measured box: keep clear of it
        taken.append(Frame(x=box.x - 3, y=box.y - 3, w=box.w + 6, h=box.h + 10))
        spots |= {"under_name": across(page_w - m - w, name.frame_mm.bottom + 9),
                  "under_name_left": across(m, name.frame_mm.bottom + 9),
                  "beside_name": across(page_w - m - w, box.y + max((box.h - h) / 2, 0)),
                  "beside_name_upright": upright(page_w - m - h, max(box.y - 4, m))}
    free = lambda f: (f.x >= m - 0.01 and f.right <= page_w - m + 0.01 and f.y >= m - 0.01 and f.bottom <= page_h - m + 0.01
                      and not any(min(f.right, t.right) - max(f.x, t.x) > -2 and min(f.bottom, t.bottom) - max(f.y, t.y) > -2
                                  for t in taken))
    order = list(spots.values())
    start = int(digits[-5:-1]) % len(order)
    order = ([spots[wanted]] if wanted in spots else []) + order[start:] + order[:start]
    return next((s for s in order if free(s[0])), (frame, False))


def ean13(title):
    """A bar code of the magazine's own: 977, the prefix of periodicals, nine digits from its title, and the check digit."""
    import hashlib

    digits = "977" + str(int(hashlib.sha256(title.strip().lower().encode()).hexdigest(), 16))[:9]
    check = (10 - sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(digits)) % 10) % 10
    return digits + str(check)


def _under_name(bottom, sink, size):
    """Where the line under the name on the cover begins: `bottom` of the name's box, `sink` how far above it its letters
    stand (mm), `size` of the name (pt)."""
    return bottom - sink + max(sink, mm(EDITION["drop"] * size)) + EDITION["gap_mm"]


def empty_place(e, instance):
    """Where the words of a text without any would stand on this page: beside the piece it follows as that is drawn now,
    and as high as the words would be; its place in the layout where it follows none. For the frame shown in the editor."""
    frame, link = e.frame_mm, e.below or e.above
    beside = next((d for d in instance.elements if link and d.id == link.id), None)
    if beside is None:
        return frame
    spec = get_style(instance.style_id).text_styles[e.style]
    size = (e.size_pt or spec.size_pt)[1]
    if e.above:
        bottom = beside.frame_mm.y - link.gap_mm
        room = max(bottom - frame.y, 1)
    elif instance.kind == "cover" and e.slot in EDITION_SLOTS and getattr(beside, "slot", "") == "masthead":
        top = _under_name(beside.frame_mm.bottom, mm(beside.descent * beside.size_pt), beside.size_pt)
        room = max(frame.bottom - top, 1)
    else:
        top = beside.frame_mm.bottom + link.gap_mm
        room = max(frame.bottom - top, 1)
    height = min(mm(size * (spec.ascent + spec.descent + (e.max_lines - 1) * spec.leading)), room)
    return Frame(x=frame.x, y=bottom - height if e.above else top, w=frame.w, h=height)


def _group(template, rule):
    """The words a rule stands above: the text placed beneath it, and those placed beneath that one, up to the next rule."""
    group, ids = [], {rule}
    over = getattr(next((e for e in template.elements if e.id == rule), None), "above", None)
    if over:                            # a column set from the foot: the text it follows is the one beneath it
        return [e.slot for e in template.texts if e.id == over.id]
    for e in template.elements:
        link = getattr(e, "below", None)
        if e.type == "text" and link and link.id in ids:
            group.append(e.slot)
            ids.add(e.id)
    return group


def inside_photos(pages):
    """`pages`: (first page, Content) of the whole magazine. The main photograph of every page inside, with its page number,
    for the photographs a contents page repeats; not the cover, the contents nor the back."""
    found = []
    for page, content in pages:
        if content.role in ("cover", "letter", "back") or not content.photos:
            continue
        try:
            template = get_template(content.template_id)
        except Exception:
            continue
        width = template.trim_mm.width
        for half in range(template.span):           # every page of a spread by itself, with the photograph mostly on it
            images = [e for e in template.images if e.slot in content.photos and int(e.frame_mm.x + e.frame_mm.w / 2 >= width) == half]
            if images:
                main = max(images, key=lambda e: (e.weight, e.frame_mm.w * e.frame_mm.h))
                shown = content.photos[main.slot]
                found.append((page + half, shown.asset_id, shown.turn, shown.mirror))
    return found


def _second_italic(value, font, tracking):
    """A title on two lines as even as can be, the second in italic: "The little\n<i>things</i>"."""
    words = value.split()
    if len(words) < 2:
        return value
    best = min(range(1, len(words)), key=lambda k: max(width_pt(" ".join(words[:k]), font, 10, tracking),
                                                        width_pt(f"<i>{' '.join(words[k:])}</i>", font, 10, tracking)))
    return f"{' '.join(words[:best])}\n<i>{' '.join(words[best:])}</i>"


NUMBER_MM = 16          # the big page number on a photograph of the contents


def _repeats(template, content, setting):
    """element id -> (page, asset id, turn, mirror) of the photographs repeated on this page: the chapters the page does not number yet
    first, in their order, then the other pages; none that stands on this page already, and none twice."""
    places = [e for e in template.elements if e.type == "repeat"]
    if not places:
        return {}
    numbered = {setting.contents[e.first][1] for e in template.elements
                if e.type == "contents" and e.numbers == "only" and e.first < len(setting.contents)}
    chapters = [row[1] for row in setting.contents]
    here = {p.asset_id for p in content.photos.values()}
    order = sorted(setting.inside, key=lambda row: (0, chapters.index(row[0])) if row[0] in chapters else (1, row[0]))
    picked, seen = [], set()
    for page, asset, *turned in order:
        if page not in numbered and asset not in here and asset not in seen and page not in {p for p, *_ in picked}:
            picked.append((page, asset, *turned))
            seen.add(asset)
    return {e.id: row for e, row in zip(places, picked)}


def _numbered(template, setting):
    """image slot -> (page, asset id, turn, mirror): a photograph of the contents under the big number of a chapter shows that
    chapter's own main photograph, so the number is exactly the page it stands on (the first page of a spread, else the
    second)."""
    found, inside = {}, {}
    for page, asset, *turned in setting.inside:
        inside.setdefault(page, (page, asset, *turned))
    for n in template.elements:
        if n.type != "contents" or n.count != 1 or n.first >= len(setting.contents):
            continue
        page = setting.contents[n.first][1]
        row = inside.get(page) or inside.get(page + 1)
        f = n.frame_mm
        under = [e for e in template.images if min(f.right, e.frame_mm.right) > max(f.x, e.frame_mm.x)
                 and min(f.bottom, e.frame_mm.bottom) > max(f.y, e.frame_mm.y)]
        if row and under:
            found[max(under, key=lambda e: e.frame_mm.w * e.frame_mm.h).slot] = row
    return found


def _anchor(placement, frame, edges, setting, flip, protect=True):
    """Where a photograph is cut for its frame: by its focus point and the parts that are kept."""
    facts = setting.facts.get(placement.asset_id)
    if not facts:
        return Anchor()
    turn, mirror = placement.turn, placement.mirror
    place = bled(frame, edges, setting.bleed_mm, flip)
    keep = tuple((k[0], *turned_box(*k[1:], turn, mirror)) for k in facts.keep) if protect else ()
    x, y = best_anchor(*oriented(facts.width, facts.height, turn), place.w / place.h,
                       turned_point(*facts.focus, turn, mirror), keep, placement.zoom)
    return Anchor(x=min(max(x, 0), 1), y=min(max(y, 0), 1))


def resolve(content: Content, setting: Setting, first_page: int, template=None) -> Instance:
    """`template`: a layout not in the library yet, such as a draft of the layout lab; otherwise content.template_id."""
    template = template or get_template(content.template_id)
    typography = rules.typography(setting.look)
    # a collection on the magazine's rules: its own type and the baseline grid of its running text on its pages inside (the
    # cover and the contents keep their own ways, but a strict collection's contents page is set in its type too)
    grid = bool(typography) and template.kind != "cover" and not any(e.type == "contents" for e in template.elements)
    strict = bool(typography and typography.strict) and template.kind != "cover"
    style = rules.styled(get_style(setting.style_id), setting.look) if grid or strict else get_style(setting.style_id)
    step_pt, area_top = (typography.step_pt, rules.rules().type_area.top_mm) if grid else (None, 0)
    if setting.accent:
        style = style.model_copy(update={"palette": style.palette | {"accent": setting.accent}})
    width = template.canvas_width
    mirrored = template.span == 1 and first_page % 2 == 0
    boxes, drawn, missing, shaded = {}, [], [], None
    gridded_ids = set()             # the running text set on the baseline grid
    names = {}                      # the name on the cover -> its size, pt
    sinks = {}                      # text id -> how far its last baseline stands above the bottom of its box, mm

    # the photographs under the big numbers of a contents first, so their captions are those of the photographs shown there,
    # never the words of the photograph each replaced (only the owner's own words for that place stay)
    numbered = _numbered(template, setting)
    if numbered:
        swapped = {slot for slot, (_, asset, *_) in numbered.items() if slot not in content.photos or content.photos[slot].asset_id != asset}
        content = content.model_copy(update={
            "photos": content.photos | {slot: PhotoPlacement(asset_id=asset, turn=turn, mirror=mirror)
                                        for slot, (_, asset, turn, mirror) in numbered.items()},
            "texts": {k: v for k, v in content.texts.items()
                      if not (k.startswith("caption_") and k.removeprefix("caption_") in swapped and k not in content.edited)}})
    texts = {e.slot: clean(text_for(e, content, setting, first_page)).strip() for e in template.texts}
    filled = {slot for slot, value in texts.items() if value} | set(content.photos) | {
        e.id for e in template.elements if e.type == "contents" and setting.contents[e.first:e.first + e.count if e.count else None]}
    cover = content.role == "cover"
    if cover:
        from apps.magazines.placeholder import COVER as COVER_SAMPLE      # the room of a line that was never there
    # On a cover the places are the design: a removed line keeps its room, and a rule goes with the group beneath it
    leads = _leads(template, texts)
    unruled = {r.id for r in template.elements if r.type == "rule" and cover and not any(texts.get(t) for t in _group(template, r.id))}
    repeats = _repeats(template, content, setting)

    for e in template.elements:
        if e.shown_with and e.shown_with not in filled:
            continue
        frame = e.frame_mm
        flip = e.outer and mirrored
        if flip:
            frame = Frame(x=width - frame.right, y=frame.y, w=frame.w, h=frame.h)
        base = {"id": e.id, "overlaps": e.overlaps}

        link = getattr(e, "below", None)
        if link and link.id in boxes:
            # Keep the designed bottom edge and let the top follow the neighbour.
            top, bottom = boxes[link.id].bottom + link.gap_mm, frame.bottom
            if cover and getattr(e, "slot", "") in EDITION_SLOTS and link.id in names:
                # under the name as far as at Wedding, whatever the letters of this collection's name (registry.EDITION)
                top = _under_name(boxes[link.id].bottom, sinks[link.id], names[link.id])
            frame = Frame(x=frame.x, y=top, w=frame.w, h=frame.h if e.type == "rule" else max(bottom - top, 1))
        ends = getattr(e, "ends_with", None)
        if ends and ends in boxes and boxes[ends].h > 1:      # the last line on the baseline of that text's last line
            bottom = boxes[ends].bottom - sinks.get(ends, 0)
            frame = Frame(x=frame.x, y=min(frame.y, bottom - 1), w=frame.w, h=max(bottom - frame.y, 1))
        link = getattr(e, "above", None)
        if link and link.id in boxes:
            bottom = boxes[link.id].y - link.gap_mm
            frame = Frame(x=frame.x, y=bottom - frame.h, w=frame.w, h=frame.h) if e.type == "rule" else \
                Frame(x=frame.x, y=min(frame.y, bottom - 1), w=frame.w, h=max(bottom - frame.y, 1))

        if e.type == "image":
            placement = content.photos.get(e.slot)
            if placement is None and e.optional:
                continue
            crop = (placement and placement.crop) or e.crop_anchor
            turn, mirror = (placement.turn, placement.mirror) if placement else (0, False)
            if crop is None:
                facts = setting.facts.get(placement.asset_id) if placement else None
                crop = Anchor()
                if facts:
                    place = bled(frame, e.bleed_edges, setting.bleed_mm, flip)
                    keep = tuple((k[0], *turned_box(*k[1:], turn, mirror)) for k in facts.keep) if e.crop.protect else ()
                    x, y = best_anchor(*oriented(facts.width, facts.height, turn), place.w / place.h,
                                       turned_point(*facts.focus, turn, mirror), keep, placement.zoom)
                    crop = Anchor(x=min(max(x, 0), 1), y=min(max(y, 0), 1))
            drawn.append(DrawnImage(
                type="image", slot=e.slot, asset_id=placement.asset_id if placement else None, fit=e.fit,
                crop=crop, zoom=placement.zoom if placement else 1, turn=turn, mirror=mirror, polaroid=e.polaroid, tilt=e.tilt,
                frame_mm=bled(frame, e.bleed_edges, setting.bleed_mm, flip), **base))
            continue

        if e.type == "text":
            spec = style.text_styles[e.style]
            if e.font:
                spec = spec.model_copy(update={"font": e.font})
            if e.uppercase is not None:
                spec = spec.model_copy(update={"uppercase": e.uppercase})
            if e.style == "body" and e.id not in leads and not e.font:      # one serif running text a page or spread
                spec = spec.model_copy(update={"font": _plain_face(style)})
            tip_sizes = _tip(e, frame, style)
            if tip_sizes:
                spec = spec.model_copy(update=tip_sizes[1])
            colour, even = style.colour(e.color or spec.color), False
            gridded = grid and e.style == "body"
            if typography and e.slot in RUNNING and setting.masthead:
                # the running head and the folio: in the face of the name on the cover, all the rest the same in every collection
                said = rules.rules().running
                spec = spec.model_copy(update={"font": setting.masthead["font"], "size_pt": (said.size_pt,) * 2, "leading": said.leading,
                                               "tracking": said.tracking, "uppercase": said.uppercase})
                colour = said.color
            if e.slot == "masthead" and setting.masthead:
                # a look's name on the cover is always spaced by eye (optical.py): a rule for every collection's masthead
                m = setting.masthead
                spec = spec.model_copy(update={k: m[k] for k in ("font", "uppercase", "tracking", "ascent", "descent")})
                colour, even = m.get("color") or colour, True
            value, ghost = texts[e.slot], False
            if not value and cover and (stand := content.placeholder.get(e.slot) or COVER_SAMPLE.get(e.slot)):
                if not e.optional and e.slot not in content.edited:
                    missing.append(e.slot)
                value, ghost = clean(stand).strip(), True       # measured as if it were there, and not drawn
            if not value:
                if not e.optional and e.slot not in content.edited:     # removing a text is the user's right
                    missing.append(e.slot)
                # Absent text takes no room, so whatever follows closes up.
                boxes[e.id] = Frame(x=frame.x, y=max(frame.bottom if e.valign == "bottom" else frame.y, -50),
                                    w=frame.w, h=0.001)
                previous = e.below or e.above
                if previous and previous.id in boxes:
                    boxes[e.id] = boxes[previous.id]
                continue
            if e.second_italic and "\n" not in value and "<" not in value:
                value = _second_italic(value, spec.font, spec.tracking)
            sample = _sample(e.slot, value, content)
            if spec.uppercase:
                value = value.upper()
            align = e.align or spec.align
            if flip:
                align = {"left": "right", "right": "left"}.get(align, align)
            sizes = tip_sizes[0] if tip_sizes else e.size_pt or rules.named_size(e, setting.look) or spec.size_pt
            if strict and rules.role_of(e) == "caption":        # those the registry puts on a photograph too
                sizes = typography.caption.size_pt or spec.size_pt
                spec = spec.model_copy(update={"font": typography.caption.font or spec.font})
            if typography and spec.uppercase and rules.role_of(e) == "title_serif":
                spec = spec.model_copy(update={"leading": _opened(value, spec.leading)})
            # Display type sits tight to its cap height, unless a capital carries an accent.
            ascent = 0.95 if _accented(value) else spec.ascent
            descent, valign = spec.descent, e.valign
            if e.lines_up == "top":         # in line with the photograph beside or above it: the tops of the capitals
                ascent = cap_height(spec.font)
            elif e.lines_up == "bottom":    # the last line on the edge, in line with the photograph's
                descent, valign = 0, "bottom"
            elif ascent > spec.ascent and e.slot != "masthead" and not (e.below or e.above):
                # the accents rise above the capitals: the place grows upwards by as much, so the capitals stand where
                # the example has them and the words beneath keep their place ("ÎN ȘI CÂND" fits as "IN SI CAND" does)
                lift = min(mm((ascent - spec.ascent) * max(sizes)), max(frame.y - template.safe_margin_mm, 0))   # never into the margin
                frame = Frame(x=frame.x, y=frame.y - lift, w=frame.w, h=frame.h + lift)
            options = dict(ascent=ascent, descent=descent, columns=e.columns, gap_mm=e.column_gap_mm, max_lines=e.max_lines, even=even,
                           leading_pt=step_pt if gridded else None)
            head = _subhead(e, value, style)
            if head and grid:               # the collection's crosshead
                head = head.model_copy(update={"font": typography.crosshead.font, "scale": typography.crosshead.scale,
                                               "uppercase": head.uppercase or typography.crosshead.uppercase,
                                               **({"color": colour if _light(colour) else style.colour(c)} if (c := typography.crosshead.color) else {})})      # on a dark page, as its words
            if head:
                options["head"] = Head(head.font, head.scale, head.uppercase, head.color)
            drop = _drop_cap(e, value, align, style, leads)
            if drop and _light(colour) and not _light(drop.color):
                drop = drop.model_copy(update={"color": colour})    # light words on a dark page: a dark letter would not show
            if drop and not main_text(e):   # not where it would stand taller than the text beside it, nor at the cost of words
                with_cap = fit(value, spec.font, sizes, spec.leading, spec.tracking, frame.w, _room(e, frame, template, mirrored, texts, content).h, drop=drop, **options)[1]
                if with_cap.line_count < (drop.lines + 2) * e.columns or not with_cap.fits:
                    drop = None
            options["drop"] = drop
            size, layout = fit(value, spec.font, sizes, spec.leading, spec.tracking, frame.w, frame.h, **options)
            room = frame.h
            if e.max_lines > 1:
                # Free room on the page: the frame grows as far as the text needs, at the smallest permitted size.
                grown = _room(e, frame, template, mirrored, texts, content)
                room = grown.h
                if not layout.fits and grown.h > frame.h + 0.5:
                    more = fit(value, spec.font, (sizes[0], sizes[0]), spec.leading, spec.tracking, grown.w, grown.h, **options)
                    if more[1].fits:
                        (size, layout), frame = more, grown
            reach = max(frame.bottom, frame.y + room)
            if not layout.fits and _proposed(e.slot, content, setting) and not ghost:
                boxes[e.id] = Frame(x=frame.x, y=frame.y, w=frame.w, h=0.001)
                continue
            if layout.fits:  # shrink to the real text, so checks and neighbours see true geometry
                height = min(layout.height_mm + 0.02, frame.h)
                y = frame.bottom - height if valign == "bottom" else frame.y + (frame.h - height) / 2 if valign == "center" else frame.y
                frame = Frame(x=frame.x, y=y, w=frame.w, h=height)
                if gridded:     # its first baseline on the grid, and every line after it (the leading is the step)
                    frame = _snapped(frame, size, ascent, mm(step_pt), area_top, valign, reach)
                    gridded_ids.add(e.id)
            if ghost:
                boxes[e.id] = frame
                continue
            if e.slot == "masthead" and template.colours:
                # the name keeps its colour (or the one the owner chose); where it does not read its letters get a shadow,
                # or, by themselves, another colour when a light shadow would not do (decided with the other words)
                colour = CHOSEN.get(setting.colours) or colour
            elif e.slot in RUNNING:
                # the title of the magazine and the page numbers keep their colour, and are white over a dark photograph
                from apps.magazines.looks import READABLE, WHITE, legible
                beneath = _beneath(frame, drawn, setting)
                if beneath:
                    seen = [beneath] if isinstance(beneath[0], (int, float)) else beneath
                    if legible(colour, seen) < READABLE and legible(WHITE, seen) > legible(colour, seen):
                        colour = WHITE
                elif not _light(style.colour(template.background)) and not _light(colour):
                    colour = WHITE          # on a dark page, with no photograph beneath
            elif e.slot == "masthead":
                from apps.magazines.looks import READABLE, legible, readable
                beneath = _beneath(frame, drawn, setting)     # the name is read first: it has to stand out where it stands
                colour = readable(colour, beneath)
                if beneath and legible(colour, [beneath] if isinstance(beneath[0], (int, float)) else beneath) < READABLE \
                        and not template.colours:      # there the letters get a shadow of their own
                    shaded = e.id           # too busy for any colour: it gets a soft shade once all words are in place
            drawn.append(DrawnText(
                type="text", slot=e.slot, text=value, font=spec.font, size_pt=size, leading_pt=step_pt if gridded else size * spec.leading,
                tracking=spec.tracking, color=colour, align=align, valign="top" if valign == "center" else valign,
                overflow=not layout.fits, sample=sample, drop=drop, frame_mm=frame, room_mm=room,
                columns=e.columns, column_gap_mm=e.column_gap_mm, max_lines=e.max_lines, ascent=ascent,
                descent=descent, even=even, head=head, **base))
            boxes[e.id], sinks[e.id] = frame, descent * size * 25.4 / 72
            if e.slot == "masthead":
                names[e.id] = size
        elif e.type == "contents":
            spec = style.text_styles[e.style]
            chosen = setting.contents[e.first:e.first + e.count if e.count else None]
            rows = [ContentsRow(title=plain(clean(t)).strip(), page=p, sample=p in setting.unwritten) for t, p, *_ in chosen]
            notes = [plain(clean(n[0])).strip() if n else "" for _, _, *n in chosen]
            row = min(e.row_mm, frame.h / max(len(rows), 1))
            size = min(spec.size_pt[1], row * 2.1)
            number = mm(width_pt("000", spec.font, size)) + 6
            if e.numbers == "left":                         # the number large, as tall as the row allows, before the title
                number = mm(width_pt("00", spec.font, e.number_pt or row * 2.2)) + 4
            while size > spec.size_pt[0] and any(
                    mm(width_pt(r.title, spec.font, size)) > frame.w - number for r in rows):
                size -= 0.5
            overflow = any(mm(width_pt(r.title, spec.font, size)) > frame.w - number for r in rows)
            overflow = overflow or block_height(1, size, size) > row + 0.5
            figure = style.colour(e.number_color)
            if e.numbers == "only" and any(d.type == "image" and d.frame_mm.x <= frame.x and d.frame_mm.y <= frame.y and
                                           d.frame_mm.right >= frame.right and d.frame_mm.bottom >= frame.bottom for d in drawn):
                from apps.magazines.looks import readable           # a big number on a photo: white, or ink on a light one
                figure = readable(figure, _beneath(frame, drawn, setting))
            drawn.append(DrawnContents(
                type="contents", rows=rows, font=spec.font, size_pt=size, row_mm=row, color=style.colour(e.color),
                rule_color=style.colour(e.rule_color), numbers=e.numbers, number_color=figure,
                number_pt=e.number_pt or (frame.h / 0.75 * 72 / 25.4 if e.numbers == "only" else 0),
                number_mm=number if e.numbers == "left" else 0, overflow=overflow, frame_mm=frame, **base))
            if rows:                                        # what follows the list stands beneath its rows
                boxes[e.id] = Frame(x=frame.x, y=frame.y, w=frame.w, h=row * len(rows))
            if e.numbers == "only":
                drawn[-1] = drawn[-1].model_copy(update={"overflow": False})
            if e.numbers == "left" and e.title_style:
                drawn[-1] = _noted(drawn[-1], e, style, notes)
        elif e.type == "rect":
            held = template.element(e.holds) if e.holds else None
            if held:                                        # it grows and shrinks with the rows of the list
                rows = len(setting.contents[held.first:held.first + held.count if held.count else None])
                tall = rows * min(held.row_mm, held.frame_mm.h / max(rows, 1))
                frame = Frame(x=frame.x, y=frame.y, w=frame.w, h=tall + 2 * (held.frame_mm.y - frame.y))
            drawn.append(DrawnRect(type="rect", color=style.colour(e.color), opacity=e.opacity, radius_mm=e.radius_mm,
                                   frame_mm=bled(frame, e.bleed_edges, setting.bleed_mm, flip), **base))
        elif e.type == "repeat":
            if e.id not in repeats or frame.h < e.min_h_mm:
                continue
            page, asset, turn, mirror = repeats[e.id]
            placement = PhotoPlacement(asset_id=asset, turn=turn, mirror=mirror)      # turned as on its own page
            drawn.append(DrawnImage(
                type="image", slot=e.id, asset_id=asset, fit="cover", crop=_anchor(placement, frame, [], setting, flip),
                turn=placement.turn, mirror=placement.mirror, frame_mm=frame, **base))
            spec, number = style.text_styles["contents"], Frame(x=frame.x + 4, y=frame.bottom - NUMBER_MM - 4, w=min(30, frame.w - 8), h=NUMBER_MM)      # at its foot, away from the faces
            from apps.magazines.looks import readable
            colour = readable(style.colour(e.number_color), _beneath(number, drawn, setting))   # white, or ink on a light photo
            drawn.append(DrawnContents(
                type="contents", id=f"{e.id}_number", rows=[ContentsRow(title="", page=page)], font=spec.font,
                size_pt=spec.size_pt[0], row_mm=6, color=colour, rule_color=colour,
                numbers="only", number_color=colour, number_pt=number.h / 0.75 * 72 / 25.4,
                frame_mm=number, overlaps=[e.id]))
        elif e.type == "art":
            src = content.art.get(e.id) if e.pool else e.src
            if not src:                                         # a place for one of the look's accessories, none given
                continue
            drawn.append(DrawnArt(type="art", src=f"{within(setting.style_id)}/art/{src}", fit=e.fit, anchor=e.anchor, zoom=e.zoom,
                                  mirror=e.fit == "cover" and _mirrored_art(setting.style_id, src, e.bleed_edges, flip),
                                  frame_mm=bled(frame, e.bleed_edges, setting.bleed_mm, flip), **base))
        elif e.type == "circle":
            drawn.append(DrawnCircle(type="circle", color=style.colour(e.color), opacity=e.opacity, frame_mm=frame, **base))
        elif e.type == "gradient":
            drawn.append(DrawnGradient(
                type="gradient", color=style.colour(e.color),
                top_opacity=e.top_opacity, bottom_opacity=e.bottom_opacity,
                frame_mm=bled(frame, e.bleed_edges, setting.bleed_mm), **base))
        elif e.type == "barcode" and not setting.barcode:
            continue
        elif e.type == "barcode":
            digits = ean13(setting.title)
            spot, vertical = _barcode_spot(frame, template, drawn, digits, setting.barcode_at)
            name = next((d for d in drawn if d.type == "text" and d.slot == "masthead"), None)
            if name and intersect(spot, name.frame_mm):
                # Beside a short name: inside its frame, but clear of its letters (the spot chooser kept it so).
                base["overlaps"] = [*base["overlaps"], name.id]
            drawn.append(DrawnBarcode(type="barcode", digits=digits, frame_mm=spot, vertical=vertical, **base))
        elif e.type == "rule":
            boxes[e.id] = frame
            if e.id in unruled:
                continue
            drawn.append(DrawnRule(type="rule", color=style.colour(e.color), frame_mm=frame, **base))

    drawn = _tips_centred(drawn, template)
    drawn = _settled(drawn, template)
    own = {slot for slot, placed in content.photos.items() if placed.crop is not None}     # the owner's crops stay
    drawn = art.clear_fold(drawn, template, setting, own)         # the Art Director: no face in the fold,
    ours = {e.slot for e in template.texts if e.slot.startswith("caption_") and e.slot not in content.texts and e.slot not in content.edited
            and (p := content.photos.get(e.slot.removeprefix("caption_"))) and p.asset_id not in setting.captions}
    drawn, over_face = art.clear_faces(drawn, setting, RUNNING, template.kind == "cover",     # no words over a face,
                                       (template.trim_mm.height, template.safe_margin_mm), ours)
    drawn = art.baselines(drawn, (template.trim_mm.height, template.safe_margin_mm))     # captions side by side on one line,
    drawn = art.toned_titles(drawn, setting)                      # the title in the photograph's accent,
    drawn = art.horizons(drawn, template, setting, own)           # facing horizons at one height,
    drawn = art.varied(drawn, content.variation, setting.accent or style.colour("accent"), style.colour("ink"))     # a repeat, otherwise
    drawn, crowded = spacing.space(drawn, template, RUNNING)      # and no two texts run into each other
    if grid:
        a = rules.rules()
        drawn = _on_grid(drawn, gridded_ids, mm(step_pt), area_top, a.trim_mm.height - a.type_area.bottom_mm)
    if template.colours:
        accent = (setting.masthead or {}).get("color") or style.colour("accent")
        drawn = _coloured(drawn, template, setting, accent)
    drawn = _leaning(drawn, template)
    following = {e.id for e in template.elements if e.type == "text" and e.follows_photo}
    if following:
        drawn = _following(drawn, following, setting)
    if shaded:
        drawn = _shaded(drawn, next(e for e in drawn if e.id == shaded), template, setting)
    drawn = _over_accessories(drawn, style.colour(template.background))
    return Instance(
        template_id=template.id, template_version=template.version, style_id=style.id, kind=template.kind,
        trim_mm=template.trim_mm, bleed_mm=setting.bleed_mm, safe_margin_mm=template.safe_margin_mm,
        gutter_mm=template.gutter_mm, background=style.colour(template.background),
        missing_text=missing, crowded=crowded, over_face=over_face, elements=drawn)
