"""The Art Director's fine tuning of a page, once everything is drawn. All of it is measured, nothing is asked of the AI:

- nothing important in the fold: a face in a photograph across the fold is moved out of it by the crop;
- no words over a face: a text over a face moves off it by a discreet step, or is named (`over_face`);
- captions side by side stand on one line;
- the title's colour follows the photograph, among the look's own accents;
- two open views facing each other have their horizons at one height.

A crop the owner chose is never changed. Spacing (spacing.py) runs after these, so a text moved here never runs into another.
"""
import colorsys

from apps.rendering.images import crop_box, oriented, turned_box

from .schema import Frame

FOLD_MM = 6.0       # on each side of the fold, where no face should be
FACE_STEP_MM = 12.0  # the furthest a text moves off a face: words over a quarter of one are that far in
COVERED = 0.25      # of a face (its box has a margin of safety around it): words over less of it do not hide it
NEAR_MM = 1.5
LINE_MM = 2.0       # captions closer than this to one line are set on it
HORIZON_MM = 15.0   # horizons further apart than this are two different views, left as they are
GREY = 0.15         # a photograph less saturated than this has no colour for the title to follow


def _window(e, facts):
    """(width, height, left, top, right, bottom) of the photograph as turned and the part of it in the frame, in pixels."""
    w, h = oriented(facts.width, facts.height, e.turn)
    return (w, h, *crop_box(w, h, e.frame_mm.w / e.frame_mm.h, e.crop.x, e.crop.y, e.zoom))


def _on_page(e, facts, box):
    """A box (0..1 of the photograph on disk) where it stands on the page, in mm; None when it is outside the frame."""
    x1, y1, x2, y2 = turned_box(*box, e.turn, e.mirror)
    w, h, left, top, right, bottom = _window(e, facts)
    f = e.frame_mm
    x = lambda px: f.x + (px - left) / (right - left) * f.w
    y = lambda py: f.y + (py - top) / (bottom - top) * f.h
    a, b, c, d = max(x(x1 * w), f.x), max(y(y1 * h), f.y), min(x(x2 * w), f.right), min(y(y2 * h), f.bottom)
    return Frame(x=a, y=b, w=c - a, h=d - b) if c > a and d > b else None


def _photos(drawn, setting):
    return [(i, e, setting.facts[e.asset_id]) for i, e in enumerate(drawn)
            if e.type == "image" and e.asset_id in setting.facts and e.fit == "cover"]


def faces(drawn, setting):
    """Every face on the page, in mm, with the index of its photograph."""
    found = []
    for i, e, facts in _photos(drawn, setting):
        for kind, *box in facts.keep:
            if kind == "face" and (spot := _on_page(e, facts, box)):
                found.append((i, spot))
    return found


def _anchored(e, facts, left=None, top=None):
    """The photograph with its crop moved so that the part in the frame starts at `left` / `top` (pixels)."""
    w, h, l, t, r, b = _window(e, facts)
    x = ((min(max(left, 0), w - (r - l)) + (r - l) / 2) / w) if left is not None else e.crop.x
    y = ((min(max(top, 0), h - (b - t)) + (b - t) / 2) / h) if top is not None else e.crop.y
    return e.model_copy(update={"crop": e.crop.model_copy(update={"x": round(x, 4), "y": round(y, 4)})})


def clear_fold(drawn, template, setting, own=()):
    """A face in a photograph across the fold is moved out of it, by the least the crop allows, when every face stays whole."""
    if template.kind != "spread":
        return drawn
    fold = template.trim_mm.width
    for i, e, facts in _photos(drawn, setting):
        f = e.frame_mm
        if e.slot in own or not (f.x < fold - FOLD_MM and f.right > fold + FOLD_MM):
            continue
        mine = [spot for j, spot in faces(drawn, setting) if j == i]
        caught = [s for s in mine if s.x < fold + FOLD_MM and s.right > fold - FOLD_MM]
        if not caught:
            continue
        w, h, l, t, r, b = _window(e, facts)
        per_mm = (r - l) / f.w
        tries = sorted([max(s.right for s in caught) - (fold - FOLD_MM) + 0.5, -((fold + FOLD_MM) - min(s.x for s in caught) + 0.5)], key=abs)
        for shift in tries:                     # mm the picture moves left (+) or right (-) on the page
            moved = _anchored(e, facts, left=l + shift * per_mm)
            spots = [s for j, s in faces([*drawn[:i], moved, *drawn[i + 1:]], setting) if j == i]
            whole = len(spots) == len(mine) and all(s.w > 0.9 * o.w for s, o in zip(spots, mine))
            if whole and not any(s.x < fold + FOLD_MM and s.right > fold - FOLD_MM for s in spots):
                drawn[i] = moved
                break
    return drawn


def clear_faces(drawn, setting, running=(), cover=False, page=None, ours=()):
    """Words over a face move off it, up or down, by the least step that clears it and keeps them on their photograph and
    within the page; the name of the magazine and the page numbers stay. A cover is left as it is: its words are meant to
    stand on its photograph, and the cover is chosen for a photograph calm where they stand. Returns (drawn, slots still
    over a face). `page`: (height, safe margin) of the page, which the words stay within. `ours`: captions of ours (none
    of the owner's words), which leave the page, with their shade, where no step clears the face."""
    if cover:
        return drawn, []
    spots, over, gone = faces(drawn, setting), [], set()
    for k, t in enumerate(drawn):
        if t.type != "text" or not t.text or t.slot == "masthead" or t.slot in running:
            continue
        for i, face in spots:
            f, image = t.frame_mm, drawn[i].frame_mm
            across, down = min(f.right, face.right) - max(f.x, face.x), min(f.bottom, face.bottom) - max(f.y, face.y)
            if across <= 0 or down <= 0 or across * down < COVERED * face.w * face.h:
                continue
            up, down = face.y - NEAR_MM - f.bottom, face.bottom + NEAR_MM - f.y
            top, bottom = max(image.y, page[1] if page else image.y), min(image.bottom, page[0] - page[1] if page else image.bottom)
            fits = lambda dy: abs(dy) <= FACE_STEP_MM and top - 0.1 <= f.y + dy and f.bottom + dy <= bottom + 0.1
            step = next((dy for dy in sorted((up, down), key=abs) if fits(dy)), None)
            if step is None:
                if t.slot in ours:
                    gone.add(k)
                else:
                    over.append(t.slot)
                break
            t = t.model_copy(update={"frame_mm": Frame(x=f.x, y=round(f.y + step, 2), w=f.w, h=f.h)})
            drawn[k] = t
    shades = {f"shade_{drawn[k].slot.removeprefix('caption_')}" for k in gone}
    drawn = [d for k, d in enumerate(drawn) if k not in gone and d.id not in shades]
    return drawn, list(dict.fromkeys(over))


def baselines(drawn, page=None):
    """Captions side by side, nearly on one line, are set on it: the lower one's, while that stays within the safe margin
    (`page`: its height and safe margin)."""
    captions = [i for i, d in enumerate(drawn) if d.type == "text" and d.slot.startswith("caption_") and d.text]
    for a in captions:
        for b in captions:
            fa, fb = drawn[a].frame_mm, drawn[b].frame_mm
            beside = fa.right <= fb.x + 0.5 or fb.right <= fa.x + 0.5
            room = not page or fa.bottom + (fb.y - fa.y) <= page[0] - page[1] + 0.01
            if a != b and beside and room and 0.05 < fb.y - fa.y <= LINE_MM and abs(drawn[a].size_pt - drawn[b].size_pt) < 0.6:
                drawn[a] = drawn[a].model_copy(update={"frame_mm": Frame(x=fa.x, y=fb.y, w=fa.w, h=fa.h)})
    return drawn


def _hue(colour):
    r, g, b = (int(colour.lstrip("#")[k:k + 2], 16) / 255 for k in (0, 2, 4))
    return colorsys.rgb_to_hsv(r, g, b)


def toned_titles(drawn, setting):
    """Words in the look's accent take, of its own accents, the one nearest in hue to the page's largest photograph."""
    accents = [a for a in getattr(setting, "accents", ()) if a]
    if len(accents) < 2 or not setting.tone or not setting.accent:
        return drawn
    photos = sorted(_photos(drawn, setting), key=lambda p: -p[1].frame_mm.w * p[1].frame_mm.h)
    if not photos:
        return drawn
    seen = setting.tone(photos[0][1].asset_id, (0, 0, 1, 1))
    if not seen:
        return drawn
    r, g, b = (sum(c[k] for c in seen) / len(seen) / 255 for k in range(3))
    hue, saturation, _ = colorsys.rgb_to_hsv(r, g, b)
    if saturation < GREY:
        return drawn
    near = min(accents, key=lambda a: min(abs(_hue(a)[0] - hue), 1 - abs(_hue(a)[0] - hue)))
    mine = setting.accent.lower()
    return [d.model_copy(update={"color": near}) if d.type == "text" and d.color.lower() == mine and d.slot != "masthead" else d
            for d in drawn]


def horizons(drawn, template, setting, own=()):
    """Two open views (no faces, no people to keep), one on each page of a spread, have their horizons at one height: the
    right one's crop moves, then the left one's for what it could not."""
    level = getattr(setting, "horizon", None)
    if template.kind != "spread" or not level:
        return drawn
    fold = template.trim_mm.width
    views = [(i, e, facts) for i, e, facts in _photos(drawn, setting)
             if not facts.keep and not e.turn and not e.mirror and e.frame_mm.w > e.frame_mm.h and e.slot not in own]
    left = [v for v in views if v[1].frame_mm.right <= fold + 0.5]
    right = [v for v in views if v[1].frame_mm.x >= fold - 0.5]
    if not left or not right:
        return drawn
    big = lambda vs: max(vs, key=lambda v: v[1].frame_mm.w * v[1].frame_mm.h)
    pair = []
    for i, e, facts in (big(left), big(right)):
        at = level(e.asset_id)
        if at is None:
            return drawn
        w, h, l, t, r, b = _window(e, facts)
        pair.append((i, e, facts, at * h, t, b))

    def page_y(e, line, t, b):
        return e.frame_mm.y + (line - t) / (b - t) * e.frame_mm.h

    (i, a, fa, la, ta, ba), (j, c, fc, lc, tc, bc) = pair
    gap = page_y(c, lc, tc, bc) - page_y(a, la, ta, ba)
    if abs(gap) < 0.5 or abs(gap) > HORIZON_MM:
        return drawn
    moved = _anchored(c, fc, top=tc + gap * (bc - tc) / c.frame_mm.h)     # the right one's horizon to the left one's height
    w, h, l, t, r, b = _window(moved, fc)
    rest = page_y(moved, lc, t, b) - page_y(a, la, ta, ba)
    drawn[j] = moved
    if abs(rest) >= 0.5:
        drawn[i] = _anchored(a, fa, top=ta - rest * (ba - ta) / a.frame_mm.h)
    return drawn


def varied(drawn, variation, accent, ink):
    """A page that comes again in the magazine looks otherwise (the Layout Designer's): every other time its title takes
    the other of the two colours, the accent or ink. A title on a photograph keeps the colour that reads there."""
    if variation % 2 == 0 or not accent or not ink:
        return drawn
    images = [d.frame_mm for d in drawn if d.type == "image"]
    swap = {accent.lower(): ink, ink.lower(): accent}
    out = []
    for d in drawn:
        on_photo = d.type == "text" and any(min(d.frame_mm.right, f.right) > max(d.frame_mm.x, f.x) and
                                            min(d.frame_mm.bottom, f.bottom) > max(d.frame_mm.y, f.y) for f in images)
        if d.type == "text" and d.slot == "headline" and not on_photo and d.color.lower() in swap:
            d = d.model_copy(update={"color": swap[d.color.lower()]})
        out.append(d)
    return out
