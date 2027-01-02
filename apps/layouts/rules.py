"""The magazine's typographic rules: those every collection keeps (editorial_templates/rules.json) and those a collection
chooses for itself (editorial_templates/looks/<look>/typography.json), with the measures that follow from them (the type
area, its columns and the baseline grid) and an audit of a layout against them.

Imposed: the type area, three columns a page with 5 mm between them, the running head and folio, the baseline grid of the
running text, fitting by at most a point smaller with the leading kept, one free line above a crosshead, a drop cap of three
lines, the accent only on titles, crossheads and drop caps. Chosen by the collection: the faces, sizes, tracking and capitals
of its eight roles, its paragraph style and its accent. The cover and the contents page keep their own ways.
"""
import contextvars
import time
from contextlib import contextmanager
from typing import Annotated, Literal

from django.conf import settings
from pydantic import Field, model_validator

from .schema import Colour, Hex, Strict

PT = 25.4 / 72      # mm in a point


class Trim(Strict):
    width: float = 210
    height: float = 297


class TypeArea(Strict):
    top_mm: Annotated[float, Field(ge=3, le=40)] = 12
    bottom_mm: Annotated[float, Field(ge=3, le=40)] = 12
    outer_mm: Annotated[float, Field(ge=3, le=40)] = 12
    inner_mm: Annotated[float, Field(ge=3, le=40)] = 12     # from the fold


class Columns(Strict):
    count: Annotated[int, Field(ge=1, le=6)] = 3
    gutter_mm: Annotated[float, Field(ge=2, le=15)] = 5


class Running(Strict):
    head_from_trim_mm: float = 6
    folio_from_trim_mm: float = 6
    size_pt: Annotated[float, Field(ge=5, le=14)] = 8
    leading: Annotated[float, Field(ge=0.8, le=2)] = 1.2
    tracking: Annotated[float, Field(ge=-0.1, le=0.6)] = 0.02
    uppercase: bool = False
    color: Hex = "#12212B"          # white over a dark photograph
    font: Literal["masthead"] = "masthead"          # the one thing each collection has of its own: the face of its logo
    words: Literal["title", "chapter"] = "title"     # the name on the cover, as its logo; or the chapter the page is in


class Baseline(Strict):
    leading: tuple[float, float] = (1.25, 1.4)      # the running text's leading, as a share of its size: the grid's step
    roles: list[str] = ["text_serif", "crosshead"]


class Fitting(Strict):
    shrink_pt: Annotated[float, Field(ge=0, le=3)] = 1
    grow_pt: Annotated[float, Field(ge=0, le=3)] = 0
    leading: Literal["fixed"] = "fixed"
    then: Literal["writer_shortens"] = "writer_shortens"


class Titles(Strict):
    leading: tuple[float, float] = (0.88, 1.15)


class Crosshead(Strict):
    lines_above: Annotated[int, Field(ge=0, le=3)] = 1


class DropCapRule(Strict):
    lines: Annotated[int, Field(ge=2, le=6)] = 3
    role: Literal["text_serif"] = "text_serif"
    per: Literal["page_or_spread"] = "page_or_spread"


class Accent(Strict):
    roles: list[str] = ["title_serif", "crosshead", "drop_cap"]


class Justify(Strict):
    min_columns: Annotated[int, Field(ge=1, le=3)] = 2


class Photos(Strict):
    columns: bool = True
    top_to_type_area_within_mm: Annotated[float, Field(ge=0, le=40)] = 10
    tolerance_mm: Annotated[float, Field(ge=0, le=3)] = 0.6


class Faces(Strict):
    """The faces every collection reads in: the running text's, with serifs, and the light text's (captions, boxes, tips). A
    collection has another only where its typography.json names one for that role (the owner's, 31 December 2026)."""
    text_serif: Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{1,60}$")] = "SourceSerif4-Regular"
    text_light: Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{1,60}$")] = "SourceSans3-Regular"


class Rules(Strict):
    schema_version: Literal[1]
    about: str = ""
    trim_mm: Trim = Trim()
    type_area: TypeArea = TypeArea()
    columns: Columns = Columns()
    running: Running = Running()
    baseline: Baseline = Baseline()
    fitting: Fitting = Fitting()
    titles: Titles = Titles()
    crosshead: Crosshead = Crosshead()
    drop_cap: DropCapRule = DropCapRule()
    accent: Accent = Accent()
    justify: Justify = Justify()
    photos: Photos = Photos()
    faces: Faces = Faces()
    independent: list[Literal["cover", "contents"]] = ["cover", "contents"]

    @model_validator(mode="after")
    def check(self):
        if self.column_width < 30:
            raise ValueError("the columns are too narrow to read")
        if set(self.accent.roles) - set(ROLES) or set(self.baseline.roles) - set(ROLES):
            raise ValueError("unknown role")
        return self

    @property
    def area_width(self):
        return self.trim_mm.width - self.type_area.outer_mm - self.type_area.inner_mm

    @property
    def area_height(self):
        return self.trim_mm.height - self.type_area.top_mm - self.type_area.bottom_mm

    @property
    def column_width(self):
        c = self.columns
        return (self.area_width - c.gutter_mm * (c.count - 1)) / c.count

    def pages(self, span):
        """(left, right) of the type area of each page across the canvas: a single page is drawn as a right-hand page (the
        fold on its left), a spread's left page has the fold on its right."""
        W, a = self.trim_mm.width, self.type_area
        if span == 1:
            return [(a.inner_mm, W - a.outer_mm)]
        return [(a.outer_mm, W - a.inner_mm), (W + a.inner_mm, 2 * W - a.outer_mm)]

    def column_edges(self, span):
        """[(left, right)] of every column across the canvas, numbered from 1 on the left."""
        out, w, g = [], self.column_width, self.columns.gutter_mm
        for left, _ in self.pages(span):
            out += [(left + k * (w + g), left + k * (w + g) + w) for k in range(self.columns.count)]
        return out


# --- the eight roles ------------------------------------------------------------

ROLES = ("text_serif", "text_light", "title_serif", "title_light", "subtitle", "crosshead", "drop_cap", "caption")
Font = Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{1,60}$")]


class RoleStyle(Strict):
    """How one role is set in a collection. `styles`: the style pack's text styles it covers; the rest overrides them."""
    styles: list[str] = []
    font: Font | None = None
    faces: list[Font] = []          # other faces of the family a layout may choose for this role (its italic)
    size_pt: tuple[float, float] | None = None
    sizes: dict[str, tuple[float, float]] = {}      # the sizes a layout may ask for by name; size_pt is the one without a name
    leading: Annotated[float, Field(ge=0.8, le=2)] | None = None
    tracking: Annotated[float, Field(ge=-0.1, le=0.6)] | None = None
    uppercase: bool | None = None
    color: Colour | None = None
    note: str = ""


class CrossheadStyle(Strict):
    font: Font
    scale: Annotated[float, Field(ge=0.8, le=2)] = 1.15
    uppercase: bool = False
    color: Colour | None = None     # None: the accent
    note: str = ""


class DropCapStyle(Strict):
    font: Font
    note: str = ""


class Typography(Strict):
    """A collection's own type: the faces, sizes and capitals of its eight roles, its paragraphs and its accent."""
    schema_version: Literal[1]
    look: str
    about: str = ""
    accent: Hex
    paragraph: Literal["indent", "space"] = "indent"
    strict: bool = False            # its layouts set no face, size or capitals of their own: all of them are said here
    text_serif: RoleStyle
    text_light: RoleStyle
    title_serif: RoleStyle
    title_light: RoleStyle
    subtitle: RoleStyle
    crosshead: CrossheadStyle
    drop_cap: DropCapStyle
    caption: RoleStyle
    free: list[str] = []            # its own extras, set as each layout says: the quote, the badge

    @model_validator(mode="after")
    def check(self):
        seen = {}
        for role in ("text_serif", "text_light", "title_serif", "title_light", "subtitle", "caption"):
            spec = getattr(self, role)
            for name in spec.styles:
                values = spec.model_dump(exclude={"styles", "faces", "sizes", "note"})
                if name in seen and seen[name] != values:
                    raise ValueError(f"{role}: style {name} is set otherwise by another role")
                seen[name] = values
            if any(not 4 <= low <= high <= 200 for low, high in spec.sizes.values()):
                raise ValueError(f"{role}: a named size is an ascending range between 4 and 200")
        s = self.text_serif.size_pt
        if s and s[0] != s[1]:
            raise ValueError("text_serif has one size: the grid follows it (fitting may take it a point smaller)")
        return self

    def role_styles(self):
        """{style name: RoleStyle}."""
        return {name: getattr(self, role) for role in ("text_serif", "text_light", "title_serif", "title_light", "subtitle", "caption")
                for name in getattr(self, role).styles}

    @property
    def body_pt(self):
        return (self.text_serif.size_pt or (9, 9))[1]

    @property
    def step_pt(self):
        """The baseline grid's step: the running text's leading."""
        return self.body_pt * (self.text_serif.leading or 1.3)


def role_of(element):
    """Which of the eight roles a text of a layout plays, or None (the running head, the folio, a cover's words, a quote)."""
    if element.type != "text":
        return None
    slot, style = element.slot, element.style
    if slot.startswith("caption_"):
        return "caption"
    return {"body": "text_serif", "caption": "text_light", "label": "title_light", "feature_headline": "title_serif",
            "chapter_title": "title_serif", "standfirst": "subtitle"}.get(style)


# --- loading --------------------------------------------------------------------

_cache = {}


def _read(path, model):
    """The file parsed, read again when it changes (looked at once a second at most); None when there is none."""
    now = time.monotonic()
    hit = _cache.get(path)
    if hit and now - hit[2] < 1:
        return hit[1]
    stamp = path.stat().st_mtime_ns if path.exists() else None
    if hit and hit[0] == stamp:
        _cache[path] = (stamp, hit[1], now)
        return hit[1]
    value = model.model_validate_json(path.read_text(encoding="utf-8")) if stamp else None
    _cache[path] = (stamp, value, now)
    return value


def rules() -> Rules:
    return _read(settings.TEMPLATE_LIBRARY / "rules.json", Rules) or Rules(schema_version=1)


_trying = contextvars.ContextVar("typography_trying", default=None)


@contextmanager
def trying(look, typography_):
    """Within it, `typography(look)` is this one, not the saved file's: the lab's preview of settings not saved yet."""
    token = _trying.set((look, typography_))
    try:
        yield
    finally:
        _trying.reset(token)


def typography(look) -> Typography | None:
    tried = _trying.get()
    if tried and tried[0] == look:
        return tried[1]
    if not look or not look.replace("-", "").isalnum():
        return None
    return _read(settings.TEMPLATE_LIBRARY / "looks" / look / "typography.json", Typography)


def named_size(element, look):
    """The range of the size this text asks for by name in the collection's typography, or None."""
    role, t = role_of(element), typography(look)
    return getattr(t, role).sizes.get(element.size) if t and role and element.size else None


def styled(style, look):
    """The style pack with the collection's typography in it: each role's face, sizes, leading, tracking and capitals in
    the text styles it covers, the drop cap's face and its three lines. Unchanged without a typography."""
    t = typography(look)
    if not t:
        return style
    text_styles = dict(style.text_styles)
    for name, spec in t.role_styles().items():
        if name not in text_styles:
            continue
        update = {k: v for k, v in {"font": spec.font, "size_pt": spec.size_pt, "leading": spec.leading, "tracking": spec.tracking,
                                    "uppercase": spec.uppercase, "color": spec.color}.items() if v is not None}
        if name == "body" and spec.size_pt:     # a point smaller at most, the leading kept: the grid's step
            size = spec.size_pt[1]
            update["size_pt"] = (size - rules().fitting.shrink_pt, size)
        text_styles[name] = text_styles[name].model_copy(update=update)
    cap = style.drop_cap
    cap = cap.model_copy(update={"font": t.drop_cap.font, "lines": rules().drop_cap.lines}) if cap else None
    return style.model_copy(update={"text_styles": text_styles, "drop_cap": cap})


# --- columns --------------------------------------------------------------------

def grid_x(rules_, span, cols, edges=()):
    """(x, w) of a place that spans columns cols[0]..cols[1], running out to the page's edge (the trim, or the fold) on the
    sides named in `edges`."""
    found = rules_.column_edges(span)
    first, last = cols
    if not 1 <= first <= last <= len(found):
        raise ValueError(f"columns {cols} do not exist")
    left, right = found[first - 1][0], found[last - 1][1]
    W = rules_.trim_mm.width
    page_of = lambda x: min(int(x // W), span - 1)
    if "left" in edges:
        left = page_of(left) * W
    if "right" in edges:
        right = (page_of(right) + 1) * W
    return left, right - left


def snap_columns(rules_, span, x, right, text=False):
    """The columns a place from x to right comes nearest to, as (cols, edges, distance): a photograph may run out to the
    trim or the fold, a text may not; neither crosses the fold unless it does already."""
    found, W, best = rules_.column_edges(span), rules_.trim_mm.width, None
    lefts = [(k + 1, e[0], ()) for k, e in enumerate(found)]
    rights = [(k + 1, e[1], ()) for k, e in enumerate(found)]
    if not text:
        lefts += [(k + 1, (min(int(e[0] // W), span - 1)) * W, ("left",)) for k, e in enumerate(found)]
        rights += [(k + 1, (min(int(e[1] // W), span - 1) + 1) * W, ("right",)) for k, e in enumerate(found)]
    for a, l, le in lefts:
        for b, r, re in rights:
            if b < a or (text and (a - 1) // rules_.columns.count != (b - 1) // rules_.columns.count):
                continue
            if le and l != (min(int(found[a - 1][0] // W), span - 1)) * W:
                continue
            d = abs(l - x) + abs(r - right)
            if best is None or d < best[2]:
                best = ((a, b), le + re, d)
    return best


# --- the audit --------------------------------------------------------------------

def _exceptions(template, typography_):
    """What the layout says of a text's type by itself, where the collection says all of it (`strict`)."""
    from .registry import custom_styles
    pieces = custom_styles(typography_.look)
    for e in template.elements:
        role = role_of(e)
        if role in (None, "caption") or e.slot.startswith(("running_head", "folio")):      # a caption always has the collection's size
            continue
        piece = pieces.get(e.custom, {})        # what a special piece of the collection sets is the collection's, not the page's
        own = [name for name, key in (("face", "font"), ("size", "size_pt"), ("capitals", "uppercase"))
               if (value := getattr(e, key)) is not None and (list(value) if isinstance(value, tuple) else value) != piece.get(key)]
        if own:
            yield e.id, "exception", f"{role} with its own {', '.join(own)}: these are set in the collection's typography"
        if e.size and e.size not in getattr(typography_, role).sizes:
            yield e.id, "exception", f"{role} asks for a size the collection does not have: {e.size}"


def _at_foot(f, template):
    """Whether this place is wholly on a photograph, in the lowest third of it."""
    return any(p.x <= f.x and f.right <= p.right and f.bottom <= p.bottom and f.y >= p.y + p.h * 2 / 3 - 0.01
               for p in (e.frame_mm for e in template.elements if e.type == "image"))


def _centred_on_card(e, template, width):
    """Whether these words stand centred on the page, on a solid panel centred there too (Birthday's back cover): three
    columns have no middle of two, so what is centred so is on the page's axis instead."""
    middle = lambda f: abs((f.x + f.right) / 2 % width - width / 2) <= 0.1
    f = e.frame_mm
    return e.align == "center" and middle(f) and any(
        p.type == "rect" and p.opacity >= 0.9 and middle(p.frame_mm) and p.frame_mm.x <= f.x and p.frame_mm.right >= f.right
        and p.frame_mm.y <= f.y and p.frame_mm.bottom >= f.bottom for p in template.elements)


FRAMED_MM = 20       # the least white all round a photograph that stands framed on its page


def _framed(e, template):
    """Whether this photograph stands alone in the middle of its page with the same generous white on its four sides
    (Birthday's back cover): the white is its frame, and the columns are not asked for."""
    f, trim = e.frame_mm, template.trim_mm
    sides = (f.x, trim.width - f.right, f.y, trim.height - f.bottom)
    return (template.kind == "single_page" and sum(o.type == "image" for o in template.elements) == 1
            and min(sides) >= FRAMED_MM and max(sides) - min(sides) <= 0.1)


def audit(template, look=""):
    """[(element id, rule, what is wrong)] of a layout against the rules. A cover or a contents page keeps its own ways."""
    r, t = rules(), typography(look)
    found = []
    if template.kind != "cover":
        found += [(e.id, "number", "a big page number stands at the foot of a photograph, whole on it: faces are higher up")
                  for e in template.elements if e.type == "contents" and e.numbers == "only" and not _at_foot(e.frame_mm, template)]
        if t and t.strict:
            found += _exceptions(template, t)
    if template.kind == "cover" or any(e.type == "contents" for e in template.elements):
        return found
    tol, span = r.photos.tolerance_mm, template.span
    W = r.trim_mm.width
    edges = r.column_edges(span)
    lefts, rights = {round(e[0], 2) for e in edges}, {round(e[1], 2) for e in edges}
    pages = r.pages(span)
    top, bottom = r.type_area.top_mm, r.trim_mm.height - r.type_area.bottom_mm
    on = lambda value, marks: any(abs(value - m) <= tol for m in marks)
    for e in template.elements:
        f = e.frame_mm
        if e.type == "text":
            role = role_of(e)
            if role is None or e.slot.startswith(("running_head", "folio")):
                continue
            inside = any(left - tol <= f.x and f.right <= right + tol for left, right in pages)
            if f.y < top - tol or f.bottom > bottom + tol or not inside:
                found.append((e.id, "type_area", f"{role} leaves the type area"))
            if role in ("text_light", "title_light", "caption"):       # free: in a box, a circle, on its photograph
                continue
            ragged = role == "subtitle" and getattr(e, "align", None) in (None, "left") and on(f.x, lefts)     # begins on a column, its lines may end sooner
            if not (on(f.x, lefts) and on(f.right, rights)) and not ragged and not _centred_on_card(e, template, W):
                snapped = snap_columns(r, span, f.x, f.right, text=True)
                cols = f"columns {snapped[0][0]}-{snapped[0][1]}" if snapped else "no columns"
                found.append((e.id, "columns", f"{role} {f.x:.1f}-{f.right:.1f} mm is not on the columns (nearest: {cols}, {snapped[2]:.1f} mm off)"))
            if role == "text_serif" and getattr(e, "align", None) == "center":
                found.append((e.id, "align", "running text centred"))
            colour = (getattr(e, "color", None) or "")
            if colour == "accent" and role not in r.accent.roles:
                found.append((e.id, "accent", f"{role} in the accent colour (only {', '.join(r.accent.roles)})"))
            if t and role in ("title_serif", "title_light", "subtitle", "text_serif") and e.font:
                spec = getattr(t, role)
                if e.font not in [spec.font, *spec.faces]:
                    found.append((e.id, "face", f"{role} in {e.font}, not the collection's {spec.font}"))
        elif e.type in ("image",):
            if not r.photos.columns or e.polaroid or _framed(e, template):        # a polaroid lies free on the page, leaning
                continue
            page_marks_l = [k * W for k in range(span)]
            page_marks_r = [(k + 1) * W for k in range(span)]
            if not (on(f.x, lefts) or on(f.x, page_marks_l)) or not (on(f.right, rights) or on(f.right, page_marks_r)):
                snapped = snap_columns(r, span, f.x, f.right)
                found.append((e.id, "columns", f"photo {f.x:.1f}-{f.right:.1f} mm is not on the columns or the page's edge "
                                               f"(nearest {snapped[0][0]}-{snapped[0][1]} {'/'.join(snapped[1])}, {snapped[2]:.1f} mm off)"))
            near_top = f.y < top + r.photos.top_to_type_area_within_mm
            if near_top and not (abs(f.y - top) <= tol or f.y <= tol):
                found.append((e.id, "top", f"photo top at {f.y:.1f} mm: on the type area's top ({top:g}) or the trim"))
    return found
