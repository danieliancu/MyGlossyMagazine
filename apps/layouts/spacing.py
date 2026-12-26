"""Two texts never run into each other. When a change of words brings two texts much closer than the page was designed
with, the one with less authority makes room: it moves away by just what is needed, never further than a discreet step,
and only where the page has room (its safe margin, the photograph it lies on, and every text with more authority than it,
which have already found their place). The name of the magazine has the most authority and never moves.

What cannot be settled so is named, by slot, in the page's `crowded`, for us and for the customer's list of problems.
"""
import re

from .schema import Frame

NEAR_MM = 1.5       # closer than this, two lines of different texts read as one
MOST_MM = 6.0       # a discreet step: a text that would have to move further is left where it is, and named
ACROSS_MM = 1.0     # side by side, two texts that share less than this of their width are not in each other's way
TOLERANCE = 0.05

# Who gives way to whom: the higher the number, the more a text keeps its place.
AUTHORITY = [
    (r"masthead", 100),                         # the name of the magazine
    (r"issue_label|date_label|number|folio.*|running.*|page_number.*", 90),     # the issue and the page numbers
    (r"headline", 85),
    (r"contents_title", 80),
    (r"subtitle(_\d+)?", 75),
    (r"teaser_\w+?(?<!_note)", 70),
    (r"standfirst", 65),
    (r"quote(_\d+)?", 60),
    (r"tip_title(_\d+)?", 55),
    (r"teaser_\w+_note", 52),
    (r"body(_\d+)?", 50),
    (r"tip(_\d+)?|glance(_\d+)?", 45),
    (r"caption.*", 35),
]
UNKNOWN = 40
MOST = AUTHORITY[0][1]


def authority(slot):
    """How much a text of this slot keeps its place."""
    return next((score for pattern, score in AUTHORITY if re.fullmatch(pattern, slot or "")), UNKNOWN)


def _across(a, b):
    return min(a.right, b.right) - max(a.x, b.x) > ACROSS_MM


def gap(a, b):
    """Room between two frames one above the other: negative when they overlap."""
    return max(b.y - a.bottom, a.y - b.bottom)


def _moved(frame, dy):
    return Frame(x=frame.x, y=round(frame.y + dy, 2), w=frame.w, h=frame.h)


def space(drawn, template, running=()):
    """The page's drawn elements with every text clear of the others, and the slots that could not be cleared."""
    planned = {e.id: e.frame_mm for e in template.elements}
    height, margin = template.trim_mm.height, template.safe_margin_mm
    texts = [i for i, d in enumerate(drawn) if d.type == "text" and d.text]
    order = sorted(texts, key=lambda i: -authority(drawn[i].slot))
    images = [d.frame_mm for d in drawn if d.type == "image"]
    crowded = []

    def apart(a, b):
        return b.id in a.overlaps or a.id in b.overlaps

    def wanted(a, b):
        """How much further apart these two have to be (0: they are fine as they are)."""
        if apart(a, b) or not _across(a.frame_mm, b.frame_mm):
            return 0.0
        now = gap(a.frame_mm, b.frame_mm)
        designed = gap(planned[a.id], planned[b.id]) if a.id in planned and b.id in planned else NEAR_MM
        least = min(NEAR_MM, designed)           # never wider than the designer set them, when they set them closer
        return max(least - now, 0.0) if now < least - TOLERANCE else 0.0

    def room(i, dy, settled):
        """How far of `dy` the text i can move: within the safe margin, on the photograph it lies on, and clear of the
        texts that have more authority."""
        d = drawn[i]
        f = d.frame_mm
        if d.slot in running or authority(d.slot) >= MOST:
            return 0.0
        top, bottom = margin, height - margin
        for image in images:                    # what lies on a photograph stays on it
            if image.x <= f.x + TOLERANCE and f.right <= image.right + TOLERANCE and image.y <= f.y + TOLERANCE and f.bottom <= image.bottom + TOLERANCE:
                top, bottom = max(top, image.y), min(bottom, image.bottom)
        step = max(min(dy, bottom - f.bottom), 0.0) if dy > 0 else min(max(dy, top - f.y), 0.0)
        for j in settled:                       # nor into one that has more say
            o = drawn[j]
            if j == i or apart(d, o) or not _across(f, o.frame_mm):
                continue
            if dy > 0 and o.frame_mm.y >= f.bottom - TOLERANCE:
                step = min(step, max(o.frame_mm.y - NEAR_MM - f.bottom, 0.0))
            elif dy < 0 and o.frame_mm.bottom <= f.y + TOLERANCE:
                step = max(step, min(o.frame_mm.bottom + NEAR_MM - f.y, 0.0))
        return step

    for n, i in enumerate(order):
        for j in order[:n]:                     # every text with more authority has found its place already
            need = wanted(drawn[i], drawn[j])
            if not need:
                continue
            if need > MOST_MM:
                crowded.append(drawn[i].slot)
                continue
            weak, strong = drawn[i].frame_mm, drawn[j].frame_mm
            down = weak.y + weak.h / 2 >= strong.y + strong.h / 2
            dy = need if down else -need
            step = room(i, dy, order[:n])
            drawn[i] = drawn[i].model_copy(update={"frame_mm": _moved(weak, step)})
            rest = dy - step
            if abs(rest) > TOLERANCE:           # the stronger one gives the rest, if that keeps it clear of those above it
                back = room(j, -rest, [k for k in order[:n] if authority(drawn[k].slot) > authority(drawn[j].slot)])
                if abs(back - (-rest)) <= TOLERANCE:
                    drawn[j] = drawn[j].model_copy(update={"frame_mm": _moved(strong, back)})
                else:
                    crowded.append(drawn[i].slot)
    return drawn, list(dict.fromkeys(crowded))
