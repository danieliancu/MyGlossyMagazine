"""Puts a look's layouts on the columns of the type area (editorial_templates/rules.json): every photograph, title, standfirst,
running text and rule gets a `grid` (its first and last column, and the sides that run out to the trim or the fold), and its
frame follows. The places stay as near as they can to where they were, nothing comes to stand on what it stood clear of, a
photograph that reaches the top stands on the type area's top, and a narrower text holds as much less. A badge, an
accessory and the words in them stay free. The cover and the contents keep their own ways.

    python tools/grid_layouts.py wedding [--dry]
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402

from apps.layouts import rules  # noqa: E402
from apps.layouts.schema import Template  # noqa: E402

KEEP = 8            # candidate places tried for each element
NODES = 400_000     # the search stops looking for better past this


def _meet(a, b, by=0.01):
    return a[0] < b[0] + b[2] - by and b[0] < a[0] + a[2] - by and a[1] < b[1] + b[3] - by and b[1] < a[1] + a[3] - by


def _frame(e):
    f = e["frame_mm"]
    return (f["x"], f["y"], f["w"], f["h"])


def snappable(e, template):
    if e["type"] in ("image", "rule"):
        return True
    if e["type"] == "text":
        element = next(x for x in template.elements if x.id == e["id"])
        return rules.role_of(element) in ("text_serif", "title_serif", "subtitle")
    return False


def candidates(e, r, span, top):
    """[(cost, x, w, cols, edges)] of the places on the columns nearest to where the element stands."""
    x0, y0, w0, h0 = _frame(e)
    W, n = r.trim_mm.width, len(r.column_edges(span))
    text = e["type"] in ("text", "rule")
    across = x0 < W - 1 and x0 + w0 > W + 1
    found = {}
    for a in range(1, n + 1):
        for b in range(a, n + 1):
            if text and (a - 1) // r.columns.count != (b - 1) // r.columns.count:
                continue
            for edges in ([()] if text else [(), ("left",), ("right",), ("left", "right")]):
                x, w = rules.grid_x(r, span, (a, b), edges)
                same = found.get((x, round(w, 3)))
                if same and (same[3][1] - same[3][0], -len(same[4])) >= (b - a, -len(edges)):
                    continue            # the same place: named by the columns it covers, with as few edges as it needs
                cost = abs(x - x0) + abs(x + w - x0 - w0)
                if text:
                    cost += 0.5 * max(0, w0 - w)               # a narrower text holds less
                elif across != (x < W - 1 and x + w > W + 1):
                    cost += 60                                  # a photograph across the fold stays across it, and no other
                found[(x, round(w, 3))] = (cost, x, w, (a, b), list(edges))
    return sorted(found.values())[:KEEP]


def vertical(e, r):
    """(y, h) of a photograph: on the type area's top when it reaches up to it, its foot where it was."""
    x, y, w, h = _frame(e)
    top, near, tol = r.type_area.top_mm, r.photos.top_to_type_area_within_mm, r.photos.tolerance_mm
    if e["type"] == "image" and tol < y < top + near and abs(y - top) > 0.01:
        return top, h + y - top
    return y, h


def place(raw, template, r):
    span = 2 if raw["kind"] == "spread" else 1
    elements = raw["elements"]
    movers = [e for e in elements if snappable(e, template)]
    declared = {(e["id"], o) for e in elements for o in e.get("overlaps", [])}
    apart = lambda a, b: (a, b) not in declared and (b, a) not in declared
    ys = {e["id"]: vertical(e, r) for e in movers}
    options = {e["id"]: candidates(e, r, span, r.type_area.top_mm) for e in movers}
    fixed = [e for e in elements if not snappable(e, template) and e["type"] in ("text", "circle", "art", "image")]
    order = sorted(movers, key=lambda e: -e["frame_mm"]["w"] * e["frame_mm"]["h"])
    best, nodes = [None, float("inf")], [0]

    def ok(e, rect, chosen):
        for other_id, other in chosen.items():
            o = next(x for x in elements if x["id"] == other_id)
            if apart(e["id"], other_id) and not _meet(_frame(e), _frame(o), 0.5) and _meet(rect, other, 0.01):
                return False
        for o in fixed:
            if apart(e["id"], o["id"]) and not _meet(_frame(e), _frame(o), 0.5) and _meet(rect, _frame(o), 0.01):
                return False
        return True

    def search(k, chosen, picks, cost):
        nodes[0] += 1
        if cost >= best[1] or nodes[0] > NODES:
            return
        if k == len(order):
            best[:] = [dict(picks), cost]
            return
        e = order[k]
        y, h = ys[e["id"]]
        for option in options[e["id"]]:
            c, x, w = option[:3]
            rect = (x, y, w, h)
            if ok(e, rect, chosen):
                chosen[e["id"]], picks[e["id"]] = rect, option
                search(k + 1, chosen, picks, cost + c)
                del chosen[e["id"]], picks[e["id"]]

    search(0, {}, {}, 0)
    if best[0] is None:
        raise SystemExit(f"{raw['id']}: no arrangement on the columns keeps its places apart")
    picks = best[0]
    moved = {}
    for e in elements:
        if e["id"] not in picks:
            continue
        _, x, w, cols, edges = picks[e["id"]]
        x0, y0, w0, h0 = _frame(e)
        y, h = ys[e["id"]]
        moved[e["id"]] = ((x0, y0, w0, h0), (x, y, w, h))
        e["frame_mm"] = {"x": round(x, 3), "y": round(y, 3), "w": round(w, 3), "h": round(h, 3)}
        e["grid"] = {"cols": list(cols), **({"edges": edges} if edges else {})}
        if e["type"] == "image" and "aspect_range" in e:
            scale = (w / h) / (w0 / h0)
            low, high = e["aspect_range"]
            e["aspect_range"] = [round(max(0.2, low * scale), 2), round(min(5, high * scale), 2)]
        if e["type"] == "text" and e.get("style") == "standfirst" and e.get("color") == "accent":
            e["color"] = "muted"        # the accent is for titles, crossheads and drop caps only
        if e["type"] == "text":
            spanned = cols[1] - cols[0] + 1
            # running text runs in the grid's own columns, one text column a column; a title or a standfirst across them
            if e.get("style") == "body" and spanned > 1:
                e["columns"], e["column_gap_mm"] = spanned, r.columns.gutter_mm
            elif e.get("columns", 1) > 1:
                e.pop("columns")
                e.pop("column_gap_mm", None)
            if e.get("capacity") and w < w0 - 0.5:
                e["capacity"] = max(1, int(e["capacity"] * w / w0 * 0.95))
    for e in elements:             # a shade or a panel on a photograph goes with it
        if e["type"] in ("gradient", "rect") and e["id"] not in moved:
            x0, y0, w0, h0 = _frame(e)
            for (ox, oy, ow, oh), (x, y, w, h) in moved.values():
                if abs(x0 - ox) < 0.6 and abs(x0 + w0 - ox - ow) < 0.6 and oy - 0.6 <= y0 and y0 + h0 <= oy + oh + 0.6:
                    top = y if abs(y0 - oy) < 0.6 else y0
                    e["frame_mm"] = {"x": round(x, 3), "y": round(top, 3), "w": round(w, 3), "h": round(y0 + h0 - top, 3)}
                    break
    return best[1]


PROSE = ("The morning light comes slowly over the roofs and settles on the water, where every small wave takes a little of "
         "its colour. Nothing hurries here. The path follows the edge of the field and then turns towards the hills. ") * 60


def overflowing(raw, look):
    """The slots of a layout that do not hold their capacity of ordinary English, on a left and a right page, with and
    without the look (as tests/test_layout.py fills them)."""
    from apps.layouts import registry
    from apps.layouts.resolver import Setting, resolve
    from apps.layouts.schema import Content, PhotoPlacement
    from apps.magazines import looks
    t = registry.parse_template(json.dumps(raw))
    texts = {e.slot: PROSE[:e.capacity].strip() for e in t.texts if e.capacity}
    content = Content(template_id=t.id, photos={e.slot: PhotoPlacement(asset_id="a") for e in t.images}, texts=texts)
    found = set()
    for page in (4, 5):
        for kept in ("", look):
            setting = Setting(raw["id"].split("_")[0] + "_" + raw["id"].split("_")[1], title="Țărm",
                              contents=[("First", 4, ""), ("Second", 8, "")], look=kept, masthead=looks.masthead(kept))
            found |= {e.slot for e in resolve(content, setting, page, t).elements if e.type == "text" and e.overflow}
    return found


def held(raw, look):
    """Each capacity made as much smaller as its place needs to hold it."""
    for _ in range(40):
        over = overflowing(raw, look)
        if not over:
            return
        for e in raw["elements"]:
            if e.get("slot") in over and e.get("capacity"):
                e["capacity"] = max(1, int(e["capacity"] * 0.95))
    raise SystemExit(f"{raw['id']}: a text still does not hold its capacity")


def main(look, dry=False):
    r = rules.rules()
    folder = settings.TEMPLATE_LIBRARY / "looks" / look / "layouts"
    for path in sorted(folder.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        template = Template.model_validate(raw)
        if template.kind == "cover" or any(e.type == "contents" for e in template.elements):
            continue
        cost = place(raw, template, r)
        Template.model_validate(raw)
        held(raw, look)
        print(f"{path.stem}: moved {cost:.1f} mm in all")
        if not dry:
            with path.open("w", encoding="utf-8", newline="\r\n") as handle:     # as the files were written
                handle.write(json.dumps(raw, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else "wedding", "--dry" in sys.argv)
