"""The boxes of the layout lab and our templates, both ways, and the preview of a layout that is not in the library yet.

A box is what the lab draws: {"id", "kind", "x", "y", "w", "h", ...}, in millimetres from the top-left corner of the page (or of
the 420 mm canvas of a spread). Their order is the depth order: a later box stands above an earlier one. Kinds:
image, text, circle, tip (a round badge with a title and a tip inside), contents, art, rule, rect. Fields the lab does not
edit travel in "extra", so that opening a layout and saving it again loses nothing.
"""
import base64
import io
import json
import re
from pathlib import Path

from django.conf import settings
from PIL import Image, ImageOps

from apps.lab import detect
from apps.layouts.schema import RUNNING
from apps.layouts import registry
from apps.layouts.constraints import check
from apps.layouts.resolver import TIP_TITLE_PT, Facts, Setting, resolve
from apps.layouts.schema import Content, PhotoPlacement
from apps.magazines.placeholder import Filler
from apps.rendering.images import Asset
from apps.rendering.text import block_height
from apps.rendering.pdf import rasterise, render_bytes, write_atomic

NAME = re.compile(r"^[a-z0-9][a-z0-9_]{0,40}$")        # the template's id is "<design>_<name>": it begins with a letter all the same
EXAMPLES = settings.BASE_DIR / "docs" / "exemple"
SAMPLE_PHOTOS = settings.BASE_DIR / "tools" / "examples"
BLEED_SNAP_MM = 3          # a photograph this close to the trimmed edge goes into the bleed
TIP_SQUARE = 0.69          # the words of a badge stand in the square inside its circle

# What the lab manages itself; everything else of an element is kept in "extra".
MANAGED = {"id", "type", "frame_mm", "parts", "drawn_w", "slot", "style", "align", "color", "max_lines", "columns", "subheads",
           "size_pt", "capacity", "weight", "bleed_edges", "aspect_range", "overlaps", "src", "numbers", "first", "count", "valign",
           "default_text", "font", "uppercase", "subheads_upper", "lines_up", "grid", "size"}


class LabError(ValueError):
    pass


def drafts_folder(design, look=""):
    """A look's drafts in its own folder (editorial_templates/looks/<look>/drafts), so they touch no other look; those of
    no look with the design's."""
    if look and NAME.match(look.replace("-", "_")):
        return settings.TEMPLATE_LIBRARY / "looks" / look / "drafts"
    return registry.home(design) / "drafts"


# --- boxes -> template -------------------------------------------------------

def _frame(b):
    return {"x": round(float(b["x"]), 2), "y": round(float(b["y"]), 2), "w": round(float(b["w"]), 2), "h": round(float(b["h"]), 2)}


def _bled(frame, width, height):
    """A photograph that comes within 3 mm of a trimmed edge is drawn to the edge and runs into the bleed there."""
    edges = []
    if frame["x"] <= BLEED_SNAP_MM:
        frame["w"], frame["x"] = round(frame["w"] + frame["x"], 2), 0
        edges.append("left")
    if frame["y"] <= BLEED_SNAP_MM:
        frame["h"], frame["y"] = round(frame["h"] + frame["y"], 2), 0
        edges.append("top")
    if frame["x"] + frame["w"] >= width - BLEED_SNAP_MM:
        frame["w"] = round(width - frame["x"], 2)
        edges.append("right")
    if frame["y"] + frame["h"] >= height - BLEED_SNAP_MM:
        frame["h"] = round(height - frame["y"], 2)
        edges.append("bottom")
    return edges


def _meets(a, b):
    return a["x"] < b["x"] + b["w"] - 0.01 and b["x"] < a["x"] + a["w"] - 0.01 and a["y"] < b["y"] + b["h"] - 0.01 and b["y"] < a["y"] + a["h"] - 0.01


def _lines(b, style):
    """How many lines a text may take when the lab did not say: as many as its height holds at the style's smallest size."""
    if b.get("max_lines"):
        return int(b["max_lines"])
    size = (b.get("size_pt") or style.size_pt)[0]
    return max(1, min(200, int(float(b["h"]) / (size * style.leading * 0.3528))))


def template_from(spec):
    """The template drawn in the lab, as a dict in the library's format (not validated yet)."""
    design, kind, name = spec["design"], spec["kind"], spec.get("name") or "draft"
    if kind not in ("spread", "single_page", "cover") or design not in registry.designs():
        raise LabError("Choose a design and the kind of page.")
    if not NAME.match(name):
        raise LabError("The name has small letters, digits and _ only, for example 01_aisle.")
    width, height = (420 if kind == "spread" else 210), 297
    style = registry.get_style(design)
    elements, tips = [], 0
    for b in spec["boxes"]:
        if b.get("kind") == "text" and b.get("slot") in RUNNING:
            continue                       # the library sets the title of the magazine and the page numbers on every page
        e = dict(b.get("extra") or {})
        e["id"], frame = b["id"], _frame(b)
        k = b["kind"]
        if k == "image":
            edges = _bled(frame, width, height)
            if set(edges) == set(b.get("bleed_edges") or []):
                edges = list(b.get("bleed_edges") or [])          # as the layout had them
            aspect = frame["w"] / frame["h"]
            kept = b.get("aspect_range") if b.get("aspect_of") and abs(float(b["aspect_of"]) - b["w"] / b["h"]) < 0.005 else None
            e.update(type="image", slot=b.get("slot") or b["id"], weight=int(b.get("weight") or 1),
                     aspect_range=kept or [round(max(0.2, aspect * 0.55), 2), round(min(5, aspect * 1.8), 2)])
            if edges:
                e["bleed_edges"] = edges
        elif k == "text":
            text_style = style.text_styles.get(b.get("style") or "body")
            if text_style is None:
                raise LabError(f"{b['id']}: unknown text style {b.get('style')}")
            e.update(type="text", slot=b.get("slot") or b["id"], style=b.get("style") or "body", max_lines=_lines(b, text_style))
            for field in ("align", "color", "valign", "default_text", "font"):
                if b.get(field):
                    e[field] = b[field]
            if b.get("uppercase") is not None:
                e["uppercase"] = bool(b["uppercase"])
            if b.get("lines_up") in ("top", "bottom"):
                e["lines_up"] = b["lines_up"]          # "none": chosen in the lab not to, and left so by the alignment
            if b.get("subheads_upper"):
                e["subheads_upper"] = True             # otherwise its subheads stay as they were written
            for field in ("columns", "subheads", "capacity"):
                if b.get(field):
                    e[field] = int(b[field])
            if b.get("size") and not b.get("size_pt"):
                e["size"] = b["size"]                  # a size of the collection's, by its name; one set in the lab wins
            if b.get("size_pt"):
                e["size_pt"] = [float(v) for v in b["size_pt"]]
                # the box holds its lines at the smallest size it was given: measured on the ink of the example's letters,
                # it lacks the room above and below them that every line of ours keeps
                if e["max_lines"] <= 20:
                    smallest = e["size_pt"][0]
                    needed = block_height(e["max_lines"], smallest, smallest * text_style.leading, text_style.ascent, text_style.descent)
                    if frame["h"] < needed:
                        frame["h"] = round(needed + 0.25, 2)
            if e["slot"] == "body" and "extra" not in b:
                e["optional"] = False             # a new column of running text: the page is unfinished without it
        elif k in ("circle", "tip"):
            side = round((frame["w"] + frame["h"]) / 2, 2)
            frame["w"] = frame["h"] = side
            e.update(type="circle", color=b.get("color") or "accent")
            if k == "tip":
                e["shown_with"] = "tip"
        elif k == "contents":
            e.update(type="contents")
            for field in ("color", "style"):
                if b.get(field):
                    e[field] = b[field]
            for field in ("numbers", "first", "count"):
                if b.get(field) not in (None, ""):
                    e[field] = b[field] if field == "numbers" else int(b[field])
        elif k == "art":
            e.update(type="art", src=b.get("src") or "")
            if b.get("bleed_edges"):
                e["bleed_edges"] = list(b["bleed_edges"])     # an accessory cut by the page's edges, as the layout has it
        elif k == "rule":
            e.update(type="rule", color=b.get("color") or "ink")
        elif k == "rect":
            e.update(type="rect", color=b.get("color") or "tint")
            if b.get("bleed_edges"):
                e["bleed_edges"] = list(b["bleed_edges"])     # a panel that runs out of the page
        elif k in ("gradient", "barcode", "repeat"):
            e["type"] = k                         # drawn by the design itself: kept as it was
        else:
            raise LabError(f"{b['id']}: unknown kind {k}")
        from .ruled import grid_of
        grid = grid_of(b, kind)
        if grid:            # on the columns: its x and width as the rules give them (the library sets them so again)
            from apps.layouts import rules
            x, w = rules.grid_x(rules.rules(), 2 if kind == "spread" else 1, tuple(grid["cols"]), tuple(grid.get("edges") or ()))
            frame["x"], frame["w"] = round(x, 3), round(w, 3)
            e["grid"] = grid
        e["frame_mm"] = frame
        elements.append(e)
        if k == "tip" and b.get("parts"):
            tips += 1
            e["shown_with"] = b.get("shown_with") or "tip"
            scale = frame["w"] / float(b.get("drawn_w") or frame["w"])
            for part in b["parts"]:
                f = part["frame_mm"]
                elements.append(part | {"frame_mm": {"x": round(frame["x"] + f["x"] * scale, 2), "y": round(frame["y"] + f["y"] * scale, 2),
                                                     "w": round(f["w"] * scale, 2), "h": round(f["h"] * scale, 2)}})
        elif k == "tip":
            tips += 1
            mark = "" if tips == 1 else f"_{tips}"
            e["shown_with"] = f"tip{mark}"
            side = frame["w"] * TIP_SQUARE
            x, y = frame["x"] + (frame["w"] - side) / 2, frame["y"] + (frame["h"] - side) / 2
            base = {"type": "text", "align": "center", "color": "paper", "shown_with": f"tip{mark}"}
            # TOP TIP, large, in capitals and on one line in every magazine (the resolver's rule): the room for TIP_TITLE_PT,
            # and its words keep the other half at least
            title_lines, text_pt = 1, _pt(b.get("text_pt"))
            title_h = round(min(title_lines * TIP_TITLE_PT * 0.3528 * 1.25 + 1, side / 2), 2)
            title = base | {"id": f"{b['id']}_title", "slot": f"tip_title{mark}", "style": "label", "max_lines": title_lines,
                            "frame_mm": {"x": round(x, 2), "y": round(y, 2), "w": round(side, 2), "h": title_h}}
            if b.get("title_font"):
                title["font"] = b["title_font"]
            text = base | {"id": f"{b['id']}_text", "slot": f"tip{mark}", "style": "caption", "max_lines": int(b.get("text_lines") or 6),
                           "frame_mm": {"x": round(x, 2), "y": round(y + title_h + 1, 2), "w": round(side, 2), "h": round(side - title_h - 1, 2)}}
            if b.get("text_font"):
                text["font"] = b["text_font"]
            if text_pt:          # as many lines as the example's words would take: their size is the resolver's
                text["max_lines"] = max(text["max_lines"], int((side - title_h - 1) / (text_pt * 0.3528 * 1.3)))
            elements.append(title)
            elements.append(text)
    if contents_page(spec) and not any(e["type"] == "contents" for e in elements):
        room = free_room(elements, width, height, kind)
        if room:
            elements.append({"id": "contents", "type": "contents", "numbers": "left", "frame_mm": room})
    # What stands above another element says so: the depth order of the lab is meant.
    for i, e in enumerate(elements):
        under = [o["id"] for o in elements[:i] if _meets(o["frame_mm"], e["frame_mm"])]
        if under:
            e["overlaps"] = under
        else:
            e.pop("overlaps", None)
    made = {"schema_version": 1, "id": f"{design}_{name}", "name": spec.get("title") or name.replace("_", " ").capitalize(),
            "kind": kind, "background": spec.get("background") or "paper", "elements": elements,
            **({"photo_captions": True} if kind != "cover" else {})}      # a caption on every photograph, put there by the library
    return registry.undressed(made, registry.look_of(registry.home(design)))


def contents_page(spec):
    """Whether the page is a magazine's contents: its list of chapters and their page numbers are always ours, built from
    the magazine itself, never boxes taken from the example."""
    return bool(detect.CONTENTS.search(spec.get("example") or "") or detect.CONTENTS.search(spec.get("name") or ""))


CONTENTS_MIN_W = 40     # mm: the narrowest the list of chapters may be


def free_room(elements, width, height, kind, gap=4):
    """The largest rectangle within the working lines that nothing on the page touches (by gap): where the list of
    chapters goes. None when there is no room as wide as CONTENTS_MIN_W."""
    import numpy as np
    safe, gutter = detect.SAFE, detect.GUTTER
    taken = np.zeros((height, width), bool)
    taken[:safe, :] = taken[height - safe:, :] = True
    taken[:, :safe] = taken[:, width - safe:] = True
    if kind == "spread":
        taken[:, width // 2 - gutter:width // 2 + gutter] = True
    for e in elements:
        f = e["frame_mm"]
        x0, y0 = max(int(f["x"] - gap), 0), max(int(f["y"] - gap), 0)
        x1, y1 = min(int(np.ceil(f["x"] + f["w"] + gap)), width), min(int(np.ceil(f["y"] + f["h"] + gap)), height)
        taken[y0:y1, x0:x1] = True
    best, heights = None, np.zeros(width, int)
    for y in range(height):                         # the largest rectangle under a histogram, row by row
        heights = np.where(taken[y], 0, heights + 1)
        stack = []
        for x in range(width + 1):
            h = heights[x] if x < width else 0
            start = x
            while stack and stack[-1][1] >= h:
                start, top = stack.pop()
                w = x - start
                if w >= CONTENTS_MIN_W and (best is None or w * top > best[0]):
                    best = (w * top, start, y - top + 1, w, top)
            stack.append((start, h))
    if not best:
        return None
    _, x, y, w, h = best
    return {"x": float(x), "y": float(y), "w": float(w), "h": float(h)}


def _overlap(a, b, by=0.5):
    return a["x"] < b["x"] + b["w"] - by and b["x"] < a["x"] + a["w"] - by and a["y"] < b["y"] + b["h"] - by \
        and b["y"] < a["y"] + a["h"] - by


def _covers(frames, start, end, along, size, reach=8):
    """Whether the frames together span start..end along x or y (by `reach` at its ends), without a hole wider than reach."""
    spans = sorted((f[along], f[along] + f[size]) for f in frames)
    if not spans or spans[0][0] > start + reach:
        return False
    edge = spans[0][1]
    for a, b in spans[1:]:
        if a > edge + reach:
            return False
        edge = max(edge, b)
    return edge >= end - reach


def declare_overlaps(elements):
    """What sits on a photograph says so (a badge's circle and its words on a photograph that grew under them)."""
    for o in elements:
        if o["type"] == "image":
            continue
        for e in elements:
            if e["type"] == "image" and _overlap(o["frame_mm"], e["frame_mm"]) and e["id"] not in o.get("overlaps", []):
                o["overlaps"] = [*o.get("overlaps", []), e["id"]]


def grow_into(elements, room, reach=8):
    """The photographs next to a room left empty (where the running text was, on a page without words) grow into it: those
    above or below it, or else those beside it, when together they span it; with photographs on both sides each takes half,
    keeping the gutter between them. A photograph never grows over another or over words (a badge's circle may sit on it).
    Returns whether the room is filled; the aspect ranges follow the new frames."""
    images = [e for e in elements if e["type"] == "image"]
    solid = [e for e in elements if e["type"] in ("image", "text") and not e["id"].startswith("badge")]
    r = room
    sides = (("y", "h", "x", "w"), ("x", "w", "y", "h"))      # above/below first, then left/right
    for pos, size, along, width in sides:
        before = [e for e in images if r[pos] - reach <= e["frame_mm"][pos] + e["frame_mm"][size] <= r[pos] + 0.5
                  and _overlap({**e["frame_mm"], pos: r[pos], size: r[size]}, r)]
        after = [e for e in images if r[pos] + r[size] - 0.5 <= e["frame_mm"][pos] <= r[pos] + r[size] + reach
                 and _overlap({**e["frame_mm"], pos: r[pos], size: r[size]}, r)]
        ok_before = _covers([e["frame_mm"] for e in before], r[along], r[along] + r[width], along, width, reach)
        ok_after = _covers([e["frame_mm"] for e in after], r[along], r[along] + r[width], along, width, reach)
        if not (ok_before or ok_after):
            continue
        ways = [w for w, ok in (("both", ok_before and ok_after), ("before", ok_before), ("after", ok_after)) if ok]
        for way in ways:
            new = {}
            if way == "both":
                low = max(e["frame_mm"][pos] + e["frame_mm"][size] for e in before)
                high = min(e["frame_mm"][pos] for e in after)
                gutter = min(r[pos] - low, high - r[pos] - r[size])
                middle = (low + high) / 2
                for e in before:
                    new[e["id"]] = {**e["frame_mm"], size: round(middle - gutter / 2 - e["frame_mm"][pos], 2)}
                for e in after:
                    end = e["frame_mm"][pos] + e["frame_mm"][size]
                    new[e["id"]] = {**e["frame_mm"], pos: round(middle + gutter / 2, 2), size: round(end - middle - gutter / 2, 2)}
            elif way == "before":
                for e in before:
                    new[e["id"]] = {**e["frame_mm"], size: round(r[pos] + r[size] - e["frame_mm"][pos], 2)}
            else:
                for e in after:
                    end = e["frame_mm"][pos] + e["frame_mm"][size]
                    new[e["id"]] = {**e["frame_mm"], pos: r[pos], size: round(end - r[pos], 2)}
            if any(_overlap(f, o["frame_mm"]) for f in new.values() for o in solid if o["id"] not in new):
                continue                # it would cover another photograph or words: another way, if any
            for e in images:
                if e["id"] in new:
                    e["frame_mm"] = new[e["id"]]
                    aspect = new[e["id"]]["w"] / new[e["id"]]["h"]
                    e["aspect_range"] = [round(max(0.2, aspect * 0.55), 2), round(min(5, aspect * 1.8), 2)]
            declare_overlaps(elements)
            return True
    return False


def parsed(raw):
    """The template as the library would load it, or LabError with the reasons."""
    try:
        return registry.parse_template(json.dumps(raw), registry.file_of(raw["id"]))
    except (registry.TemplateError, ValueError) as exc:
        raise LabError(str(exc)) from exc


# --- template -> boxes -------------------------------------------------------

def boxes_from(raw):
    """The boxes of a layout of the library or of a draft, as the lab draws them."""
    tipped = {e["id"] for e in raw["elements"] if e["type"] == "circle" and (e.get("shown_with") or "").startswith("tip")}
    boxes, words = [], {}
    for e in raw["elements"]:
        if tipped and e["type"] == "text" and re.match(r"^tip(_title)?(_\d+)?$", e.get("slot", "")):
            words.setdefault(e.get("shown_with") or "tip", []).append(e)
            continue
        f = e["frame_mm"]
        b = {"id": e["id"], "kind": "tip" if e["id"] in tipped else e["type"], "x": f["x"], "y": f["y"], "w": f["w"], "h": f["h"]}
        for field in ("slot", "style", "align", "color", "max_lines", "columns", "subheads", "size_pt", "capacity", "weight", "src",
                      "numbers", "first", "count", "valign", "default_text", "bleed_edges", "aspect_range", "font", "uppercase",
                      "subheads_upper", "lines_up", "grid", "size"):
            if field in e:
                b[field] = e[field]
        if e["type"] == "image":
            b["aspect_of"] = round(f["w"] / f["h"], 4)
        b["extra"] = {k: v for k, v in e.items() if k not in MANAGED}       # also when empty: it says the box comes from a layout
        if e["type"] in ("gradient", "barcode", "repeat"):        # the lab only moves these: everything else of theirs stays
            b["extra"] = {k: v for k, v in e.items() if k not in ("id", "type", "frame_mm")}
        boxes.append(b)
    for b in boxes:                    # a badge keeps its own words where they stood, relative to its circle
        circle = next((e for e in raw["elements"] if e["id"] == b["id"]), None)
        if b["kind"] == "tip" and circle:
            group = circle.get("shown_with") or "tip"
            b["shown_with"], b["drawn_w"] = group, b["w"]
            b["parts"] = [{k: v for k, v in e.items() if k != "overlaps"} | {"frame_mm": {
                "x": e["frame_mm"]["x"] - b["x"], "y": e["frame_mm"]["y"] - b["y"], "w": e["frame_mm"]["w"], "h": e["frame_mm"]["h"]}}
                for e in words.get(group, [])]
    return boxes


def layout_file(template_id):
    """The JSON file of a layout of the library."""
    for path in (p for pattern in registry.LAYOUTS for p in settings.TEMPLATE_LIBRARY.glob(pattern)):
        if json.loads(path.read_text("utf-8")).get("id") == template_id:
            return path
    return None


# --- preview -----------------------------------------------------------------

SAMPLE_PX = 1600            # sample photographs are kept this large: enough for a preview on screen
_samples = {}


def _sample_photos(folder):
    """{name: picture} of a folder of sample photographs, read once and made smaller."""
    if folder not in _samples:
        found = {}
        for path in sorted(folder.glob("*.jpg")):
            with Image.open(path) as image:
                image.draft("RGB", (SAMPLE_PX, SAMPLE_PX))
                picture = ImageOps.exif_transpose(image).convert("RGB")
            picture.thumbnail((SAMPLE_PX, SAMPLE_PX))
            found[path.name] = picture
        _samples[folder] = found
    return _samples[folder]


class Photos:
    def __init__(self, folder):
        self.folder, self.pictures = folder, _sample_photos(folder)

    def open(self, asset):
        return self.pictures[asset.id]


def sample_folder(look):
    """The photographs a collection's pages are previewed with: the lab's own (docs/exemple/<look>/photos, kept out of the
    repository: the owner's samples, never published), else those of its example magazine, else Wedding's."""
    if look and NAME.match(look.replace("-", "_")):
        for own in (EXAMPLES / look / "photos", SAMPLE_PHOTOS / look):
            if own.is_dir() and any(own.glob("*.jpg")):
                return own
    return SAMPLE_PHOTOS / "wedding"


def _photos_for(template, photos):
    """A sample photograph for every place, the one whose shape suits it best, none used twice while others are left."""
    sizes = {name: picture.size for name, picture in photos.pictures.items()}
    free, chosen = dict(sizes), {}
    for e in sorted(template.images, key=lambda e: -e.frame_mm.w * e.frame_mm.h):
        pool = free or sizes
        aspect = e.frame_mm.w / e.frame_mm.h
        name = min(pool, key=lambda n: abs(pool[n][0] / pool[n][1] - aspect))
        chosen[e.slot] = name
        free.pop(name, None)
    return chosen, sizes


LINE = ("The morning light comes slowly over the roofs and settles on the water, where every small wave takes a little of "
        "its colour. Nothing hurries here. The path follows the edge of the field and then turns towards the hills. ")   # as in the tests
SHORT = {"contents_title": "Contents", "kicker": "Your day", "headline": "True passion", "tip_title": "Good to know", "glance_title": "The day at a glance",
         "mark": "\u201c", "folio": "", "folio_left": "", "folio_right": ""}


TITLES = ("headline", "kicker", "glance_title")     # titles that may run to several lines: filled to the last of them
TITLE = ("We walked down the aisle to our favourite song and danced all night long under a sky full of stars, with "
         "everyone we love around us")


def _pt(value):
    """A size in points the schema allows, or None."""
    try:
        return round(min(max(float(value), 4), 200), 1) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _words(e, filler):
    slot = re.sub(r"_\d+$", "", e.slot)          # a second badge or a second title says what the first one says
    if slot in TITLES and e.max_lines > 1:
        return e.default_text or TITLE  # its own title, else ours, cut by the preview to as much as the title's lines hold
    if slot in SHORT:
        return SHORT[slot] or e.default_text
    if e.capacity:
        return (LINE * 200)[:e.capacity].rsplit(" ", 1)[0]
    found = filler.words_for(slot, "", e.subheads, getattr(e, "style", ""))
    if e.max_lines > 1:    # words to the last of its lines, as many as the lab says (a Top tip's too): cut by the preview
        found = (found + " " + LINE * 200).strip()[:6000]
    return found or (LINE * 200)[:4000]


def _cut(value, n):
    """The first n characters, back to the end of a word."""
    if n >= len(value):
        return value
    return value[:n].rsplit(" ", 1)[0].rstrip(" ,;:") if " " in value[:n] else value[:n]


def preview(spec, look=""):
    """{image: PNG as base64, findings, fits}: the page drawn by the real renderer with sample photographs and words as long as
    each place holds (or as the capacity said, marked when it does not fit)."""
    raw = template_from(spec)
    template = parsed(raw)
    photos = Photos(sample_folder(look))
    chosen, sizes = _photos_for(template, photos)
    assets = {n: Asset(n, *sizes[n], n) for n in set(chosen.values())}
    from apps.magazines import looks
    setting = Setting(spec["design"], title=(looks.looks().get(look) or {}).get("name") or "Wedding", accent=looks.accent(look or "wedding"),
                      contents=[(t, p) for t, p in zip(("The aisle", "True passion", "The ceremony", "Country charm", "The details",
                                                        "The party", "Golden hour", "The day after"), range(4, 40, 4))],
                      facts={n: Facts(*sizes[n]) for n in assets}, look=look or "wedding", masthead=looks.masthead(look or "wedding"))
    filler = Filler()
    # The captions the design adds to every photograph show only what the owner writes: none in the preview.
    # The title of the magazine and the page numbers are the library's own, as on every page.
    texts = {e.slot: _words(e, filler) for e in template.texts if not e.own_only and e.slot not in RUNNING}
    # a title of several lines is searched like running text: as many words as its lines hold, as many lines as the example's
    fixed = {e.slot for e in template.texts if (e.capacity or re.sub(r"_\d+$", "", e.slot) in SHORT)
             and not (re.sub(r"_\d+$", "", e.slot) in TITLES and e.max_lines > 1)}
    content = Content(template_id=template.id, texts={s: v for s, v in texts.items() if v},
                      photos={slot: PhotoPlacement(asset_id=name) for slot, name in chosen.items()})
    first_page = 10

    from apps.layouts.resolver import _tip
    style = registry.get_style(spec["design"])
    # a Top tip's words fill its lines at the size of the subheads: smaller would mean they were too many
    largest = {e.slot: sizes[0][1] for e in template.texts if re.match(r"^tip(_\d+)?$", e.slot) and (sizes := _tip(e, e.frame_mm, style))}

    def over(instance):
        return {e.slot for e in instance.elements if e.type == "text" and (getattr(e, "overflow", False)
                                                                          or e.slot in largest and e.size_pt < largest[e.slot] - 0.05)}

    instance = resolve(content, setting, first_page, template)
    long = over(instance) - fixed
    low, high = {s: 0 for s in long}, {s: len(texts[s]) for s in long}
    for _ in range(9):                       # as many words as each place holds, all places at once
        if not long:
            break
        trial = dict(content.texts)
        for s in long:
            trial[s] = _cut(texts[s], (low[s] + high[s] + 1) // 2)
        instance = resolve(content.model_copy(update={"texts": trial}), setting, first_page, template)
        failing = over(instance)
        for s in long:
            middle = (low[s] + high[s] + 1) // 2
            (high if s in failing else low)[s] = middle - 1 if s in failing else middle
    final = dict(content.texts)
    for s in long:
        final[s] = _cut(texts[s], low[s])
    instance = resolve(content.model_copy(update={"texts": final}), setting, first_page, template)

    pdf = render_bytes([instance], photos, assets)
    sides = [rasterise(pdf, side, 110).convert("RGB") for side in range(template.span)]
    page = Image.new("RGB", (sum(s.width for s in sides), sides[0].height), "white")
    x = 0
    for side in sides:
        page.paste(side, (x, 0))
        x += side.width
    buffer = io.BytesIO()
    page.save(buffer, "PNG", optimize=True)
    lab_ids = {b["id"] for b in spec["boxes"]}

    def owner(element_id):
        """The box of the lab an element of the page comes from (a badge's words belong to the badge)."""
        return element_id if element_id in lab_ids else element_id.rsplit("_", 1)[0] if element_id.rsplit("_", 1)[0] in lab_ids else ""

    findings = [{"code": f.code, "message": f.message, "box": owner(f.element)} for f in check(instance, assets, first_page)
                if f.code != "low_ppi"]
    from .ruled import findings as against_rules         # a collection on the magazine's rules: what the boxes do against them
    findings += [f | {"box": owner(f["box"])} for f in against_rules(spec | {"look": look})]
    # nothing drawn in the lab goes missing without a word: a box with no room left for it is named
    drawn = {owner(e.id) for e in instance.elements}
    findings += [{"code": "missing", "message": "This box is not on the page: nothing of it had room. Make it larger.", "box": i}
                 for i in sorted(lab_ids - drawn)
                 if not (next(b for b in spec["boxes"] if b["id"] == i).get("slot") in RUNNING
                         or (next(b for b in spec["boxes"] if b["id"] == i).get("extra") or {}).get("own_only"))]   # the customer's words only
    # a place where not even a word fits would never be written into: the page would go to print without it
    findings += [{"code": "no_room", "message": "Not even one word fits in this box, so we could never write there. Make it larger.",
                  "box": owner(e.id)} for e in template.texts if e.slot in long and not final.get(e.slot)]
    fits = {e.id: len(final.get(e.slot, "")) for e in template.texts if (e.slot in long or e.slot not in fixed) and not e.own_only}
    return {"image": base64.b64encode(buffer.getvalue()).decode(), "findings": findings, "fits": fits, "template": raw}


# --- saving ------------------------------------------------------------------

def save(spec):
    """Writes the draft: drafts/<name>.json in the library's format and drafts/<name>.lab.json with the lab's boxes and notes.
    The library reads only layouts/, so a draft is in no magazine until it is finished."""
    raw = template_from(spec)
    parsed(raw)
    folder = drafts_folder(spec["design"], spec.get("look", ""))
    folder.mkdir(parents=True, exist_ok=True)
    name = spec["name"]
    write_atomic(folder / f"{name}.json", (json.dumps(raw, indent=2, ensure_ascii=False) + "\n").encode())
    note = {"collection": spec.get("look", ""), "example": spec.get("example", ""), "position": spec.get("position", ""),
            "note": spec.get("note", ""), "kind": spec["kind"], "boxes": spec["boxes"]}
    write_atomic(folder / f"{name}.lab.json", (json.dumps(note, indent=2, ensure_ascii=False) + "\n").encode())
    return folder / f"{name}.json"


def drafts():
    """The drafts saved, with the collection and the example each was drawn over (from its notes), and whether its layout
    (<name>.json) is there: the list of examples ticks those already made."""
    from apps.magazines import looks
    found = []
    for path in sorted(p for home in registry.HOMES for p in settings.TEMPLATE_LIBRARY.glob(f"{home}/drafts/*.lab.json")):
        name = path.name.removesuffix(".lab.json")
        try:
            note = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            note = {}
        look = registry.look_of(path)                           # in a look's folder: its design is the look's
        design = (looks.looks().get(look) or {}).get("design", "") if look else registry.STARTER + path.parent.parent.name
        found.append({"design": design, "name": name, "collection": note.get("collection", ""),
                      "example": note.get("example", ""), "made": (path.parent / f"{name}.json").is_file()})
    return found


def open_draft(design, name):
    if design not in registry.designs() or not NAME.match(name):
        raise LabError("No such draft.")
    from apps.magazines import looks
    folders = [drafts_folder(design), *(drafts_folder(design, look) for look, page in looks.looks().items() if page.get("design") == design)]
    path = next((f / f"{name}.lab.json" for f in folders if (f / f"{name}.lab.json").exists()), None)
    if path is None:
        raise LabError("No such draft.")
    return json.loads(path.read_text("utf-8"))


# --- examples ----------------------------------------------------------------

PICTURE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}\.(jpe?g|png)$", re.I)


def example_path(look, name):
    if not NAME.match(look.replace("-", "_")) or not PICTURE.match(name):
        raise LabError("No such example.")
    path = EXAMPLES / look / name
    if not path.is_file():
        raise LabError("No such example.")
    return path


def examples():
    found = {}
    if EXAMPLES.is_dir():
        for folder in sorted(p for p in EXAMPLES.iterdir() if p.is_dir()):
            found[folder.name] = [p.name for p in sorted(folder.iterdir()) if p.is_file() and PICTURE.match(p.name)]
    return found


def keep_example(look, upload):
    """An uploaded example goes to docs/exemple/<collection>/ as <number>_<name>, the next number."""
    if not NAME.match(look.replace("-", "_")):
        raise LabError("Choose the collection first.")
    stem = re.sub(r"[^a-z0-9]+", "_", Path(upload.name).stem.lower()).strip("_")[:40] or "page"
    with Image.open(upload) as image:
        picture = ImageOps.exif_transpose(image).convert("RGB")
    folder = EXAMPLES / look
    folder.mkdir(parents=True, exist_ok=True)
    numbers = [int(m.group(1)) for p in folder.iterdir() if (m := re.match(r"^(\d+)_", p.name))]
    name = f"{max(numbers, default=0) + 1}_{stem}.png"
    picture.save(folder / name, "PNG", optimize=True)
    return name
