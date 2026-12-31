"""The lab on the magazine's rules (apps/layouts/rules.py), for a collection that has its own typography: the boxes drawn or
proposed go onto the columns of the type area (a photograph may run out to the trim or the fold, a text may not), a
photograph that reaches the top stands on the type area's top, and each box says which columns it covers (`grid`), so the
layout saved follows the rules as they are. The general rules and a collection's typography are read and saved here too,
with a specimen of the collection's type drawn by the real renderer."""
import base64
import io
import json

from django.conf import settings
from pydantic import ValidationError

from apps.layouts import registry, rules
from apps.layouts.schema import Template
from apps.rendering.pdf import write_atomic
from apps.rendering.text import font_files

from .drafting import LabError

FREE_STYLES = ("caption", "label", "quote", "kicker")     # text light, title light, a quote: placed freely, in a box or a circle
ROLE_NAMES = {"text_serif": "Text serif", "text_light": "Text light", "title_serif": "Titlu serif", "title_light": "Titlu light",
              "subtitle": "Subtitlu", "crosshead": "Intertitlu", "drop_cap": "Letrină", "caption": "Legendă foto"}


def on_rules(look):
    """Whether a collection is drawn on the magazine's rules: it has its typography."""
    return rules.typography(look) is not None


def step_mm(look):
    """The baseline grid's step of a collection on the rules, in mm; None for another."""
    found = rules.typography(look)
    return round(found.step_pt * rules.PT, 4) if found else None


def _snappable(b):
    if b.get("kind") == "image":
        return True
    if b.get("kind") == "rule":
        return True
    return b.get("kind") == "text" and not (b.get("slot") or "").startswith(("caption", "tip")) and b.get("style") not in FREE_STYLES


def snap(boxes, kind, look):
    """The boxes on the columns, each with its `grid`; those placed freely (a badge, a caption, an accessory) as they were.
    A box already on its columns keeps them."""
    if not on_rules(look):
        return boxes
    r = rules.rules()
    span = 2 if kind == "spread" else 1
    top, near, tol = r.type_area.top_mm, r.photos.top_to_type_area_within_mm, r.photos.tolerance_mm
    out = []
    for b in boxes:
        b = dict(b)
        if _snappable(b) and b.get("w", 0) > 0:
            text = b["kind"] != "image"
            found = rules.snap_columns(r, span, float(b["x"]), float(b["x"]) + float(b["w"]), text=text)
            if found:
                cols, edges, _ = found
                x, w = rules.grid_x(r, span, cols, edges)
                b["x"], b["w"] = round(x, 3), round(w, 3)
                b["grid"] = {"cols": list(cols), **({"edges": list(edges)} if edges else {})}
            if b["kind"] == "image" and tol < float(b["y"]) < top + near and abs(float(b["y"]) - top) > 0.01:
                b["h"], b["y"] = round(float(b["h"]) + float(b["y"]) - top, 2), top
        out.append(b)
    return out


def grid_of(b, kind):
    """The box's `grid` while it still stands on those columns; None once it was moved off them by hand."""
    grid = b.get("grid")
    if not grid:
        return None
    try:
        x, w = rules.grid_x(rules.rules(), 2 if kind == "spread" else 1, tuple(grid["cols"]), tuple(grid.get("edges") or ()))
    except (ValueError, KeyError, TypeError):
        return None
    if abs(x - float(b["x"])) > 0.05 or abs(w - float(b["w"])) > 0.05:
        return None
    return {"cols": list(grid["cols"]), **({"edges": list(grid["edges"])} if grid.get("edges") else {})}


def findings(spec):
    """What the boxes of a draft do against the rules, in the lab's words: [{box, message}]."""
    look = spec.get("look", "")
    if not on_rules(look):
        return []
    from .drafting import parsed, template_from
    template = parsed(template_from(spec))
    words = {"type_area": "iese din oglinda paginii", "columns": "nu stă pe coloane", "align": "text lung centrat",
             "accent": "culoarea dominantă e doar pentru titlu, intertitlu și letrină", "face": "alt font decât al colecției",
             "top": "poza ajunge sus: se aliniază la oglindă sau la margine"}
    return [{"box": element, "code": rule, "message": f"{words.get(rule, rule)} ({what})"}
            for element, rule, what in rules.audit(template, look)]


# --- the general rules and a collection's typography ---------------------------------------------------------------------

def rules_now():
    r = rules.rules()
    return {"rules": r.model_dump(), "column_width": round(r.column_width, 3), "area": [r.area_width, r.area_height],
            "columns": {"spread": r.column_edges(2), "single_page": r.column_edges(1)}}


def save_rules(data):
    """Saved only when every layout of the library still loads under them (a narrower type area would put words in the
    margin): otherwise the rules stay as they were and the reason is said."""
    try:
        model = rules.Rules.model_validate(data)
    except ValidationError as exc:
        raise LabError(registry.readable(exc)) from exc
    path = settings.TEMPLATE_LIBRARY / "rules.json"
    before = path.read_text(encoding="utf-8")
    write_atomic(path, (json.dumps(model.model_dump(), indent=2, ensure_ascii=False) + "\n").encode())
    rules._cache.clear()
    try:
        for layout in (p for pattern in registry.LAYOUTS for p in settings.TEMPLATE_LIBRARY.glob(pattern)):
            try:
                registry.parse_template(layout.read_text(encoding="utf-8"), layout)
            except (registry.TemplateError, ValueError) as exc:
                raise LabError(f"{layout.stem}: {exc}. The rules stay as they were.") from exc
    except LabError:
        write_atomic(path, before.encode())
        rules._cache.clear()
        raise
    registry._cache.clear()
    return audits()


def typography_now(look):
    """The collection's typography; for a collection not on the rules yet, the start of one: Wedding's roles, with the faces,
    sizes and capitals its own design sets today (so that saving it changes nothing but the rules themselves)."""
    found = rules.typography(look)
    if found:
        return {"typography": found.model_dump(), "own": True}
    from apps.magazines import looks
    start = rules.typography("wedding")
    if not start:
        raise LabError("There is no typography to start from.")
    pack = registry.get_style((looks.looks().get(look) or {}).get("design") or "starter_classic")
    made = start.model_dump() | {"look": look, "accent": looks.accent(look) or start.accent, "about": ""}
    for role in ("text_serif", "text_light", "title_serif", "title_light", "subtitle", "caption"):
        names = [n for n in made[role]["styles"] if n in pack.text_styles] or {"text_light": ["caption"]}.get(role, [])
        if not names:
            continue
        values = [{"font": t.font, "size_pt": list(t.size_pt), "leading": t.leading, "tracking": t.tracking, "uppercase": t.uppercase}
                  for t in (pack.text_styles[n] for n in names)]
        # what all the styles of the role agree on (two kinds of title keep their own sizes)
        made[role] |= {k: (v if all(o[k] == v for o in values) else None) for k, v in values[0].items()}
        made[role] |= {"faces": [], "styles": made[role]["styles"] if role != "text_light" else []}
    for role in ("text_serif", "text_light", "caption"):        # the faces every collection reads in (rules.json), until it names its own
        made[role]["font"] = None
    made["text_serif"] |= {"size_pt": [made["text_serif"]["size_pt"][1]] * 2, "leading": 1.3333}
    made["title_light"]["leading"] = min(max(made["title_light"]["leading"] or 1.1, 1.0), 1.15)
    made["crosshead"]["font"] = pack.text_styles["label"].font
    made["drop_cap"]["font"] = pack.drop_cap.font if pack.drop_cap else made["title_serif"]["font"]
    return {"typography": rules.Typography.model_validate(made).model_dump(), "own": False}


def valid_typography(look, data):
    """The typography model of these settings, refused (LabError) when they break the model or name a font not installed."""
    from apps.magazines import looks
    if look not in looks.looks():
        raise LabError("No such collection.")
    try:
        model = rules.Typography.model_validate(data | {"look": look})
    except ValidationError as exc:
        raise LabError(registry.readable(exc)) from exc
    installed = font_files()
    for role in ("text_serif", "text_light", "title_serif", "title_light", "subtitle", "caption"):
        spec = getattr(model, role)
        for face in [spec.font, *spec.faces]:
            if face and face not in installed:
                raise LabError(f"{role}: font {face} is not installed")
    for face in (model.crosshead.font, model.drop_cap.font):
        if face not in installed:
            raise LabError(f"font {face} is not installed")
    return model


def save_typography(look, data):
    model = valid_typography(look, data)
    path = settings.TEMPLATE_LIBRARY / "looks" / look / "typography.json"
    write_atomic(path, (json.dumps(model.model_dump(exclude_defaults=False), indent=2, ensure_ascii=False) + "\n").encode())
    return audit(look)


def audit(look):
    """{layout: [{element, rule, what}]} of every layout a collection's magazines can take."""
    from apps.magazines import audit as collection
    return {name: [{"element": e, "rule": r, "what": w} for e, r, w in rows] for name, rows in collection.audit(look).items()}


def audits():
    from apps.magazines import looks
    return {slug: audit(slug) for slug in looks.looks() if rules.typography(slug)}


# --- a specimen of a collection's type -----------------------------------------------------------------------------------

SPECIMEN = {
    "headline": "The day we said yes",
    "standfirst": "A morning of light, a long table under the trees and everyone we love around us.",
    "body": ("The morning light came slowly over the roofs and settled on the water, where every small wave took a little of "
             "its colour. Nothing hurried that day. The path followed the edge of the field and then turned towards the "
             "hills, and we walked it together.\n## Under the trees\nThe table stood under the old walnut trees, laid with "
             "white linen and the flowers we had picked the evening before. Our friends came one by one, and the "
             "afternoon went on long after the sun had gone behind the hill. ") * 2,
    "tip_title": "Good to know",
    "tip": "Ask a friend to keep the time, so you can forget it.",
    "caption_hero": "The walk to the trees, just before noon.",
}


def specimen(look, data=None):
    """{image}: a page set in the collection's type on its columns and baseline grid, drawn by the real renderer; with
    `data`, in those settings as they would be saved (the Preview of the style options), nothing written."""
    if data:
        with rules.trying(look, valid_typography(look, data)):
            return specimen(look)
    from apps.layouts.resolver import Facts, Setting, resolve
    from apps.layouts.schema import Content, PhotoPlacement
    from apps.magazines import looks
    from apps.rendering.images import Asset
    from apps.rendering.pdf import rasterise, render_bytes

    from .drafting import Photos, _photos_for, sample_folder
    if not on_rules(look):
        raise LabError("This collection has no typography yet: save its settings first.")
    page = looks.looks().get(look) or {}
    design = page.get("design") or "starter_classic"
    r = rules.rules()
    cols = lambda a, b, edges=(): dict(zip(("x", "w"), (round(v, 3) for v in rules.grid_x(r, 1, (a, b), edges))))
    raw = {"schema_version": 1, "id": f"{design}_specimen", "name": "Specimen", "kind": "single_page", "photo_captions": True, "elements": [
        {"id": "hero", "type": "image", "slot": "hero", "grid": {"cols": [1, 3], "edges": ["left", "right"]},
         "frame_mm": {**cols(1, 3, ("left", "right")), "y": 0, "h": 110}, "bleed_edges": ["left", "top", "right"]},
        {"id": "headline", "type": "text", "slot": "headline", "style": "feature_headline", "max_lines": 2, "grid": {"cols": [1, 3]},
         "frame_mm": {**cols(1, 3), "y": 118, "h": 30}},
        {"id": "standfirst", "type": "text", "slot": "standfirst", "style": "standfirst", "max_lines": 3, "grid": {"cols": [1, 2]},
         "frame_mm": {**cols(1, 2), "y": 150, "h": 20}, "below": {"id": "headline", "gap_mm": 3}},
        {"id": "body", "type": "text", "slot": "body", "style": "body", "max_lines": 200, "columns": 3, "column_gap_mm": r.columns.gutter_mm,
         "subheads": 1, "grid": {"cols": [1, 3]}, "frame_mm": {**cols(1, 3), "y": 176, "h": 109}, "below": {"id": "standfirst", "gap_mm": 5}},
    ]}
    template = registry.parse_template(json.dumps(raw))
    photos = Photos(sample_folder(look))
    chosen, sizes = _photos_for(template, photos)
    assets = {n: Asset(n, *sizes[n], n) for n in set(chosen.values())}
    setting = Setting(design, title=page.get("name") or look, accent=looks.accent(look), look=look, masthead=looks.masthead(look),
                      contents=[(SPECIMEN["headline"], 10, "")], facts={n: Facts(*sizes[n]) for n in assets},
                      captions={chosen["hero"]: SPECIMEN["caption_hero"]} if "hero" in chosen else {})
    content = Content(template_id=template.id, texts={k: v for k, v in SPECIMEN.items() if k in template.text_slots},
                      photos={slot: PhotoPlacement(asset_id=n) for slot, n in chosen.items()})
    instance = resolve(content, setting, 11, template)
    pdf = render_bytes([instance], photos, assets)
    picture = rasterise(pdf, 0, 110).convert("RGB")
    buffer = io.BytesIO()
    picture.save(buffer, "PNG", optimize=True)
    return {"image": base64.b64encode(buffer.getvalue()).decode(),
            "overflow": [e.slot for e in instance.elements if e.type == "text" and e.overflow]}
