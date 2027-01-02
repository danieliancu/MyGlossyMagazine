"""Loads the magazines' designs from JSON. A collection with pages of its own keeps all of it in its own folder,
editorial_templates/looks/<look>/: design.json (the running order), style.json, custom_styles.json (its special pieces) and
layouts/*.json, and shares none of it. The collections still to come begin from a starter, editorial_templates/starters/."""
import json
import pathlib
import time

from django.conf import settings
from pydantic import ValidationError

from apps.rendering.text import font_files

from .schema import RUNNING, RUNNING_EDGE_MM, Design, Frame, GradientElement, StylePack, Template, TextElement

MAX_TEMPLATE_BYTES = 200_000


class TemplateError(ValueError):
    pass


def _signature(patterns):
    patterns = (patterns,) if isinstance(patterns, str) else patterns
    return tuple((str(p), p.stat().st_mtime_ns) for p in sorted(p for pattern in patterns for p in settings.TEMPLATE_LIBRARY.glob(pattern)))


# where a design lives: a collection's own folder, or a starter's
HOMES = ("starters/*", "looks/*")
LAYOUTS = tuple(f"{home}/layouts/*.json" for home in HOMES)
STARTER = "starter_"


def home(design_id):
    """The folder of a design: its layouts, art and examples are in it."""
    name = design_id.removeprefix(STARTER)
    return settings.TEMPLATE_LIBRARY / ("starters" if name != design_id else "looks") / name.replace("_", "-")


def within(design_id):
    """That folder as an address under the library ("looks/wedding")."""
    return home(design_id).relative_to(settings.TEMPLATE_LIBRARY).as_posix()


def look_of(path):
    """The collection whose folder this file of the library is in, or ""."""
    parts = path.relative_to(settings.TEMPLATE_LIBRARY).parts
    return parts[1] if parts[0] == "looks" else ""


def custom_styles(look):
    """{name: what it sets} of a collection's special pieces (a badge, a quotation, a polaroid): its own file, so two
    collections may each have a "badge" and neither knows of the other's."""
    path = settings.TEMPLATE_LIBRARY / "looks" / look / "custom_styles.json"
    if not look or not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))["styles"]


def dressed(raw, look):
    """The layout (as read from its file) with every piece that names a custom style of its collection given what that style
    sets; what the page sets by itself stays."""
    if not any(e.get("custom") for e in raw.get("elements", [])):
        return raw
    styles, elements = custom_styles(look), []
    for e in raw["elements"]:
        if name := e.get("custom"):
            style = styles.get(name)
            if style is None:
                raise TemplateError(f"{e.get('id')}: {look or 'no collection'} has no custom style {name}")
            if style["type"] != e.get("type"):
                raise TemplateError(f"{e.get('id')}: the custom style {name} is for {style['type']}, not {e.get('type')}")
            e = {k: v for k, v in style.items() if k != "about"} | e
        elements.append(e)
    return raw | {"elements": elements}


def undressed(raw, look):
    """The opposite: a piece that names a custom style keeps only what it sets by itself, as in its file."""
    styles = custom_styles(look)
    return raw | {"elements": [{k: v for k, v in e.items() if k == "type" or k not in style or style[k] != v}
                               if (style := styles.get(e.get("custom"))) else e for e in raw["elements"]]}


def file_of(template_id):
    """Where a layout of this name is kept, or would be."""
    design = next((d for d in sorted(designs(), key=len, reverse=True) if template_id.startswith(d + "_")), "")
    return home(design or template_id) / "layouts" / f"{template_id}.json"


_cache = {}


def _load(kind, pattern, parse):
    """Parsed files, read again when one changes. The folder is looked at once a second at most, and never more often than
    ten times as long as looking takes: on a slow disk (a Docker folder shared from Windows, a millisecond a file) looking
    took longer than the second, so every layout asked for looked again and the page to make a magazine took minutes."""
    cached = _cache.get(kind)
    if cached and time.monotonic() - cached[2] < cached[3]:
        return cached[1]
    started = time.monotonic()
    signature = _signature(pattern)
    pause = max(1, 10 * (time.monotonic() - started))
    if cached and cached[0] == signature:
        _cache[kind] = (*cached[:2], time.monotonic(), pause)
        return cached[1]
    found = {}
    for path, _ in signature:
        with open(path, encoding="utf-8") as handle:
            item = parse(handle.read(), pathlib.Path(path))
        if item.id in found:
            raise TemplateError(f"Duplicate id {item.id} in {path}")
        found[item.id] = item
    _cache[kind] = (signature, found, time.monotonic(), pause)
    return found


def readable(error: ValidationError):
    return "; ".join(f"{'.'.join(map(str, e['loc'])) or 'template'}: {e['msg']}" for e in error.errors()[:8])


CORNER_MM, CAPTION_MM, LINES = 6, 17, 4
CAPTIONED_MM = 50       # a photograph lower or narrower than this gets no caption of ours: it would cover most of it


def _meet(a, b):
    return a.x < b.right and b.x < a.right and a.y < b.bottom and b.y < a.bottom


TITLE_STYLES, UNDER_STYLES = ("feature_headline", "chapter_title"), ("standfirst",)


def blocked(template):
    """A title with its standfirst right beneath it are one block, whatever the number of lines either takes: the title is
    set from the bottom of its place, so a shorter one comes down onto the standfirst, and the standfirst from the top of
    its own (even one lined up with the foot of a photograph), so a shorter one stays up against the title. Found by where they stand (the standfirst below the title, in
    the same column); a standfirst linked below its title already follows the title's last line and is left as it is; a title set on purpose otherwise (from the bottom already, above something, or lined
    up with the top of a photograph) keeps its own way."""
    texts = [e for e in template.elements if e.type == "text"]
    under = [e for e in texts if e.style in UNDER_STYLES and not e.above]
    lowered, raised = set(), set()
    for t in texts:
        if t.style not in TITLE_STYLES or t.valign != "top" or t.above or t.below or t.lines_up:
            continue
        f = t.frame_mm
        for s in under:
            g = s.frame_mm
            side = min(f.right, g.right) - max(f.x, g.x)
            if s.below and s.below.id == t.id:
                break                   # linked: it already follows the title's last line, however many lines
            if side >= 0.5 * min(f.w, g.w) and -2 <= g.y - f.bottom <= 10:
                lowered.add(t.id)
                if s.valign == "bottom" or s.lines_up == "bottom":
                    raised.add(s.id)
                break
    if not lowered:
        return template
    change = lambda e: e.model_copy(update={"valign": "bottom"}) if e.id in lowered else \
        e.model_copy(update={"valign": "top", "lines_up": "top" if e.lines_up else None}) if e.id in raised else e
    return template.model_copy(update={"elements": [change(e) for e in template.elements]})


def captioned(template):
    """A photograph without a place for its caption gets one: inside the picture, in a free corner, over a soft shade.
    It shows only what the user writes there, or, in a layout with photo_captions, also our caption for that photo when
    the user wrote none. On the cover the photograph speaks for itself, and on a layout without captions."""
    if template.kind == "cover" or not template.captions:
        return template
    elements, fold = list(template.elements), template.trim_mm.width
    safe, height = template.safe_margin_mm, template.trim_mm.height
    for image in template.images:
        slot = f"caption_{image.slot}"
        if slot in template.text_slots:
            continue
        small = min(image.frame_mm.w, image.frame_mm.h) < CAPTIONED_MM     # the customer's words only: ours would cover it
        texts = [e for e in elements if e.type in ("text", "contents")]
        f, taken = image.frame_mm, [e.frame_mm for e in texts]
        halves = [(safe, template.canvas_width - safe)] if template.span == 1 else [
            (safe, fold - template.gutter_mm), (fold + template.gutter_mm, template.canvas_width - safe)]
        halves = [(max(low, f.x + CORNER_MM), min(high, f.right - CORNER_MM)) for low, high in halves]
        halves = sorted((h for h in halves if h[1] - h[0] > 25), key=lambda h: h[0] - h[1])
        top, bottom = max(safe, f.y + CORNER_MM), min(height - safe, f.bottom - CORNER_MM)
        options = [(low, Frame(x=x, y=y, w=w, h=CAPTION_MM), side)
                   for low, y in ((True, bottom - CAPTION_MM), (False, top)) for width in (110, 58) for left, right in halves
                   for w in [min(width, right - left)] for x, side in ((left, "left"), (right - w, "right"))]
        crossed = lambda o: sum(max(0, min(o[1].right, t.right) - max(o[1].x, t.x)) * max(0, min(o[1].bottom, t.bottom) - max(o[1].y, t.y))
                                for t in taken)
        found, crowded = next((o for o in options if not crossed(o)), None), False
        if not found and options:                   # crowded: its place where it covers least, for the customer's words only
            found, small, crowded = min(options, key=crossed), True, True
        if not found:
            continue
        low, place, side = found
        deep = min(48, f.h * 0.55)
        shade = GradientElement(id=f"shade_{image.slot}", type="gradient", shown_with=slot, overlaps=[image.id], outer=image.outer,
                                frame_mm=Frame(x=f.x, y=f.bottom - deep if low else f.y, w=f.w, h=deep),
                                top_opacity=0 if low else 0.75, bottom_opacity=0.75 if low else 0,
                                bleed_edges=[e for e in image.bleed_edges if e != ("top" if low else "bottom")])
        elements.insert(elements.index(image) + 1, shade)
        elements.append(TextElement(id=slot, type="text", slot=slot, style="caption", frame_mm=place, max_lines=LINES, align=side,
                                    valign="bottom" if low else "top", color="on_dark", size_pt=(7.5, 10), own_only=small or not template.photo_captions,
                                    capacity=120 if place.w >= 58 else int(120 * place.w / 58 * 0.9),     # a narrower place holds less
                                    overlaps=[image.id] + ([e.id for e in texts if _meet(e.frame_mm, f)] if crowded else []),   # what it may touch, there
                                    outer=image.outer))
    return Template.model_validate(template.model_dump() | {"elements": [e.model_dump() for e in elements]})


HEAD_W, FOLIO_W = 80, 20   # the widths of the running head and of the page numbers (their place: rules.json)


def running(template):
    """Every inner page gets the title of the magazine in its top outer corner and its number in the bottom one, the same on
    every page and never from the example a page was drawn from: in the margin, outside the frame of the texts, at its
    edge. In black on every page, white only over a dark photograph (the resolver decides). A layout's own are left out;
    a layout without them (running false, the Wedding Thank you) has none."""
    if template.kind == "cover" or not template.running:
        return template
    from . import rules
    running_rules = rules.rules().running          # their place, the same for every collection (rules.json)
    W, H, safe = template.canvas_width, template.trim_mm.height, template.safe_margin_mm
    elements = [e for e in template.elements if not (e.type == "text" and e.slot in RUNNING)]
    images = [e for e in elements if e.type == "image"]
    head_y = max(running_rules.head_from_trim_mm, RUNNING_EDGE_MM)
    folio_y = H - max(running_rules.folio_from_trim_mm, RUNNING_EDGE_MM) - 5
    if template.span == 2:
        places = [("running_head", "kicker", safe, head_y, HEAD_W, "left", False),
                  ("running_head_right", "kicker", W - safe - HEAD_W, head_y, HEAD_W, "right", False),
                  ("folio_left", "folio", safe, folio_y, FOLIO_W, "left", False),
                  ("folio_right", "folio", W - safe - FOLIO_W, folio_y, FOLIO_W, "right", False)]
    else:                                          # drawn as a right-hand page, mirrored on a left-hand one
        places = [("running_head", "kicker", W - safe - HEAD_W, head_y, HEAD_W, "right", True),
                  ("folio", "folio", W - safe - FOLIO_W, folio_y, FOLIO_W, "right", True)]
    taken = {e.id for e in elements}
    for slot, style, x, y, w, align, outer in places:
        frame = Frame(x=x, y=y, w=w, h=5)
        # where it stands, and on a left-hand page where it is mirrored to (the photographs may stay where they are)
        places_of = [frame] + ([Frame(x=W - frame.right, y=y, w=w, h=5)] if outer else [])
        under = [i.id for i in images if any(i.frame_mm.x < f.right + 3 and f.x - 3 < i.frame_mm.right
                                             and i.frame_mm.y < f.bottom + 3 and f.y - 3 < i.frame_mm.bottom for f in places_of)]
        if slot in taken:
            continue
        elements.append(TextElement(id=slot, type="text", slot=slot, style=style, frame_mm=frame, max_lines=1, align=align, color="ink",
                                    overlaps=under, outer=outer, optional=True))
    return Template.model_validate(template.model_dump() | {"elements": [e.model_dump() for e in elements]})


def on_columns(template):
    """Every place drawn on the columns (grid) gets its x and width from the rules, as they are now."""
    if not any(e.grid for e in template.elements):
        return template
    from . import rules
    r, elements = rules.rules(), []
    for e in template.elements:
        if e.grid:
            try:
                x, w = rules.grid_x(r, template.span, e.grid.cols, e.grid.edges)
            except ValueError as exc:
                raise TemplateError(f"{e.id}: {exc}") from None
            f = e.frame_mm
            e = e.model_copy(update={"frame_mm": Frame(x=round(x, 3), y=f.y, w=round(w, 3), h=f.h)})
        elements.append(e.model_dump())
    return Template.model_validate(template.model_dump() | {"elements": elements})


# The line under the name on the cover (the edition and its date), the same in every collection, as Wedding has it: its
# letters, its size and how far under the name it stands. Set here only; what a layout's file says of these is not read.
# `drop` is the room under the line the name stands on, in em of the name: what Wedding's name keeps for its g and y.
EDITION = {"font": "Barlow-SemiBold", "size_pt": (9, 12), "gap_mm": 0.8, "drop": 0.252}
EDITION_SLOTS = ("issue_label", "date_label")


def edition(template):
    if template.kind != "cover":
        return template
    set_ = lambda e: e.model_copy(update={"font": EDITION["font"], "size_pt": EDITION["size_pt"]}) if getattr(e, "slot", "") in EDITION_SLOTS else e
    return template.model_copy(update={"elements": [set_(e) for e in template.elements]})


def parse_template(raw, path=None):
    """`path`: its file in the library; a layout of a collection takes its custom styles from there."""
    if len(raw.encode() if isinstance(raw, str) else raw) > MAX_TEMPLATE_BYTES:
        raise TemplateError("The file is too large to be a template.")
    try:
        found = json.loads(raw)
        if path and isinstance(found, dict):
            raw = json.dumps(dressed(found, look_of(path)))
        template = on_columns(Template.model_validate_json(raw))
    except json.JSONDecodeError as exc:
        raise TemplateError(f"template: {exc}") from exc
    except ValidationError as exc:
        raise TemplateError(readable(exc)) from exc
    known = set.intersection(*(set(s.text_styles) for s in styles().values()))
    for element in template.elements:
        style = getattr(element, "style", None)
        if style and style not in known:
            raise TemplateError(f"{element.id}: unknown text style {style}")
        font = getattr(element, "font", None)
        if font and font not in font_files():
            raise TemplateError(f"{element.id}: font {font} is not installed")
    return running(captioned(blocked(edition(template))))


def parse_style(raw, path=None):
    from . import rules
    pack = StylePack.model_validate_json(raw)
    faces = rules.rules().faces         # what is read is in the same faces everywhere, whatever the pack's file says
    common = {"body": faces.text_serif, "caption": faces.text_light}
    pack = pack.model_copy(update={"text_styles": {n: t.model_copy(update={"font": common[n]}) if n in common else t for n, t in pack.text_styles.items()}})
    for name, style in pack.text_styles.items():
        if style.font not in font_files():
            raise TemplateError(f"{pack.id}.{name}: font {style.font} is not installed")
    return pack


def parse_design(raw, path=None):
    """In a collection's running order a place that names no layouts takes any of the collection's spreads (look.json)."""
    found, look = json.loads(raw), look_of(path) if path else ""
    if look:
        own = json.loads((path.parent / "look.json").read_text(encoding="utf-8")).get("layouts", [])
        spreads = [i for i in own if get_template(i).span == 2]
        for position in found["front"] + sum(found["modules"], []) + found["back"]:
            position.setdefault("layouts", spreads)
            # how many photographs, the dealing decides (composer.for_look): here only a number one of them holds
            position.setdefault("photos", min(get_template(i).photo_slots for i in position["layouts"]))
    design = Design.model_validate(found)
    if home(design.id) != path.parent if path else False:
        raise TemplateError(f"{design.id}: its folder has another name, {path.parent.name}")
    get_style(design.id)
    for position in design.front + sum(design.modules, []) + design.back:
        counts = [get_template(i).photo_slots for i in position.layouts]
        # a collection's pages are dealt by themselves (composer.for_look), so only a starter needs one without words for each
        if not look and {get_template(i).photo_slots for i in position.layouts if not get_template(i).needs} != set(counts):
            raise TemplateError(f"{design.id}.{position.role}: every number of photographs needs a layout without required text")
        if position.photos not in counts:
            raise TemplateError(f"{design.id}.{position.role}: no layout holds {position.photos} photographs")
        if len({get_template(i).span for i in position.layouts}) > 1:
            raise TemplateError(f"{design.id}.{position.role}: layouts differ in their number of pages")
    for part in [design.front + design.back, *design.modules]:
        if sum(get_template(p.layouts[0]).span for p in part) % 4:
            raise TemplateError(f"{design.id}: pages must come in fours")
    if any(sum(get_template(p.layouts[0]).span for p in module) != 4 for module in design.modules):
        raise TemplateError(f"{design.id}: every module must have exactly four pages")
    return design


def styles():
    return _load("styles", tuple(f"{home}/style.json" for home in HOMES), parse_style)


def templates():
    # the layouts follow the rules and the custom styles: a change of either loads them again, looked at
    # only when the layouts' own folders are (never for every layout asked for: a page asks for thousands)
    cached = _cache.get("templates")
    if not cached or time.monotonic() - cached[2] >= cached[3]:
        from . import rules
        path = settings.TEMPLATE_LIBRARY / "rules.json"
        stamp = (path.stat().st_mtime_ns if path.exists() else None, _signature("looks/*/custom_styles.json"))
        if _cache.get("rules_stamp") != stamp:
            _cache.pop("templates", None)
            rules._cache.pop(path, None)            # the rules themselves may still be the ones read a moment ago
            _cache["rules_stamp"] = stamp
    return _load("templates", LAYOUTS, parse_template)


def designs():
    return _load("designs", tuple(f"{home}/design.json" for home in HOMES), parse_design)


PICTURES_KEPT = 60         # seconds a folder of examples is remembered: every page names dozens of these pictures, and on a disk
_pictures = {}             # shared with Windows each look at a file takes milliseconds


def _pictures_in(folder):
    """{path: when it was drawn, in seconds} of the pictures in a folder of examples, in their order."""
    now, kept = time.monotonic(), _pictures.get(folder)
    if not kept or now - kept[0] >= PICTURES_KEPT:
        kept = _pictures[folder] = (now, {p: p.stat().st_mtime_ns // 10**9 for p in sorted(folder.glob("*.jpg"))})
    return kept[1]


def drawn(picture):
    """When one of the `examples` was drawn, for its address."""
    return _pictures_in(picture.parent)[picture]


def examples(design_id, look=""):
    """Pictures of a finished magazine in this design, cover first: `examples` in its folder, or in its collection's."""
    if design_id not in designs():
        return []
    folder = home(design_id) / "examples"
    own = list(_pictures_in(settings.TEMPLATE_LIBRARY / "looks" / look / "examples")) if look and look.replace("-", "").isalnum() else []
    return own or list(_pictures_in(folder))


def more_examples(look):
    """Pictures of a look's layouts that are not in its example magazine (a second way of a spread), by
    name: looks/<look>/examples/more. Inside the magazine shows them, where config/collections.json names them."""
    return {p.stem: p for p in _pictures_in(settings.TEMPLATE_LIBRARY / "looks" / look / "examples" / "more")} if look and look.replace("-", "").isalnum() else {}


def position_of(design, role):
    """The place in the running order behind a role such as `more3_story`."""
    if role.startswith("more"):
        number, _, role = role.removeprefix("more").partition("_")
        group = design.modules[(int(number) - 1) % len(design.modules)]
    else:
        group = design.front + design.back
    return next((p for p in group if p.role == role), None)


def places():
    """{layout id: the folder of the design it belongs to}"""
    return {json.loads(p.read_text(encoding="utf-8"))["id"]: p.parent.parent for pattern in LAYOUTS for p in settings.TEMPLATE_LIBRARY.glob(pattern)}


def renamed():
    """{a layout's former name: the one that took its place} (renamed.json): magazines made with it are still opened and changed."""
    path = settings.TEMPLATE_LIBRARY / "renamed.json"
    stamp = path.stat().st_mtime_ns if path.is_file() else None
    if _renamed.get("stamp", 0) != (path, stamp):
        _renamed.update(stamp=(path, stamp), names=json.loads(path.read_text(encoding="utf-8")) if stamp else {})
    return _renamed["names"]


_renamed = {}


def get_template(template_id):
    known = templates()
    if template_id not in known:
        template_id = renamed().get(template_id, template_id)
    try:
        return known[template_id]
    except KeyError:
        raise TemplateError(f"Template {template_id} does not exist") from None


def get_style(style_id):
    try:
        return styles()[style_id]
    except KeyError:
        raise TemplateError(f"Style pack {style_id} does not exist") from None


def get_design(design_id):
    try:
        return designs()[design_id]
    except KeyError:
        raise TemplateError(f"Design {design_id} does not exist") from None
