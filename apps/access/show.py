"""What the admin shows instead of raw JSON: the page of every record opens with a small dashboard.

`panels()` of a model's admin returns a list of blocks, drawn by templates/admin/show.html. Nothing is sent anywhere.
"""
import uuid

from django.contrib.admin.utils import quote
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

OK, WARN, BAD, NEW, PLAIN = "ok", "warn", "bad", "new", "plain"
STATES = {"done": (OK, "check_circle"), "failed": (BAD, "error"), "cancelled": (WARN, "cancel"),
          "running": (NEW, "autorenew"), "queued": (NEW, "schedule")}


# --- words ----------------------------------------------------------------------------------------

def link(row):
    return reverse(f"admin:{row._meta.app_label}_{row._meta.model_name}_change", args=[quote(row.pk)])


def words(name):
    """`more2_gallery` as people read it."""
    return str(name or "").replace("_", " ").replace("-", " ").strip().capitalize()


def day(moment, form="%d %b %Y, %H:%M"):
    return timezone.localtime(moment).strftime(form) if moment else ""


def span(seconds):
    seconds = max(0, round(seconds))
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{seconds // 60} min {seconds % 60} s"
    return f"{seconds // 3600} h {seconds % 3600 // 60} min"


def ago(moment):
    return f"{span((timezone.now() - moment).total_seconds())} ago"


def size(count):
    return f"{count / 1e6:.1f} MB" if count >= 1e5 else f"{count / 1e3:.0f} KB"


def chip(tone, text):
    """A small coloured label in a list."""
    return format_html('<span class="mgs-pill is-{}">{}</span>', tone, text)


def state_chip(state):
    return chip(STATES.get(state, (PLAIN,))[0], words(state))


def thumb(src):
    return format_html('<img class="mgs-thumb" src="{}" alt="" loading="lazy">', src)


# --- the blocks -----------------------------------------------------------------------------------

def pill(tone, text, icon=""):
    return {"tone": tone, "text": text, "icon": icon}


def state_pill(state):
    tone, icon = STATES.get(state, (PLAIN, ""))
    return pill(tone, words(state), icon)


def head(title, sub="", state=None, image=None, href=None):
    return {"type": "head", "title": title, "sub": sub, "pill": state, "image": image, "href": href}


def tile(title, value, icon, note="", href=None, alert=False, unit=""):
    return {"title": title, "value": value, "icon": icon, "note": note, "href": href, "alert": alert, "unit": unit}


def tiles(*rows):
    return {"type": "tiles", "rows": [r for r in rows if r]}


def note(tone, title, text):
    return {"type": "note", "tone": tone, "title": title, "text": text, "icon": {WARN: "warning", BAD: "error"}.get(tone, "info")}


def parts(title, rows, empty):
    """One bar split in parts. rows: [(label, count, tone)]."""
    return {"type": "parts", "title": title, "total": sum(n for _, n, _ in rows), "empty": empty,
            "rows": [{"label": label, "count": n, "tone": tone} for label, n, tone in rows]}


def scores(title, rows):
    """Marks out of ten. rows: [(label, value)]."""
    return {"type": "scores", "title": title, "rows": [
        {"label": label, "value": f"{value:g}", "pct": round(min(max(value, 0), 10) * 10)} for label, value in rows if value is not None]}


def facts(title, *rows, left=False):
    """rows: (label, value) or (label, value, address). What is empty is left out. `left`: the values in a column of
    their own, aligned left, for longer explanations."""
    return {"type": "facts", "title": title, "left": left, "rows": [
        {"label": r[0], "value": r[1], "href": r[2] if len(r) > 2 else None} for r in rows if r and r[1] not in (None, "")]}


def chips(title, values, empty):
    return {"type": "chips", "title": title, "values": values, "empty": empty}


def texts(title, rows, empty="None."):
    """rows: [(label, words)]"""
    return {"type": "texts", "title": title, "rows": [{"label": a, "text": b} for a, b in rows if b], "wide": True, "empty": empty}


def cell(value, small="", href=None):
    return {"value": value, "small": small, "href": href}


def table(title, columns, rows, empty):
    """Like the tables of the first page. columns: names, with # before those that hold numbers; rows: lists of cell().
    "more" may be added: {"href", "text"}, the way to all of them."""
    number = [c.startswith("#") for c in columns]
    return {"type": "table", "title": title, "wide": True, "empty": empty, "columns": [{"name": c.lstrip("#"), "num": n} for c, n in zip(columns, number)],
            "rows": [[c | {"num": n, "name": name.lstrip("#")} for c, n, name in zip(row, number, columns)] for row in rows]}


def tabs(title, rows):
    """Ways to see less of the page. rows: (name, how many or None, address, whether it is chosen)"""
    return {"type": "tabs", "title": title, "rows": [{"name": a, "count": b, "href": c, "on": d} for a, b, c, d in rows]}


def beside(left, right, broad=False, even=False):
    """Two columns on a wide window: what one looks at, and what there is to know about it. Broad: more room for the first; even: as much for both."""
    return {"type": "beside", "left": [p for p in left if p], "right": [p for p in right if p], "broad": broad, "even": even}


def colour(value):
    return format_html('<span class="mgs-colour" style="background:{}"></span>{}', value, value) if value else ""


def pictures(title, rows, sub="", large=False, lines=False):
    """rows: [{"src", "src2", "title", "text", "small", "href", "span"}], all but the title optional.
    Lines: a small picture with its words beside it."""
    return {"type": "pictures", "title": title, "rows": rows, "sub": sub, "wide": True, "large": large, "lines": lines}


def marked(title, src, rows):
    """A photograph with what was found in it. rows: [{"kind": "box" or "focus", "label", "style"}]"""
    return {"type": "marked", "title": title, "src": src, "rows": rows, "wide": True}


# --- photographs and pages ------------------------------------------------------------------------

def picture(photo, large=False):
    return reverse("admin:library_photo_picture", args=[photo.pk]) + ("?size=large" if large else "")


def page_picture(unit, half=0, small=False):
    return reverse("admin:magazines_unit_picture", args=[unit.pk, half]) + ("?size=small" if small else "")


def photos_by_id(ids):
    from apps.library.models import Photo

    good = set()
    for pk in ids:
        try:
            good.add(uuid.UUID(str(pk)))
        except ValueError:
            pass
    return {str(p.pk): p for p in Photo.objects.filter(pk__in=good)}


def framed(pk, row, found):
    """One photograph with what was decided for it: its words and its frame."""
    photo, said = found.get(str(pk)), []
    if row.get("zoom"):
        said.append(f"Zoom {row['zoom']:g}×")
    if row.get("crop"):
        said.append(f"Centred {row['crop']['x']:.0%} across, {row['crop']['y']:.0%} down")
    return {"src": picture(photo) if photo else None, "href": link(photo) if photo else None, "small": " · ".join(said),
            "title": photo.name if photo else "Photo no longer here", "text": row.get("caption") or row.get("text") or ""}


def seen_part(photo, drawn):
    """The part of a photograph that shows in the place it stands in, as a box over the whole picture."""
    from apps.rendering.images import crop_box

    f, at = drawn["frame_mm"], drawn.get("crop") or {}
    if not photo or drawn.get("fit") == "contain" or min(photo.width, photo.height, f["w"], f["h"]) <= 0:
        return ""
    left, top, right, bottom = crop_box(photo.width, photo.height, f["w"] / f["h"], at.get("x", .5), at.get("y", .5), drawn.get("zoom", 1))
    return (f"left:{left / photo.width:.2%};top:{top / photo.height:.2%};"
            f"width:{(right - left) / photo.width:.2%};height:{(bottom - top) / photo.height:.2%}")


def changes(edits, design, places, cover=None):
    """Everything the customer changed: a line for every photograph, with all that was decided for it, and one for every text.
    places: the pages, [{"role", "label", "href", "instance"}]."""
    texts, photos, pins, cover = edits.get("texts", []), edits.get("photos", {}), edits.get("pins", []), str(cover or "")
    found = photos_by_id([*photos, *(p["asset"] for p in pins), cover])
    slot = lambda name: {"hero": "Main photo", "photo": "Photo"}.get(name) or (f"Place {name.upper()}" if len(name) == 1 else words(name))
    elsewhere = lambda row: f"In the design {words(row['design'])}" if row.get("design") not in (None, design) else ""
    stands, lines = {}, []
    for number, place in enumerate(places):
        for e in place["instance"].get("elements", []):
            if e["type"] == "image" and e.get("asset_id"):
                stands.setdefault(str(e["asset_id"]), []).append((number, place, e))
    for pk in dict.fromkeys([*([cover] if cover else []), *photos, *(str(p["asset"]) for p in pins)]):
        row, photo, at = photos.get(pk, {}), found.get(pk), stands.get(pk, [])
        crop, moved = row.get("crop"), bool(row.get("crop") or row.get("zoom"))
        lines.append({
            "src": picture(photo) if photo else None, "href": link(photo) if photo else None, "name": photo.name if photo else "Photo no longer here",
            "cover": pk == cover, "pages": list({p["label"]: p for _, p, _ in at}.values()),
            "box": seen_part(photo, at[0][2]) if moved and at else "", "moved": moved, "zoom": f"{row['zoom']:g}×" if row.get("zoom") else "",
            "centre": f"{crop['x']:.0%} across, {crop['y']:.0%} down" if crop else "",
            "pins": [{"where": f"{words(p['role'])} · {slot(p['slot'])}", "note": elsewhere(p)} for p in pins if str(p["asset"]) == pk],
            "caption": row.get("caption") or row.get("text") or "", "first": at[0][0] if at else len(places)})
    lines.sort(key=lambda r: (not r["cover"], r["first"]))
    order = {p["role"]: n for n, p in reversed(list(enumerate(places)))}
    said = sorted(({"place": next((p for p in places if p["role"] == t["role"]), None) if not elsewhere(t) else None, "role": words(t["role"]),
                    "slot": words(t["slot"]), "text": t["value"], "note": elsewhere(t), "first": order.get(t["role"], len(places))} for t in texts),
                  key=lambda r: r["first"])
    return {"type": "changes", "texts": said, "photos": lines, "counts": [
        ("Texts changed", len(texts), "edit_note"), ("Photos reframed", sum(r["moved"] for r in lines), "crop"),
        ("Photos placed by hand", len(pins), "pan_tool"), ("Photo captions", sum(bool(r["caption"]) for r in lines), "subtitles")]}


def sketches(units):
    """The pages of an earlier version, drawn from their measures: photographs where they stood, words as lines."""
    found = photos_by_id(e["asset_id"] for u in units for e in u["instance"].get("elements", []) if e.get("asset_id"))
    rows = []
    for u in units:
        drawn, across, first = u["instance"], u.get("span", 1), u["first_page"]
        w, h, shapes = drawn["trim_mm"]["width"] * across, drawn["trim_mm"]["height"], []
        for e in drawn.get("elements", []):
            if e["type"] not in ("image", "text", "contents"):
                continue
            f = e["frame_mm"]
            shape = {"kind": e["type"], "style": f"left:{f['x'] / w:.2%};top:{f['y'] / h:.2%};width:{f['w'] / w:.2%};height:{f['h'] / h:.2%}"}
            if photo := found.get(str(e.get("asset_id"))):
                crop = e.get("crop") or {}
                shape |= {"src": picture(photo), "at": f"{crop.get('x', .5):.0%} {crop.get('y', .5):.0%}"}
            shapes.append(shape)
        rows.append({"shapes": shapes, "ratio": f"{w:g} / {h:g}", "span": across > 1, "background": drawn.get("background", "#ffffff"),
                     "label": f"Pages {first}–{first + across - 1}" if across > 1 else f"Page {first}", "role": words(u["content"].get("role"))})
    return {"type": "sketches", "title": "Pages in this version", "rows": rows, "wide": True}


# --- for the admin classes ------------------------------------------------------------------------

class Shown:
    """The dashboard first, the record's own fields after it."""
    change_form_outer_before_template = "admin/show.html"

    def panels(self, row):
        return []

    def get_changelist(self, request, **kwargs):
        """A list reads neither the large fields of its magazines nor `list_defer`, the large ones of its own rows."""
        large = list(getattr(self, "list_defer", ()))
        for path, model in [("", self.model)] + [(f, self.model._meta.get_field(f).related_model) for f in self.list_select_related or ()]:
            if model._meta.label == "magazines.Issue":
                large += [f"{path}__{name}" if path else name for name in model.LARGE]

        class Light(super().get_changelist(request, **kwargs)):
            def get_queryset(self, *args, **kw):
                return super().get_queryset(*args, **kw).defer(*large)
        return Light

    def shown_panels(self, request, row):
        return self.panels(row)

    def panel_context(self, request, row):
        return {}

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        row = self.get_object(request, object_id) if object_id else None
        if row is not None and self.has_view_permission(request, row):
            extra_context = (extra_context or {}) | {"panels": [p for p in self.shown_panels(request, row) if p]} | self.panel_context(request, row)
        return super().changeform_view(request, object_id, form_url, extra_context)


class OnlyShown(Shown):
    """Records the site writes for itself: to look at and to delete, not to fill in."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
