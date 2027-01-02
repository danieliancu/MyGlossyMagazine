"""Every text style of the magazines in one place, to be seen (the admin's Styles page), never changed there: what all
collections share (editorial_templates/rules.json) and what each sets for itself. The values are those the pages are drawn
with, taken from the same code, and each value says the file and the key it comes from."""
import json
import re
from collections import Counter
from functools import lru_cache

from django.conf import settings
from django.templatetags.static import static

from apps.layouts import registry, resolver, rules
from apps.layouts.schema import RUNNING
from apps.rendering.text import font_files

from . import looks

# --- the faces -----------------------------------------------------------------------------------------------------------

KINDS = ("Serif", "Sans", "Script", "Other")
KIND = {"Barlow": "Sans", "BarlowCondensed": "Sans", "Jost": "Sans", "BodoniModa": "Serif", "CormorantGaramond": "Serif", "PlayfairDisplay": "Serif",
        "Spectral": "Serif", "VidaRo": "Serif"}         # those whose name does not say it
NAMES = {"VidaRo": "Vidaro"}


def spaced(name):
    """"DMSerifDisplay" as people write it: "DM Serif Display"."""
    return NAMES.get(name) or re.sub(r"(?<=[a-z])(?=[A-Z0-9])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name)


def family_of(font):
    return font.partition("-")[0]


def weight_of(font):
    return spaced(font.partition("-")[2] or "Regular")


def _kind(family):
    return KIND.get(family) or next((k for k in ("Script", "Sans", "Serif") if k in family), "Other")


@lru_cache(maxsize=1)
def families():
    """[{id, name, kind, print, faces: [{id, weight, url}]}] of every face in static/fonts. One kept only as a web font is on
    the site alone: the printed pages are drawn from the .ttf."""
    url = lambda path: static(path.relative_to(settings.BASE_DIR / "static").as_posix())
    found = {}
    for name, path in font_files().items():
        found.setdefault(family_of(name), {"print": True, "faces": []})["faces"].append({"id": name, "weight": weight_of(name), "url": url(path)})
    for path in sorted(settings.FONT_DIR.glob("*/*.woff2")):
        if family_of(path.stem) not in font_files() and family_of(path.stem) not in found:
            found[family_of(path.stem)] = {"print": False, "faces": [{"id": path.stem, "weight": weight_of(path.stem), "url": url(path)}]}
    rows = [{"id": f, "name": spaced(f), "kind": _kind(f), **row} for f, row in found.items()]
    return sorted(rows, key=lambda r: (KINDS.index(r["kind"]), r["name"]))


# --- the rows ------------------------------------------------------------------------------------------------------------

WORDS = {"large": "Down the aisle to our song", "small": "The morning light came slowly over the roofs", "number": "01"}


# --- where each value is set ---

EVERY, LAYOUT, CODE = "Every magazine", "Layout", "Program"
FIELDS = {"font": "font", "size": "size_pt", "leading": "leading", "tracking": "tracking", "upper": "uppercase"}       # column: its name in the files
UNSET = {"leading": "not set: 1.2", "tracking": "not set: 0", "upper": "not set: no capitals"}         # schema.TextStyle's own


def _at(who, file, key):
    """Where a value stands: whose it is, the file (from editorial_templates/ or, for the program, from the project) and the key in it."""
    return {"who": who, "file": file, "key": key}


def _own(look, file, key):
    return _at(looks.looks()[look]["name"], f"looks/{look}/{file}", key)


def _rule(key):
    return _at(EVERY, "rules.json", key)


def _laid(templates, key=""):
    """Set by these layouts themselves."""
    ids = sorted({t.id for t in templates})
    if not ids:
        return None
    return _at(LAYOUT, f"{ids[0]}.json" + (f" and {len(ids) - 1} more" if len(ids) > 1 else ""), key)


def _raw(look, file):
    return json.loads((settings.TEMPLATE_LIBRARY / "looks" / look / file).read_text("utf-8"))


def _from(look, base, *, cover=False):
    """{column: [where]} of a text style as rules.styled leaves it: the role that covers it, else the two common faces, else
    the style pack. A cover is drawn without the roles."""
    t, raw = rules.typography(look), _raw(look, "style.json")["text_styles"][base]
    role = None if cover else next((name for name, *_ in ROLES if base in getattr(getattr(t, name), "styles", [])), None)
    out = {}
    for column, field in FIELDS.items():
        if role and getattr(getattr(t, role), field) is not None:
            out[column] = [_own(look, "typography.json", f"{role}.{field}")]
        elif column == "font" and base in ("body", "caption"):
            out[column] = [_rule("faces.text_serif" if base == "body" else "faces.text_light")]
        else:
            out[column] = [_own(look, "style.json", f"text_styles.{base}.{field}") if field in raw else _at(CODE, "", UNSET[column])]
    if base == "body" and role:
        out["size"].append(_rule("fitting.shrink_pt"))
    return out


def _colour(look, style, name, literal=None):
    """(hex, where) of a colour: a name of the palette, or one written as it is in `literal`."""
    if name not in style.palette:
        return name, literal
    return style.colour(name), _own(look, "look.json", "accents.0") if name == "accent" and looks.accent(look) else _own(look, "style.json", f"palette.{name}")


def _row(name, where, origin, spec, colours, *, sizes=None, sample="small", unset=None, pages=(), notes=()):
    """`spec`: the TextStyle it is drawn with. `origin`: {column: [where it is set]}. `colours`: [(hex, where)]. `unset`: {column:
    who sets it}, for a value that is not the same everywhere. `pages`: [(layout, what it sets otherwise)]."""
    low, high = sizes or spec.size_pt
    found = {}
    for colour, at in colours:
        found.setdefault(colour.upper(), at)
    return {"name": name, "where": where, "from": origin, "font": spec.font, "family": spaced(family_of(spec.font)), "weight": weight_of(spec.font),
            "low": round(low, 2), "high": round(high, 2), "leading": round(spec.leading, 2), "leading_pt": round(high * spec.leading, 1),
            "tracking": spec.tracking, "upper": spec.uppercase, "colours": [{"hex": c, "at": at} for c, at in found.items()],
            "sample": WORDS.get(sample, sample), "unset": unset or {}, "pages": list(pages), "notes": [n for n in notes if n]}


def collections():
    """The collections with a type of their own, as the site lists them."""
    return [page for page in looks.looks().values() if rules.typography(page["slug"])]


def _templates(design):
    places, folder = registry.places(), registry.home(design)
    return [t for i, t in sorted(registry.templates().items()) if places.get(i) == folder]


def _style(look):
    """The style pack a page of this collection is drawn with, in the collection's own accent; and as its cover has it."""
    pack = registry.get_style(looks.looks()[look]["design"])
    if accent := looks.accent(look):
        pack = pack.model_copy(update={"palette": pack.palette | {"accent": accent}})
    return rules.styled(pack, look), pack


def _says(e, piece=None):
    """What a place of a layout sets by itself, in words."""
    piece = piece or {}
    said = [f"{e.size_pt[0]:g}–{e.size_pt[1]:g} pt"] if e.size_pt and list(e.size_pt) != piece.get("size_pt") else []
    said += [f"{spaced(family_of(e.font))} {weight_of(e.font)}"] if e.font and e.font != piece.get("font") else []
    return ", ".join(said + (["capitals" if e.uppercase else "no capitals"] if e.uppercase is not None and e.uppercase != piece.get("uppercase") else []))


def _drawn(e, style):
    """(TextStyle, sizes) of a place, as resolver.resolve sets it."""
    spec = style.text_styles[e.style]
    spec = spec.model_copy(update={k: v for k, v in (("font", e.font), ("uppercase", e.uppercase)) if v is not None})
    tip = resolver._tip(e, e.frame_mm, style)
    if tip:
        return spec.model_copy(update=tip[1]), tip[0]
    return spec, e.size_pt or spec.size_pt


ROLES = (       # the role in typography.json, its name, where it stands, the text style it is read from, the sample
    ("title_serif", "Title", "The headline of every page", "feature_headline", "large"),
    ("subtitle", "Subtitle", "The lines under a title", "standfirst", "small"),
    ("text_serif", "Text", "The articles", "body", "small"),
    ("crosshead", "Crosshead", "The small titles inside an article", None, "Under the trees"),
    ("caption", "Caption", "On its photograph", "caption", "The walk to the trees, just before noon"),
    ("drop_cap", "Drop cap", "The large letter an article begins with", None, "W"),
    ("text_light", "Light text", "A second, shorter text; the words of a box", "caption", "small"),
    ("title_light", "Box title", "The title of a box", "label", "The little things"),
)
COVER = (
    ("cover_display", "Big title", "The main words of the cover", "The big day"),
    ("cover_number", "Number", "The large number", "01"),
    ("cover_lead_roman", "Lead", "The line under the title", "Every moment,"),
    ("cover_lead", "Lead, italic", "The line after it", "kept for good"),
    ("cover_caps", "Lines in capitals", "What is inside, in short", "The vows"),
    ("cover_italic", "Lines in italic", "The words under them", "The words we said"),
)
INSIDE_STYLES = {"feature_headline", "chapter_title", "standfirst", "body", "caption", "label"}
CONTENTS = (("style", "Contents: numbers", "number"), ("title_style", "Contents: titles", "A house at the edge of the lake"),
            ("note_style", "Contents: words under a title", "An old stone house and a long jetty"))


def _inside(look, style, templates):
    t, r = rules.typography(look), rules.rules()
    texts = [(p, e) for p in templates if p.kind != "cover" for e in p.texts if e.slot not in RUNNING and not e.custom]
    own, out = (lambda key: [_own(look, "typography.json", key)]), []
    for role, name, where, base, sample in ROLES:
        said = getattr(t, role)
        if role == "crosshead":
            body, origin = style.text_styles["body"], _from(look, "body")
            spec = body.model_copy(update={"font": said.font, "uppercase": said.uppercase, "size_pt": tuple(round(s * said.scale, 2) for s in body.size_pt)})
            row = _row(name, where, origin | {"font": own("crosshead.font"), "size": own("crosshead.scale") + origin["size"][:1], "upper": own("crosshead.uppercase")},
                       spec, [_colour(look, style, said.color or "accent", own("crosshead.color")[0])], sample=sample,
                       notes=[f"{said.scale:g} × the text", f"{r.crosshead.lines_above} free line above", "on the text's lines"])
            row["leading_pt"], row["leading"] = round(t.step_pt, 1), round(t.step_pt / spec.size_pt[1], 2)
            out.append(row)
            continue
        if role == "drop_cap":
            body, cap, origin = style.text_styles["body"], style.drop_cap, _from(look, "body")
            spec = body.model_copy(update={"font": cap.font, "uppercase": False, "leading": 1.0})
            high = t.step_pt * cap.lines
            out.append(_row(name, where, origin | {"font": own("drop_cap.font"), "size": [_rule("drop_cap.lines"), *origin["leading"]]}, spec,
                            [_colour(look, style, cap.color)], sizes=(high, high), sample=sample, unset={"leading": "one letter", "tracking": "one letter", "upper": "as the text begins"},
                            notes=[f"{cap.lines} lines of the text", "one a page, or a spread"]))
            continue
        spec, origin, notes = style.text_styles[base], _from(look, base), []
        mine = [(p, e) for p, e in texts if rules.role_of(e) == role]
        if role == "caption":
            sizes = said.size_pt or spec.size_pt
            out.append(_row(name, where, origin | ({"size": own("caption.size_pt")} if said.size_pt else {}) | ({"font": own("caption.font")} if said.font else {}),
                            spec.model_copy(update={"font": said.font}) if said.font else spec,
                            [_colour(look, style, "on_dark"), _colour(look, style, said.color or spec.color)], sizes=sizes, sample=sample, notes=["white over a photograph"]))
            continue
        # a layout may choose which of the collection's colours: the most used first
        seen = lambda of: [_colour(look, style, c, _laid([p for p, e in of if e.color == c], "color")) for c, _ in Counter(e.color or spec.color for _, e in of).most_common()]
        colours = [_colour(look, style, said.color, own(f"{role}.color")[0])] if said.color else seen(mine) or [_colour(look, style, spec.color)]
        notes += ["white over a dark photograph"] if not said.color and any(e.follows_photo for _, e in mine) else []
        pages = [(p.id, _says(e)) for p, e in mine if _says(e)]
        if role == "text_serif":
            notes += ["the lines of the page follow it", f"at most {r.fitting.shrink_pt:g} pt smaller, to fit"]
        if not said.sizes:
            out.append(_row(name, where, origin, spec, colours, sample=sample, notes=notes, pages=pages))
        for label, sizes in sorted(said.sizes.items(), key=lambda s: -s[1][1]):
            on = sorted({p.id for p, e in mine if e.size == label})
            of = seen([(p, e) for p, e in mine if e.size == label]) if not said.color else []
            out.append(_row(f"{name}, {label}", "The names on the contents page" if label == "list" else where, origin | {"size": own(f"{role}.sizes.{label}")}, spec, of or colours,
                            sizes=sizes, sample=sample, pages=[p for p in pages if p[0] in on], notes=[*notes, f"on {len(on)} layout{'s' if len(on) != 1 else ''}" if on else "on no layout yet"]))
    return out


def _cover(look, pack, templates):
    page, covers = looks.looks()[look], [t for t in templates if t.kind == "cover"]
    name, base, origin = looks.masthead(look), pack.text_styles["masthead"], _from(look, "masthead", cover=True)
    spec, colour = base, _colour(look, pack, base.color)
    if name:
        spec, said = base.model_copy(update={k: name[k] for k in ("font", "uppercase", "tracking")}), looks.looks()[look]["masthead"]
        for column in ("font", "tracking", "upper"):
            origin[column] = [_own(look, "look.json", f"masthead.{FIELDS[column]}") if FIELDS[column] in said else _at(CODE, "", UNSET[column])]
        if name.get("color"):
            colour = name["color"], _own(look, "look.json", "masthead.color")
    out = [_row("Name on the cover", "The name of the magazine", origin, spec, [colour], sample=page["name"], notes=["as wide as the cover lets it", "letters spaced by eye"])]
    for style, label, where, sample in COVER:
        mine = [(t, e) for t in covers for e in t.texts if e.style == style and not e.custom and e.slot not in registry.EDITION_SLOTS]
        if mine:
            spec = pack.text_styles[style]
            out.append(_row(label, where, _from(look, style, cover=True), spec,
                            [_colour(look, pack, c, _laid([t for t, e in mine if e.color == c], "color")) for c in dict.fromkeys(e.color or spec.color for _, e in mine)],
                            sample=sample, pages=sorted({(t.id, _says(e)) for t, e in mine if _says(e)})))
    return out


def _extra_from(look, piece, name, mine, base, tip):
    """{column: [where]} of a special piece: what custom_styles.json says of it, else the layout, else a tip's own rule, else its text style."""
    origin, label = dict(base), _from(look, "label")
    for column, field in FIELDS.items():
        laid = [t for t, e in mine if getattr(e, field, None) is not None and _differs(getattr(e, field), piece.get(field))]
        found = [_own(look, "custom_styles.json", f"styles.{name}.{field}")] if field in piece else []
        if not found and tip and column == "font" and "font" in tip[1]:
            found = label["font"]
        if not found and tip and column == "upper" and "uppercase" in tip[1]:
            found = [_at(CODE, "apps/layouts/resolver.py", "_tip")]
        if not found and tip and column == "size":
            found = [*base["size"], _at(CODE, "apps/layouts/resolver.py", "_tip")]
        if laid and column in ("font", "size", "upper"):
            found = (found if len({t.id for t in laid}) < len({t.id for t, _ in mine}) else []) + [_laid(laid, field)]
        origin[column] = found or base[column]
    return origin


def _differs(one, two):
    return (list(one) if isinstance(one, tuple) else one) != two


def _extras(look, style, pack, templates):
    out = []
    for name, piece in registry.custom_styles(look).items():
        mine = [(t, e) for t in templates for e in t.texts if e.custom == name] if piece["type"] == "text" else []
        if not mine:
            continue
        drawn = [(t, e, *_drawn(e, pack if t.kind == "cover" else style)) for t, e in mine]
        cover, spec = mine[0][0].kind == "cover", drawn[0][2]
        sizes = (min(s[0] for *_, s in drawn), max(s[1] for *_, s in drawn))
        tip = resolver._tip(mine[0][1], mine[0][1].frame_mm, style)
        colour = lambda e: _colour(look, pack if cover else style, e.color or spec.color,
                                   _own(look, "custom_styles.json", f"styles.{name}.color") if e.color == piece.get("color") else _laid([t for t, x in mine if x.color == e.color], "color"))
        on = len({t.id for t, _ in mine})
        out.append(_row(name.replace("_", " ").capitalize(), piece.get("about", ""), _extra_from(look, piece, name, mine, _from(look, piece["style"], cover=cover), tip), spec,
                        [colour(e) for _, e in mine], sizes=sizes, sample={"hand_name": "Emma", "date_line": "January 2027", "badge_title": "The song"}.get(name, "small"),
                        pages=sorted({(t.id, _says(e, piece)) for t, e in mine if _says(e, piece)}),
                        notes=["as large as its circle lets it" if tip else "", f"on {on} layouts" if on > 1 else ""]))
    lists = [(t, e) for t in templates for e in t.elements if e.type == "contents"]
    for key, name, sample in CONTENTS:
        for said in dict.fromkeys(getattr(e, key) for _, e in lists if getattr(e, key)):
            mine, spec, origin = [(t, e) for t, e in lists if getattr(e, key) == said], style.text_styles[said], _from(look, said)
            field = {"style": lambda e: "color" if e.numbers == "right" else "number_color", "title_style": lambda e: "color", "note_style": lambda e: "note_color"}[key]
            large = [(t, e.number_pt) for t, e in mine if e.number_pt] if key == "style" else []
            if key == "title_style" and (upper := [t for t, e in mine if e.upper]):
                spec, origin = spec.model_copy(update={"uppercase": True}), origin | {"upper": [_laid(upper, "upper")]}
            if large:
                origin["size"] = [_laid([t for t, _ in large], "number_pt")]
            out.append(_row(name, "The list on the contents page", origin, spec, [_colour(look, style, getattr(e, field(e)), _laid([t], field(e))) for t, e in mine], sample=sample,
                            sizes=(min(n for _, n in large), max(n for _, n in large)) if large else None,
                            notes=["larger on the photographs"] if key == "style" and any(e.numbers == "only" for _, e in mine) else []))
    used = {(e.style, e.custom) for t in templates for e in t.texts if e.slot not in RUNNING}
    for name in sorted({s for s, custom in used if not custom} - INSIDE_STYLES - {c[0] for c in COVER} - {"masthead"}):    # one no group above shows
        spec = style.text_styles[name]
        out.append(_row(name.replace("_", " ").capitalize(), "", _from(look, name), spec, [_colour(look, style, spec.color)]))
    return out


def sheet(look):
    """{groups: [{name, about, rows}], accent, accents, palette, paragraph} of a collection."""
    t, page = rules.typography(look), looks.looks()[look]
    style, pack = _style(look)
    templates = _templates(page["design"])
    return {"look": look, "name": page["name"], "accent": style.colour("accent").upper(), "accents": [c.upper() for c in looks.accents(look)[1:]],
            "palette": [(name.replace("_", " "), colour.upper()) for name, colour in style.palette.items() if name != "accent"],
            "paragraph": {"indent": "First line indented", "space": "A space between paragraphs"}[t.paragraph],
            "groups": [{"name": "Inside pages", "about": "", "rows": _inside(look, style, templates)},
                       {"name": "Cover", "about": "A cover keeps its own ways", "rows": _cover(look, pack, templates)},
                       {"name": "Extras", "about": "The special pieces of this collection, and its contents list", "rows": _extras(look, style, pack, templates)}]}


def general():
    """{groups, facts: [(name, value, where it is set)]} of what every collection shares."""
    r, pages = rules.rules(), collections()
    reading, running = [], []
    first = _style(pages[0]["slug"])[0] if pages else None
    if first:
        for face, name, where, base in (("text_serif", "Text", "The articles of every magazine", "body"),
                                        ("text_light", "Light text", "Captions, boxes, second texts", "caption")):
            spec = first.text_styles[base].model_copy(update={"font": getattr(r.faces, face)})
            reading.append(_row(name, where, {"font": [_rule(f"faces.{face}")]}, spec, [], unset=dict.fromkeys(("size", "leading", "tracking", "upper", "colours"), "set by each magazine")))
    if first:
        said = r.running
        of = ", ".join(f"{spaced(family_of(looks.masthead(p['slug'])['font']))} ({p['name']})" for p in pages)
        for slot, label, where, sample in (("kicker", "Page head", "The name of the magazine, top outer corner", pages[0]["name"]), ("folio", "Page number", "Bottom outer corner", "24")):
            spec = first.text_styles[slot].model_copy(update={"font": looks.masthead(pages[0]["slug"])["font"], "size_pt": (said.size_pt,) * 2, "leading": said.leading,
                                                              "tracking": said.tracking, "uppercase": said.uppercase})
            running.append(_row(label, where, {c: [_rule(f"running.{FIELDS[c]}")] for c in ("size", "leading", "tracking", "upper")}, spec, [(said.color, _rule("running.color"))],
                                sample=sample, unset={"font": f"from the logo of each magazine: {of}"}, notes=["white over a dark photograph"]))
    if first:
        line = first.text_styles["label"].model_copy(update={"font": registry.EDITION["font"], "uppercase": False})
        code = lambda key: [_at(EVERY, "apps/layouts/registry.py", f"EDITION.{key}")]
        running.append(_row("Edition line", "Under the name on every cover", {"font": code("font"), "size": code("size_pt")}, line, [], sizes=registry.EDITION["size_pt"],
                            sample="Personal edition • May 2027", unset=dict.fromkeys(("leading", "tracking", "upper", "colours"), "set by each cover")))
    mm, a, c = (lambda v: f"{v:g} mm"), r.type_area, r.columns
    facts = [
        ("Page", f"{r.trim_mm.width:g} × {r.trim_mm.height:g} mm", "trim_mm"),
        ("Margins", f"top {mm(a.top_mm)}, bottom {mm(a.bottom_mm)}, outer {mm(a.outer_mm)}, inner {mm(a.inner_mm)}", "type_area"),
        ("Columns", f"{c.count} of {r.column_width:.1f} mm, {mm(c.gutter_mm)} apart", "columns"),
        ("Page head and number", f"{mm(r.running.head_from_trim_mm)} from the top edge, {mm(r.running.folio_from_trim_mm)} from the bottom edge", "running"),
        ("Line height of the text", f"{r.baseline.leading[0]:g} to {r.baseline.leading[1]:g} × its size", "baseline"),
        ("Line height of titles", f"{r.titles.leading[0]:g} to {r.titles.leading[1]:g} × their size", "titles"),
        ("Drop cap", f"{r.drop_cap.lines} lines, one a page or a spread", "drop_cap"),
        ("Crosshead", f"{r.crosshead.lines_above} free line above", "crosshead"),
        ("A text too long", f"at most {r.fitting.shrink_pt:g} pt smaller, same line height; then it is shortened", "fitting"),
        ("Main colour", "only on " + ", ".join(next(n for k, n, *_ in ROLES if k == role).lower() + "s" for role in r.accent.roles), "accent"),
    ]
    return {"groups": [{"name": "Reading", "about": "The same two faces in every magazine", "rows": reading},
                       {"name": "On every page", "about": "", "rows": running}],
            "facts": [(name, value, f"rules.json → {key}") for name, value, key in facts], "scheme": scheme([key for *_, key in facts], rules.typography(pages[0]["slug"]) if pages else None)}


def scheme(keys, typography):
    """The rules drawn on two facing pages, in mm, from their own numbers: [{kind, cls, ...}] for templates/admin/styles_scheme.html.
    Every rule carries the number of its line in the table (`keys`, in its order)."""
    r, out = rules.rules(), []
    page_w, page_h, a, c, col = r.trim_mm.width, r.trim_mm.height, r.type_area, r.columns, r.column_width
    step = (typography.step_pt if typography else 12) * 0.3528
    add = lambda kind, cls, **at: out.append({"kind": kind, "cls": cls} | {k: round(v, 2) if isinstance(v, float) else v for k, v in at.items()})
    mark = lambda key, x, y: add("mark", "", x=x, y=y, n=keys.index(key) + 1)

    def across(x1, x2, y, words, dy=-2.5):           # a measure from side to side, and one from top to bottom
        add("line", "measure", x1=x1, y1=y, x2=x2, y2=y)
        for x in (x1, x2):
            add("line", "measure", x1=x, y1=y - 2, x2=x, y2=y + 2)
        add("text", "said", x=(x1 + x2) / 2, y=y + dy, words=words, anchor="middle")

    def down(x, y1, y2, words, dx=3.5, anchor="start"):
        add("line", "measure", x1=x, y1=y1, x2=x, y2=y2)
        for y in (y1, y2):
            add("line", "measure", x1=x - 2, y1=y, x2=x + 2, y2=y)
        add("text", "said", x=x + dx, y=(y1 + y2) / 2 + 2, words=words, anchor=anchor)
    area_h = page_h - a.top_mm - a.bottom_mm
    left = [a.outer_mm + i * (col + c.gutter_mm) for i in range(c.count)]
    right = [page_w + a.inner_mm + i * (col + c.gutter_mm) for i in range(c.count)]
    for x in (0, page_w):
        add("rect", "page", x=x, y=0, w=page_w, h=page_h)
    for x in left + right:
        add("rect", "column", x=x, y=a.top_mm, w=col, h=area_h)
    for x in (a.outer_mm, page_w + a.inner_mm):
        add("rect", "area", x=x, y=a.top_mm, w=page_w - a.outer_mm - a.inner_mm, h=area_h)

    # the page on the left: a story
    head, foot = r.running.head_from_trim_mm, page_h - r.running.folio_from_trim_mm
    add("text", "small", x=a.outer_mm, y=head + 3.5, words="Name of the magazine", anchor="start")
    add("text", "small", x=a.outer_mm, y=foot, words="24", anchor="start")
    size, title = 21.0, a.top_mm + 22
    line = size * sum(r.titles.leading) / 2
    add("text", "title", x=a.outer_mm, y=title, words="The title takes", anchor="start", size=size)
    add("text", "title", x=a.outer_mm, y=title + line, words="the main colour", anchor="start", size=size)
    down(page_w - a.inner_mm - 32, title, title + line, f"{r.titles.leading[0]:g}–{r.titles.leading[1]:g} ×")
    mark("titles", page_w - a.inner_mm - 6, title - 6)
    mark("accent", a.outer_mm - 6.5, title - 6)
    top, rows = title + line + 20, 0
    rows = int((page_h - a.bottom_mm - top) / step)
    cap, cross = r.drop_cap.lines, rows // 2
    for i, x in enumerate(left):
        for n in range(rows):
            y = top + n * step
            if i == 1 and cross - r.crosshead.lines_above <= n <= cross or i == 2 and n > rows * 0.72:
                continue
            indent = 15 if i == 0 and n < cap else 0
            add("line", "words", x1=x + indent, y1=y, x2=x + col * (0.62 if i == 1 and n == cross - r.crosshead.lines_above - 1 else 1), y2=y)
    add("text", "cap", x=left[0] - 0.5, y=top + (cap - 1) * step + 0.5, words="W", anchor="start", size=cap * step * 1.28)
    mark("drop_cap", left[0] - 6.5, top + step)
    add("text", "cross", x=left[1], y=top + cross * step + 1, words="A crosshead", anchor="start")
    mark("crosshead", left[1] + 47, top + cross * step - step)
    end = top + rows * 0.72 * step + 12
    full = typography.body_pt if typography else 9
    add("text", "fits", x=left[2], y=end, words=f"Too long? {full:g} pt", anchor="start", size=6.4)
    add("text", "fits", x=left[2], y=end + 9, words=f"becomes {full - r.fitting.shrink_pt:g} pt", anchor="start", size=6.4 * (full - r.fitting.shrink_pt) / full)
    mark("fitting", left[2] + 51, end + 3)

    # the page on the right: its measures
    far = page_w * 2
    across(0, page_w, -9, f"{page_w:g} mm")
    across(page_w, far, -9, f"{page_w:g} mm")
    down(-9, 0, page_h, f"{page_h:g} mm", dx=-3, anchor="end")
    mark("trim_mm", page_w, -11)
    y = a.top_mm + 58
    for x in right:
        across(x, x + col, y, f"{col:.1f} mm")
    for x in right[1:]:
        add("text", "said", x=x - c.gutter_mm / 2, y=y + 13, words=f"{c.gutter_mm:g}", anchor="middle")
        add("line", "measure", x1=x - c.gutter_mm, y1=y + 5, x2=x, y2=y + 5)
    mark("columns", right[1] + col / 2, y - 18)
    middle = a.top_mm + 100
    across(page_w, page_w + a.inner_mm, middle, f"{a.inner_mm:g}", dy=9)
    across(far - a.outer_mm, far, middle, f"{a.outer_mm:g}", dy=9)
    down(right[1] + col / 2, 0, a.top_mm, f"{a.top_mm:g} mm")
    down(right[1] + col / 2, page_h - a.bottom_mm, page_h, f"{a.bottom_mm:g} mm")
    mark("type_area", right[1] + col / 2 - 9, a.top_mm / 2)
    down(far - a.outer_mm - 18, 0, head, f"{head:g} mm", dx=-3.5, anchor="end")
    down(far - a.outer_mm - 18, foot, page_h, f"{r.running.folio_from_trim_mm:g} mm", dx=-3.5, anchor="end")
    mark("running", far - a.outer_mm - 50, head)
    add("text", "small", x=far - a.outer_mm, y=head + 3.5, words="Name", anchor="end")
    add("text", "small", x=far - a.outer_mm, y=foot, words="25", anchor="end")
    big, y = 15.0, page_h - a.bottom_mm - 72                # the running text, near
    line = big * (typography.text_serif.leading or 1.3 if typography else 1.3)
    for n, words in enumerate(("The morning light", "came slowly over", "the roofs")):
        add("text", "near", x=right[0] + 4, y=y + n * line, words=words, anchor="start", size=big)
    down(right[2] - 2, y, y + line, f"{r.baseline.leading[0]:g}–{r.baseline.leading[1]:g} ×")
    mark("baseline", right[2] + 46, y + line / 2)
    return out
