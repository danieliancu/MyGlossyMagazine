"""Turns analysed photographs into a complete magazine.

The design offers pages, the product offers page counts, the photographs decide which of both are used. Only saved
facts are read here: composing again, or in another design, never asks the AI for anything.
"""
import hashlib
import random
import re
from dataclasses import dataclass
from functools import lru_cache
from heapq import heappop, heappush
from itertools import product
from types import SimpleNamespace

import numpy as np
from django.conf import settings
from PIL import Image

from apps.layouts import registry
from apps.layouts.resolver import Facts, Setting, bled, resolve
from apps.layouts.schema import Anchor, Content, PhotoPlacement
from apps.library.importer import derived_path
from apps.rendering.images import best_anchor, crop_box, cut_away, effective_ppi, load_assets, oriented
from apps.rendering.preflight import contrast_findings
from apps.rendering.text import split_to_fit

from . import grouping, photo_editor, state
from .brief import facts
from .languages import dated, get_language
from . import looks
from .placeholder import QUOTES, Filler

COVER_NAMES = ("coperta", "cover")
COVER_CANDIDATES = 40
CALMER = 0.15            # how much calmer another arrangement of a look's cover must be to replace the first
UNREST_LIMIT = 0.75      # above this, words on the photograph would cross a face or an edge
ORDER_WEIGHT = 0.045     # cost of moving a photograph one place away from its turn
GAZE = 0.8               # a person looking out of the spread, off its outer edge (the Art Director's)
ALIKE_BITS = 12          # of 64: two photographs this alike never share a spread (the Art Director's)
RHYTHM = 0.5             # photographs a look's page may differ by, so that two pages in a row do not take as many
TURNS = 2.5              # photographs a look's spread may differ by, so that two spreads of one weight (kind_of) do not
                         # follow each other while the dealing goes on (the Layout Designer's and the Art Director's)
STEPS = (1, 2, 4, 6)     # photographs where a spread's weight steps up: one photograph, a few, some, many
FULL = 6                 # a page of this many photographs or more suits a busy turn just as well: one of seven or eight was never the nearest
REUSE = 0.8              # photographs a page's turn is worth: one that suits the average may come again before all have come
SPREAD_AVERAGE = 3.5     # photographs a look's spread takes on average at least, when generous and busy spreads take turns
DENSE_AVERAGE = 5        # the same, when too few photographs are large enough to fill a page on their own
SINGLE_TIMES = 2         # a layout that alone takes its number may come this often; more, and the magazine grows
HIDDEN = 3               # cost of a face under a solid panel: another photograph goes there while there is one
SOFT = 50                # cost of printing below PPI_SERIOUS: more than everything else together
OTHER_SHARES = 1500      # how many other ways of sharing the photographs out are looked at when some would print too soft
AUTOMATIC = {"folio", "folio_left", "folio_right", "running_title", "running_head", "running_head_right"}


class ComposeError(Exception):
    """The magazine cannot be made; the message says what is missing."""


@dataclass(frozen=True)
class Pic:
    id: str
    width: int
    height: int
    name: str
    focus: tuple = (0.5, 0.45)
    sharpness: float = 100
    sha: str = ""
    taken: float | None = None       # moment of capture, only when the camera recorded it
    dhash: str = ""
    keep: tuple = ()
    relevance: float | None = None   # None: not analysed by the AI
    cover_score: float | None = None
    setting: str = ""
    tags: tuple = ()
    caption: str = ""
    description: str = ""
    details: tuple = ()             # up to four concrete details from the analysis (colour, texture, light, gesture, object)
    facing: str = "none"            # where the main person looks, as seen in the picture: left, right or none

    @property
    def aspect(self):
        return self.width / self.height

    @property
    def facts(self):
        return Facts(self.width, self.height, self.focus, self.keep)


@dataclass
class Page:
    first_page: int
    span: int
    content: Content


def pics_from(photos, reports=None):
    """Photographs with everything known about them, by file name. Identical files count once."""
    reports, unique = reports or {}, {}
    for p in sorted(photos, key=lambda p: (p.name.lower(), p.rel_path)):
        if p.sha256 in unique:
            continue
        ai = reports.get(p.sha256) or {}
        margin = 25         # the boxes are estimates, so a little room is kept around them
        keep = tuple((z["kind"], max(z["x1"] - margin, 0) / 1000, max(z["y1"] - margin, 0) / 1000,
                      min(z["x2"] + margin, 1000) / 1000, min(z["y2"] + margin, 1000) / 1000) for z in ai.get("protect", []))
        focus = (ai["focus"]["x"] / 1000, ai["focus"]["y"] / 1000) if ai.get("focus") else (p.focus_x, p.focus_y)
        unique[p.sha256] = Pic(
            str(p.pk), p.width, p.height, p.name, focus, p.sharpness, p.sha256,
            p.captured_at.timestamp() if p.captured_at else None, p.dhash, keep, ai.get("relevance"),
            ai.get("cover_score"), ai.get("setting", "").lower(), tuple(ai.get("tags", ())), ai.get("caption", ""),
            ai.get("description", ""), tuple(ai.get("details", ())), ai.get("facing", "none") or "none")
    return list(unique.values())


# --- how many pages, and how many photographs on each ----------------------------

WORDY, TOLD_BY_ONE = 1, 900     # a page with more characters of article for each photograph than one of them can tell without repeating
#                      itself (Maria, pages 4-5: two photographs, 3,200 characters) stands so many photographs farther away, for each time more, and never
#                      more than half a one: every page of a look still comes in some magazine
LITTLE_TOLD = 300  # characters the owner gave about the photographs of a page: under it, a long article could only repeat itself
THEMED = 1.5        # photographs a look's page may differ from the average by, to be dealt because the photographs show its subject
FIXED = ("cover", "plate", "letter", "back")       # where a look's magazine keeps the design's places: its big photograph, its contents


def wordiness(template):
    """How much more article a page asks for than its photographs can tell: 0, or the part over TOLD_BY_ONE for each."""
    room = sum(e.capacity or 0 for e in template.texts if e.style == "body")
    return max(room / max(template.photo_slots, 1) / TOLD_BY_ONE - 1, 0)


def for_look(design, look, seed="", strict=False, limit=None, target=None, standing=None):
    """The design as this look's magazine sees it: the layouts another look keeps for itself are gone, and where the look has
    layouts of its own they come first and one of them sets the number of photographs preferred there. Which one, the
    `seed` (the magazine) decides, so that not every such magazine has the same pages. `strict`: past the cover, the big
    photograph and the contents, every place is one of the look's own layouts of its size, dealt out so that they follow one
    another before any comes again, never the design's; two single pages facing each other are one of its spreads. `limit`: only
    so many places, the first ones, get the look's layouts; the others are the design's, as in any magazine. `target`: the
    photographs a place of the look takes on average in this magazine; each is dealt the page nearest to what keeps the
    magazine at that average, so that a magazine of many photographs is not dealt pages of one and then the same larger page
    many times over. `standing`: the Photo Editor's order of the look's pages (photo_editor.standing): a page whose subject
    the photographs show comes before the others, one whose subject none shows after them."""
    rank = lambda i: (standing or {}).get(i, 1)
    themed = looks.only_with_subject(look)      # a page drawn for one subject (a violin) only where a photograph shows it
    mine = [i for i in looks.own_layouts(look) if i not in themed or rank(i) == 0]
    kept = looks.kept_layouts()
    if not kept:
        return design
    get = registry.get_template
    pick_of = lambda texted, role: texted[int(hashlib.sha256(f"{seed}|{role}".encode()).hexdigest(), 16) % len(texted)]

    def adapted(position):
        own = [i for i in mine if i in position.layouts]
        others = [i for i in position.layouts if i not in kept]
        if not own:
            return position.model_copy(update={"layouts": others or position.layouts})
        texted = [i for i in own if get(i).needs] or own        # the version without text only stands in
        pick = pick_of(texted, position.role)
        most = get(pick).photo_slots      # more photographs: one of its own larger pages, or elsewhere
        others = [i for i in others if get(i).photo_slots <= most]
        return position.model_copy(update={"layouts": own + others, "photos": get(pick).photo_slots})

    if not strict or not mine:
        return design.model_copy(update={"front": [adapted(p) for p in design.front], "back": [adapted(p) for p in design.back],
                                         "modules": [[adapted(p) for p in module] for module in design.modules]})

    placed = {i for p in design.front + design.back + sum(design.modules, []) for i in p.layouts}
    held = {i for p in design.front + design.back if p.role in FIXED for i in p.layouts}    # the contents stays on its page
    free = [i for i in mine if i in placed and i not in held]
    dealt = {}                                              # span -> the look's layouts with text, in this magazine's order
    given = [0]                                             # places given one of the look's layouts so far
    last = [None]                                           # the photographs of the page dealt before
    spent = [0]                                             # the photographs of the pages dealt to them

    def deal(span):
        if span not in dealt:
            texted = [i for i in free if get(i).span == span and not i.endswith("_v")]     # a page without words stands in
            texted.sort(key=lambda i: (rank(i), hashlib.sha256(f"{seed}|{i}".encode()).hexdigest()))
            dealt[span] = [texted, set(), []]      # the order, those already dealt in this round, and every one dealt
        return dealt[span]

    def strict_(position):
        if position.role in FIXED:
            own = [i for i in mine if i in position.layouts]
            if any(not get(i).needs for i in own):      # the look's contents and its back, always: never the design's
                return position.model_copy(update={"layouts": own, "photos": get(own[0]).photo_slots})
            return adapted(position)
        span = get(position.layouts[0]).span
        queue = deal(span)
        if not queue[0]:
            return adapted(position)
        if limit is not None and given[0] >= limit:
            return position.model_copy(update={"layouts": [i for i in position.layouts if i not in kept] or position.layouts})
        given[0] += 1
        fresh = [i for i in queue[0] if i not in queue[1]]
        if not fresh:                                       # all dealt: they come round again, the latest ones last
            queue[1].clear()
            recent = queue[2][-max(len(queue[0]) // 2, 1):]
            fresh = [i for i in queue[0] if i not in recent] or list(queue[0])
        want = target * given[0] - spent[0] if target else None      # what keeps the places so far at the average
        if target:
            # with an average, a page that suits it may come again (REUSE for each time it came) rather than one of eight
            # photographs dealt to a magazine of few only because its turn had come; never the one just dealt
            pick = min((i for i in queue[0] if not queue[2] or i != queue[2][-1]) or queue[0], key=lambda i: (
                abs(min(get(i).photo_slots, FULL) - want) + THEMED * (rank(i) - 1) + REUSE * queue[2].count(i) + WORDY * min(wordiness(get(i)), .5)
                + TURNS * (last[0] is not None and kind_of(get(i).photo_slots) == kind_of(last[0])),
                queue[0].index(i)))
        else:
            pick = fresh[0]
        last[0] = get(pick).photo_slots                     # busy and airy pages take turns (the Art Director's)
        queue[1].add(pick)
        queue[2].append(pick)
        spent[0] += get(pick).photo_slots
        own = [pick] + [i for i in free if get(i).span == span and i != pick and i not in queue[0]] \
            + [i for i in queue[0] if i != pick]           # its version without words, then the others of its size
        # only the look's own: once all have been used they come round again, never the design's older pages
        return position.model_copy(update={"layouts": own, "photos": get(pick).photo_slots})

    def paired(positions, first_page):
        """Two single pages facing each other that are not the fixed ones (the quotation and the last pages) are one of the
        look's spreads: the design's single pages are older ones, not the look's."""
        out, page = [], first_page
        for p in positions:
            single = lambda q: q.role not in FIXED and get(q.layouts[0]).span == 1
            if out and single(p) and single(out[-1]) and (page - 1) % 2 == 0 and deal(2)[0]:
                out[-1] = p.model_copy(update={"layouts": [i for i in free if get(i).span == 2]})
            else:
                out.append(p)
            page += get(p.layouts[0]).span
        return out

    front_pages = sum(get(p.layouts[0]).span for p in design.front)
    return design.model_copy(update={"front": [strict_(p) for p in design.front],
                                     "back": [strict_(p) for p in paired(design.back, 1 + front_pages)],
                                     "modules": [[strict_(p) for p in module] for module in design.modules]})


def kind_of(photos):
    """A spread's weight in the magazine's rhythm: one photograph, a few (two or three), some (four or five) or many (six
    or more). Two spreads side by side of one weight are what the reader sees as the same spread again."""
    return ("one", "few", "some", "many")[sum(photos >= s for s in STEPS) - 1] if photos >= 1 else "none"


def firmness(position):
    """How much a position holds on to the number of photographs it prefers: a look's own pages (Wedding's spreads) are why
    the magazine was chosen, so the other pages give up photographs first."""
    if not (position.layouts and position.layouts[0] in looks.kept_layouts()):
        return 1
    # a look's own fixed page (Wedding's "Thank you" back) keeps its photograph before any other page does: without it the
    # design's older page stands there (Our Wedding, Nunta de vis)
    return HELD if position.role in FIXED else 8


HELD = 60          # firmness of a look's own fixed page


def counts(position):
    return sorted({registry.get_template(i).photo_slots for i in position.layouts})


def running_order(design, modules):
    """[(role, position)] for a magazine with this many added groups of four pages."""
    rows = [(p.role, p) for p in design.front]
    for n in range(modules):
        rows += [(f"more{n + 1}_{p.role}", p) for p in design.modules[n % len(design.modules)]]
    return rows + [(p.role, p) for p in design.back]


TURN = 14          # the Layout Designer's: two spreads of the look side by side of one weight (kind_of) cost more than a page
                   # of the look giving up one photograph: one photograph, a few, some and many take turns where they allow
REPEAT = 10        # the Layout Designer's: two pages side by side that could only be the same layout cost more than a page
                   # of the look giving up one photograph (firmness 8)


def single(position, n):
    """Whether this position has only one page (with or without words) for `n` photographs."""
    return _single(tuple(position.layouts), n)


@lru_cache(maxsize=4096)
def _single(layouts, n):
    return len({re.sub(r"_v$", "", i) for i in layouts if registry.get_template(i).photo_slots == n}) <= 1


TELLS = 16         # the same, for a number whose pages all ask its photographs for an article longer than they can tell (wordiness)


@lru_cache(maxsize=4096)
def _stretched(layouts, n):
    """The least wordiness among the pages with an article that take `n` photographs."""
    return min((wordiness(t) for t in map(registry.get_template, layouts) if t.photo_slots == n and any(e.style == "body" for e in t.texts)), default=0)


def share_out(positions, total):
    """Photographs per position adding up to `total`, as close as possible to what the designer prefers, and never two
    pages side by side that could only be the same layout while other numbers do as well, and the look's spreads busy and
    generous in turns (the Photo Editor and the Layout Designer decide it together)."""
    best = {(0, None): (0, [])}
    look = None                                     # whether the position before was one of the look's
    for position in positions:
        options, step = counts(position), {}
        home, firm = options.index(position.photos), firmness(position)
        mine = firm > 1
        for (used, last), (cost, chosen) in best.items():
            for i, n in enumerate(options):
                again = REPEAT if n == last and single(position, n) else 0
                again += TURN if mine and look and last is not None and kind_of(n) == kind_of(last) else 0
                again += TELLS * _stretched(tuple(position.layouts), n) if mine else 0
                row = (cost + firm * (i - home) ** 2 + again, chosen + [n])
                key = (used + n, n)
                if used + n <= total and (key not in step or row[0] < step[key][0]):
                    step[key] = row
        best, look = step, mine
    found = [row for (used, _), row in best.items() if used == total]
    return min(found)[1] if found else None


def share_again(positions, shares, misses, held=frozenset()):
    """Other numbers for the same photographs, so that fewer of them print too soft: from the best ones found so far, the
    pages with such a photograph take more or fewer, and another page makes up for it. `misses(shares)`: (how many print too
    soft, the positions of those). `held`: positions that keep their number. Among equals, the numbers the designer prefers."""
    choices = [counts(p) for p in positions]
    home = [c.index(p.photos) for c, p in zip(choices, positions)]
    firm = [firmness(p) for p in positions]

    def weighed(shares):
        missing, where = misses(shares)
        return missing, sum(f * (c.index(n) - h) ** 2 + (TELLS * _stretched(tuple(p.layouts), n) if f > 1 else 0)
                            for p, c, n, h, f in zip(positions, choices, shares, home, firm)), shares, sorted(where)

    open_ = [weighed(list(shares))]
    best, seen = open_[0], {tuple(shares)}
    while open_ and best[0] and len(seen) < OTHER_SHARES:
        _, _, now, where = heappop(open_)
        for i in (i for i in where if i not in held):
            for n, j in product(choices[i], (j for j in range(len(positions)) if j not in held)):
                other = list(now)
                other[i], other[j] = n, now[j] + now[i] - n
                if i != j and n != now[i] and other[j] in choices[j] and tuple(other) not in seen and len(seen) < OTHER_SHARES:
                    seen.add(tuple(other))
                    heappush(open_, weighed(other))
        if open_:
            best = min(best, open_[0])
    return best[2]


def sizes(design, pages):
    """[(pages, running order, fewest, preferred, most photographs)] for the page counts this design can make."""
    base = sum(registry.get_template(p.layouts[0]).span for p in design.front + design.back)
    found = []
    for n in pages:
        if n >= base and (n - base) % 4 == 0:
            rows = running_order(design, (n - base) // 4)
            found.append((n, rows, sum(counts(p)[0] for _, p in rows), sum(p.photos for _, p in rows),
                          sum(counts(p)[-1] for _, p in rows)))
    return found


def fewest_photos(design, pages):
    """Without this many there is no magazine."""
    return min((o[2] for o in sizes(design, pages)), default=0)


_fewest = {}


def look_fewest(design, look, pages):
    """Without this many there is no magazine of this look: its own pages, as the magazine is made (look_design).
    Remembered for these layouts and this design as loaded (a change of either loads new ones): the page to make a
    magazine asks it for every look and every edition."""
    layouts = registry.templates()
    key = (id(design), id(layouts), look, tuple(pages))
    found = _fewest.get(key)
    if found and found[0] is design and found[1] is layouts:
        return found[2]
    if len(_fewest) > 500:
        _fewest.clear()
    least = fewest_photos(for_look(design, look, strict=True) if look else design, pages)
    _fewest[key] = (design, layouts, least)
    return least


def plan_size(design, photos, pages):
    """(running order, photographs per position). Grows as far as the photographs allow, within the product's sizes."""
    options = sizes(design, pages)
    possible = [o for o in options if o[2] <= photos]
    if not possible:
        fewest = min(o[2] for o in options)
        raise ComposeError(f"{fewest - photos} more photo{' is' if fewest - photos == 1 else 's are'} needed: {min(o[0] for o in options)} pages "
                           f"take at least {fewest}.")
    index = max([i for i, o in enumerate(possible) if o[3] <= photos], default=0)
    while possible[index][4] < photos and index + 1 < len(possible):
        index += 1
    _, rows, fewest, _, most = possible[index]
    for total in range(min(photos, most), fewest - 1, -1):
        shares = share_out([p for _, p in rows], total)
        if shares is not None:
            return rows, shares


# --- which photograph goes where -------------------------------------------------

def slot_cost(pic, element):
    """How badly a photograph suits a place: lost area, unsuitable shape, too few pixels, a subject cut in two."""
    f = element.frame_mm
    wanted, (low, high) = f.w / f.h, element.aspect_range
    loss = 1 - min(pic.aspect, wanted) / max(pic.aspect, wanted)
    cost = loss
    if not low <= pic.aspect <= high:
        cost += 0.35
    if loss > element.crop.max_loss:
        cost += 0.6
    ppi = effective_ppi(pic.width, pic.height, f)
    if ppi < settings.PPI_TARGET:
        cost += (settings.PPI_TARGET - ppi) / 400
    if pic.keep and element.crop.protect:
        anchor = best_anchor(pic.width, pic.height, wanted, pic.focus, pic.keep)
        cost += 1.6 * cut_away(pic.width, pic.height, wanted, anchor, pic.keep)
    if pic.relevance is not None and element.weight > 1:
        cost += (element.weight - 1) * max(7 - pic.relevance, 0) * 0.05      # the best pictures get the large places
    return cost * (0.6 + 0.4 * element.weight)


def too_soft(pic, element, bleed, zoom=1):
    """Whether the photograph would print below PPI_SERIOUS here: counted on the frame as printed, with its bleed."""
    frame = bled(element.frame_mm, element.bleed_edges, bleed)
    return effective_ppi(pic.width, pic.height, frame, zoom=zoom, fit=element.fit) < settings.PPI_SERIOUS


@lru_cache(maxsize=512)
def _grey(asset_id):
    """A small grey copy, or None when the working copy is missing."""
    try:
        with Image.open(derived_path(asset_id, "thumb")) as image:
            return image.convert("L")
    except OSError:
        return None


def _box(pic, w, h, size):
    return crop_box(*size, w / h, *best_anchor(pic.width, pic.height, w / h, pic.focus, pic.keep))


def _cropped(pic, w, h, size=150):
    """Brightness of the photograph as it will be cropped, `size` rows high."""
    image = _grey(pic.id)
    if image is None:
        return None
    box = _box(pic, w, h, image.size)
    return np.asarray(image.crop(tuple(round(v) for v in box)).resize((round(size * w / h), size)), dtype=np.float32)


def faces_covered(pic, f, words):
    """Whether any of the text frames `words` would stand on a face. All frames in millimetres."""
    left, top, right, bottom = _box(pic, f.w, f.h, (1, 1 / pic.aspect))
    for kind, x1, y1, x2, y2 in pic.keep:
        if kind != "face":
            continue
        fx1, fx2 = (f.x + (x - left) / (right - left) * f.w for x in (x1, x2))
        fy1, fy2 = (f.y + (y / pic.aspect - top) / (bottom - top) * f.h for y in (y1, y2))
        if any(min(fx2, t.right) > max(fx1, t.x) and min(fy2, t.bottom) > max(fy1, t.y) for t in words):
            return True
    return False


def words_on(template, element, captions=True):
    """The texts printed on this photograph. Without `captions`: only those that need a calm photograph, its titles and
    running text, as a caption has a shade of its own beneath it and a page number or running head is a small line at the edge."""
    return [e for e in template.texts if element.id in e.overlaps and not e.own_only and not on_panel(template, e)
            and (captions or not (e.slot.startswith("caption_") or e.slot in AUTOMATIC))]


def on_panel(template, text):
    """Whether these words stand on a solid panel laid over the photograph (Birthday's garden: white rounded cards), so
    the photograph beneath them is never what they are read on."""
    f = text.frame_mm
    return any(r.type == "rect" and r.opacity >= 0.9 and r.frame_mm.x <= f.x and r.frame_mm.y <= f.y
               and r.frame_mm.right >= f.right and r.frame_mm.bottom >= f.bottom for r in template.elements)


def panels_on(template, element):
    """The solid panels laid over this photograph (Birthday's garden: white rounded cards): what is under them is not seen."""
    return [r.frame_mm for r in template.elements if r.type == "rect" and r.opacity >= 0.9 and element.id in r.overlaps]


def unrest(pic, template, element, captions=True):
    """How uneven the photograph is under the words printed on it: 0 is a clear sky, a face is far above the limit."""
    f, words = element.frame_mm, words_on(template, element, captions)
    if words and faces_covered(pic, f, [e.frame_mm for e in words]):
        return 2
    grey = _cropped(pic, f.w, f.h) if words else None
    if grey is None:
        return 0
    rows, columns = grey.shape
    cost = 0
    for e in words:
        t = e.frame_mm
        area = grey[int((t.y - f.y) / f.h * rows):int((t.bottom - f.y) / f.h * rows) + 1,
                    int((t.x - f.x) / f.w * columns):int((t.right - f.x) / f.w * columns) + 1]
        cost = max(cost, float(area.std()) / 45)
    return cost


def cover_cost(pic, template, element):
    """A good cover is upright and sharp, and is calm where the title and the cover lines stand."""
    cost = slot_cost(pic, element)
    if pic.cover_score is not None:
        cost += (10 - pic.cover_score) * 0.08
    f = element.frame_mm
    if faces_covered(pic, f, [e.frame_mm for e in template.texts if element.id in e.overlaps]):
        cost += 1.2
    grey = _cropped(pic, f.w, f.h)
    if grey is None:
        return cost + 9
    rows = len(grey)
    detail = np.abs(np.diff(grey, axis=0))[:, 1:] + np.abs(np.diff(grey, axis=1))[1:]
    title, middle, lines = (detail[int(a * rows):int(b * rows)].mean() for a, b in ((0.04, 0.33), (0.33, 0.7), (0.75, 1)))
    flat = max(0, 12 - float(grey.std())) / 12     # an empty picture is calm, but it is not a cover
    soft = max(0, 60 - pic.sharpness) / 60
    return cost + title / 14 + lines / 45 - min(middle, 14) / 45 + flat + 0.4 * soft


def rank_covers(pics, template, spoken=(), soft=lambda pic: False):
    """Photographs for the cover, the best first. Those that would print too soft come last, as they are only for a
    magazine that has nothing else. `spoken`: photographs with words of their own, for which a cover has no place."""
    element, fine = template.images[0], [p for p in pics if not soft(p)]
    ranked = sorted(fine or pics, key=lambda p: slot_cost(p, element))[:COVER_CANDIDATES]
    return sorted(ranked, key=lambda p: cover_cost(p, template, element) + 5 * (p.id in spoken))


def match_tales(tales, pages):
    """`tales`: ids of photographs with a longer text of their own. `pages`: the ids on each page with room for an article,
    in reading order. Returns one tale or None for each page; tales keep their order and stay near their photograph."""
    best = {(0, 0): (0, [])}                    # (pages, tales) looked at -> (score, tales given out)
    for i in range(len(pages) + 1):
        for j in range(len(tales) + 1):
            if (i, j) not in best:
                continue
            score, given = best[i, j]
            steps = []
            if i < len(pages):
                steps.append(((i + 1, j), score, given + [None]))
            if j < len(tales):
                steps.append(((i, j + 1), score, given))
            if i < len(pages) and j < len(tales):
                steps.append(((i + 1, j + 1), score + 20 + 3 * (tales[j] in pages[i]), given + [tales[j]]))
            for key, value, row in steps:
                if key not in best or value > best[key][0]:
                    best[key] = (value, row)
    return best[len(pages), len(tales)][1]


class Places:
    """How well every photograph suits every place. Remembered, because the same pages are tried in several magazines."""

    def __init__(self, bleed, zooms=None):
        self.bleed, self.zooms, self.known = bleed, zooms or {}, {}

    def soft(self, pic, element):
        return too_soft(pic, element, self.bleed, self.zooms.get(pic.id, 1))

    def look(self, pic, group, element):
        """(cost, whether it prints too soft in every one of these layouts)"""
        key = group[0].id, len(group), element.slot, pic.id
        if key not in self.known:
            own = [(t, e) for t in group for e in t.images if e.slot == element.slot]
            hidden = all(faces_covered(pic, e.frame_mm, panels_on(t, e)) for t, e in own)      # a card over someone's face
            self.known[key] = (slot_cost(pic, element) + 1.5 * min(unrest(pic, t, e) for t, e in own) + HIDDEN * hidden,
                               all(self.soft(pic, e) for _, e in own))
        return self.known[key]

    def table(self, places, pics, tales=None, spoken=(), subjects=None):
        """(costs, too soft), a row for each place. `places`: (layouts to choose from, image element of the first).
        `tales`: for each place, the photograph whose text its page tells. `spoken`: photographs with a few words, which
        like to stand where there is a caption. `subjects`: for each place, 1 for each photograph that shows the subject
        of its page (the Photo Editor's, photo_editor.fits)."""
        looked = np.array([[self.look(p, group, e) for p in pics] for group, e in places], dtype=float).reshape(len(places), len(pics), 2)
        soft = looked[..., 1] > 0
        cost = looked[..., 0] + SOFT * soft + ORDER_WEIGHT * np.abs(np.subtract.outer(np.arange(len(places)), np.arange(len(pics))))
        silent = np.array([f"caption_{e.slot}" not in {t.slot for t in group[0].texts if not t.own_only} for group, e in places])
        cost += 2.5 * np.outer(silent, [p.id in spoken for p in pics])
        if tales:
            cost -= 3 * np.array([[p.id == t for p in pics] for t in tales])
        outward = np.array([[group[0].span == 2 and p.facing == ("left" if e.frame_mm.x + e.frame_mm.w / 2 < group[0].canvas_width / 2
                                                                   else "right") for p in pics] for group, e in places], dtype=float)
        cost += GAZE * outward.reshape(len(places), len(pics))    # a person looks into the spread, not out of it
        if subjects is not None and len(subjects):
            cost -= photo_editor.WEIGHT * np.array(subjects, dtype=float).reshape(len(places), len(pics))
        return cost, soft


def settle(cost, soft, chosen, fixed=()):
    """One photograph for each place: `chosen` at first, then exchanged while that is better. The places in `fixed` keep theirs."""
    n, free = len(chosen), np.array([i not in fixed for i in range(len(chosen))], dtype=bool)

    def exchange(chosen):
        for _ in range(40):
            moved = False
            for i in np.flatnonzero(free):
                now = cost[i, chosen[i]] + cost[np.arange(n), chosen]
                swap = cost[i, chosen] + cost[np.arange(n), chosen[i]]
                j = int(np.argmax(np.where(free, now - swap, -np.inf)))
                if j != i and now[j] - swap[j] > 1e-9:
                    chosen[i], chosen[j] = chosen[j], chosen[i]
                    moved = True
            if not moved:
                break
        return chosen

    chosen = exchange(chosen)
    if (soft[np.arange(n), chosen] & free).any():       # exchanging two at a time can miss a way that moves three or more
        chosen = exchange(sharpest(cost, soft, chosen, np.flatnonzero(free)))
    return chosen


def alike(a, b):
    """Two photographs so alike (the same moment, a step to the side) that they should not face each other."""
    return bool(a.dhash and b.dhash) and abs(a.aspect - b.aspect) < 0.15 and (int(a.dhash, 16) ^ int(b.dhash, 16)).bit_count() <= ALIKE_BITS


def apart(found, pics, at_row, fixed=(), soft=None):
    """The Photo Editor: two photographs that are nearly the same never share a spread. One of them changes places with
    the nearest photograph of another spread that is like neither, where it prints as sharply."""
    found = found.copy()
    rows = sorted(set(at_row))
    for row in rows:
        mine = [i for i, r in enumerate(at_row) if r == row]
        for a in mine:
            for b in mine:
                if b <= a or not alike(pics[found[a]], pics[found[b]]) or b in fixed:
                    continue
                here = [pics[found[i]] for i in mine if i != b]
                for k in sorted((i for i, r in enumerate(at_row) if r != row and i not in fixed), key=lambda i: abs(i - b)):
                    there = [pics[found[i]] for i, r in enumerate(at_row) if r == at_row[k] and i != k]
                    if any(alike(pics[found[k]], o) for o in here) or any(alike(pics[found[b]], o) for o in there):
                        continue
                    if soft is not None and (soft[b, found[k]] or soft[k, found[b]]):
                        continue
                    found[b], found[k] = found[k], found[b]
                    break
    return found


def best_of_burst(found, pics, areas, fixed=(), soft=None):
    """The Photo Editor: of photographs nearly the same (a burst, a step to the side), the better one (more to the story,
    then sharper) takes the larger place, where it prints as sharply."""
    found, better = found.copy(), lambda p: ((p.relevance or 0), p.sharpness)
    for a in range(len(found)):
        for b in range(len(found)):
            if a == b or a in fixed or b in fixed or areas[a] <= areas[b] * 1.2:
                continue
            big, small = pics[found[a]], pics[found[b]]
            if alike(big, small) and better(small) > better(big) and not (soft is not None and (soft[a, found[b]] or soft[b, found[a]])):
                found[a], found[b] = found[b], found[a]
    return found


def give(place, wanted, owner, seen):
    """Find a photograph for this place among those in wanted[place]; whoever has it already finds another one first.
    `owner`: photograph -> place, changed here. Returns whether it worked."""
    for photo in wanted[place]:
        if photo not in seen:
            seen.add(photo)
            if photo not in owner or give(owner[photo], wanted, owner, seen):
                owner[photo] = place
                return True
    return False


def sharpest(cost, soft, chosen, free):
    """The photographs of the places `free` given out again, so that as few as possible print too soft."""
    mine, free = [int(chosen[i]) for i in free], [int(i) for i in free]
    wanted = {i: sorted((j for j in mine if not soft[i, j]), key=lambda j: cost[i, j]) for i in free}
    owner = {int(chosen[i]): i for i in free if not soft[i, chosen[i]]}
    for i in free:
        if soft[i, chosen[i]]:
            give(i, wanted, owner, set())
    placed, left = {i: j for j, i in owner.items()}, iter([j for j in mine if j not in owner])
    chosen = chosen.copy()
    for i in free:
        chosen[i] = placed[i] if i in placed else next(left)
    return chosen


# --- words ----------------------------------------------------------------------------

SHORT = 120         # characters: the words of a photograph up to here are its caption, longer ones an article


def caption_key(pic, language):
    return f"caption:{language}:{pic.sha[:24]}"


def own_words(captions, edits):
    """photo id -> what the user wrote for it, in captions.json, when uploading it or in the magazine."""
    changed = {a: row["text"] for a, row in (edits or {}).get("photos", {}).items() if "text" in row}
    return {k: v.strip() for k, v in ((captions or {}) | changed).items() if v and v.strip()}


def trimmed(template, content, setting, first_page, element, value):
    """Generated words, shortened by whole sentences until they fit. Nothing when not even one sentence does."""
    def fits(text):
        trial = content.model_copy(update={"texts": content.texts | {element.slot: text}})
        return not any(getattr(d, "overflow", False) and d.id == element.id
                       for d in resolve(trial, setting, first_page).elements)

    if not value or fits(value):
        return value
    part = split_to_fit(value, fits, whole_sentences=True)[0]
    return unhung(part)


def unhung(text):
    """The text without the subheads left at its end with nothing after them: a shortened article never closes on a title
    of a part that is not there (Christmas Party, pages 14-15: "## Creionul merge mai departe" at the foot of a column)."""
    lines = text.rstrip().split("\n")
    while lines and (not lines[-1].strip() or lines[-1].lstrip().startswith("##")):
        lines.pop()
    return "\n".join(lines)


def stays_inside(content, setting, page, slot, text):
    """Whether these words are drawn whole in their place, however large or small they are set."""
    trial = content.model_copy(update={"texts": content.texts | {slot: text}, "edited": [s for s in content.edited if s != slot]})
    drawn = next((e for e in resolve(trial, setting, page).elements if e.type == "text" and e.slot == slot), None)
    return drawn is not None and not drawn.overflow


def against_blind(content, setting, page, slot, text):
    """The room these words take beside the blind text of their place: 0 the same type size and the same lines, 1 more,
    -1 less. An article is set to fill its columns: half a point and a line or so in each column are not seen."""
    def drawn(texts):
        trial = content.model_copy(update={"texts": texts, "edited": [s for s in content.edited if s != slot]})
        return next((e for e in resolve(trial, setting, page).elements if e.type == "text" and e.slot == slot), None)

    others = {s: t for s, t in content.texts.items() if s != slot}
    blind, mine = drawn(others), drawn(others | {slot: text})
    if blind is None or mine is None:
        return -1
    long, spare, line = blind.max_lines > 20, blind.frame_mm.h - mine.frame_mm.h, blind.leading_pt * 25.4 / 72
    if mine.overflow or mine.size_pt < blind.size_pt - 0.01 or spare < (-1.05 * line if long else -0.1):
        return 1
    if mine.size_pt > blind.size_pt + (0.51 if long else 0.01) or spare > (1.6 * line if long else 0.1):
        return -1
    return 0 if long or len(text) >= 0.8 * len(blind.text) else -1


SIZES_ITSELF = {"cover_display"}   # the styles of the large cover lines set as large as their words allow
COVER_SMALLEST = 0.75   # of the size of the line it replaces: a cover line set smaller than that no longer reads as large


def keeps_cover_shape(content, setting, page, slot, text):
    """Whether these words can stand in a large line of the cover that sizes itself to its words (the Wedding headline):
    they fit, take no more height than the line there now or than the design gave the place, and stay large."""
    place = next((e for e in registry.get_template(content.template_id).texts if e.slot == slot), None)
    if place is None or place.style not in SIZES_ITSELF:
        return False

    def drawn(texts):
        trial = content.model_copy(update={"texts": texts, "edited": [s for s in content.edited if s != slot]})
        return next((e for e in resolve(trial, setting, page).elements if e.type == "text" and e.slot == slot), None)

    others = {s: t for s, t in content.texts.items() if s != slot}
    blind, mine = drawn(others), drawn(others | {slot: text})
    if blind is None or mine is None or mine.overflow:
        return False
    return mine.frame_mm.h <= max(blind.frame_mm.h, place.frame_mm.h) + 0.1 and mine.size_pt >= COVER_SMALLEST * blind.size_pt


def no_more_than_blind(content, setting, page, slot, text):
    """The words without the sentences that the blind text has no room for: one within an article, when that leaves exactly
    its room, or else the last ones. Unchanged when not one sentence fits."""
    room = lambda t: against_blind(content, setting, page, slot, t)
    if not text or room(text) <= 0:
        return text
    short = split_to_fit(text, lambda t: room(t) <= 0, whole_sentences=True)[0]
    parts = re.split(r"(?<=[.!?…])(\s+)", text)             # sentence, space, sentence...
    if short and len(parts) > 12 and room(short) < 0:
        for i in range(len(parts) - 3, 1, -2):              # the beginning and the end stay
            less = "".join(parts[:i] + parts[i + 2:])
            if len(less) > len(short) and room(less) == 0:
                return less
    return short or text


def wants_text(position):
    return any("body" in registry.get_template(i).needs for i in position.layouts)


def variants(position, photos, available, skip=(), every=False):
    """Layouts for this number of photographs, whose required texts exist; those that use the most text. `skip`: pages
    already in the magazine, left for another layout if there is one. `every`: also those that use less text."""
    usable = [t for t in map(registry.get_template, position.layouts) if t.photo_slots == photos and t.needs <= available and not stand_in(t)]
    usable = [t for t in usable if re.sub(r"_v$", "", t.id) not in skip] or usable      # its version without words is the same page
    if every or usable and usable[0].id == position.layouts[0] and usable[0].id in looks.kept_layouts():
        return usable          # the look's page dealt to this place, whatever words the others take
    most = max(len(t.needs) for t in usable)
    usable = [t for t in usable if len(t.needs) == most]
    mine = looks.kept_layouts()         # a look's own layouts are only here for that look: first, when they fit
    return [t for t in usable if t.id in mine] or usable


# --- the whole magazine -----------------------------------------------------------

@dataclass
class Order:
    """Everything a magazine is composed from."""
    title: str
    date: str
    pages: list                       # page counts of the product
    bleed: float = 3
    captions: dict | None = None      # photo id -> words from captions.json, or written when it was uploaded
    language: str = "en"
    edits: dict | None = None
    cover: str = ""                   # id of the photograph the user wants there
    look: str = ""                    # Wedding, Sports...: how the name stands on the cover


def setting_from(design_id, bleed, title, pics, captions, edits, contents=(), copy=None, language="en", look=""):
    """`copy`: what was written with the story. Photographs without words of the user get their caption from there."""
    own = {a: row["caption"] for a, row in (edits or {}).get("photos", {}).items() if "caption" in row}
    spoken = {k: v for k, v in own_words(captions, edits).items() if len(v) <= SHORT}
    return Setting(style_id=design_id, bleed_mm=bleed, title=title, contents=list(contents),
                   facts={p.id: p.facts for p in pics}, captions=spoken | own,
                   suggested={p.id: text for p in pics if (text := (copy or {}).get(caption_key(p, language)))},
                   everywhere=(edits or {}).get("captions") is True,
                   masthead=looks.masthead(look), accent=looks.accent(look), tone=looks.photo_tone, barcode=(edits or {}).get("barcode", True) is not False,
                   accents=looks.accents(look), horizon=looks.horizon, look=look or "",
                   colours=(edits or {}).get("colours", ""), day=photo_day(pics, language) if not look or looks.reading(look) == "day" else "")


def photo_day(pics, language="en", fewest=3):
    """The day of the event, as the cameras recorded it: the day most of the photographs were taken, when at least `fewest`
    of them agree; otherwise "" and nothing is said."""
    from collections import Counter
    from datetime import datetime, timezone
    days = Counter(datetime.fromtimestamp(p.taken, timezone.utc).date() for p in pics if p.taken)
    if not days:
        return ""
    day, count = days.most_common(1)[0]
    return get_language(language).day(day) if count >= fewest else ""


class LeftOut(str):
    """The note that some photographs were left out, carrying their ids (`photos`) so the page can show them. Saved, it is the
    plain words."""
    photos = ()


def left_out_words(count):
    return (f"{count} photo{'s were' if count > 1 else ' was'} left out because the pages are full or similar, "
            "clearer ones are already in. You can still place them by hand.")


def generous(pic):
    """Whether a photograph is large enough to fill a page on its own without printing visibly soft: the one of a generous
    spread."""
    page = SimpleNamespace(w=216.0, h=303.0)
    return max(effective_ppi(pic.width, pic.height, page), effective_ppi(pic.height, pic.width, page)) >= settings.PPI_SERIOUS


def look_design(design, order, pics):
    """(the design as this magazine sees it, the page counts it may have). The Layout Designer decides the size once, with
    the Photo Editor, for every look with pages of its own (each look is to have its own; the design's shared pages keep
    the size their photographs ask for): the most pages whose spreads still take SPREAD_AVERAGE photographs on average,
    generous spreads (one or two photographs) and busy ones taking turns, or DENSE_AVERAGE when too few photographs can
    fill a page alone. The look's pages are dealt for that size and that average. The size is kept:
    nothing decides it again. Should one layout that alone takes its number still have to come more than SINGLE_TIMES
    times, the magazine grows by four pages where the edition allows and the average still holds. Pages whose subject the
    photographs show come first (the Photo Editor's)."""
    standing = photo_editor.standing(order.look, pics, own_words(order.captions, order.edits or {}))
    first = for_look(design, order.look, order.title, strict=True, standing=standing)     # another look's pages taken out
    kept = looks.kept_layouts()
    get = registry.get_template
    mine = lambda p: p.role not in FIXED and p.layouts and p.layouts[0] in kept
    possible = [o for o in sizes(first, order.pages) if o[2] <= len(pics)]
    if not possible or not any(mine(p) for _, p in possible[0][1]):
        return first, order.pages                      # too few photographs (plan_size says how many more), or no pages of its own

    def average(option):
        """Photographs a spread takes on average, past the fixed pages, at this size."""
        rows = option[1]
        pages = sum(get(p.layouts[0]).span for _, p in rows if mine(p))
        return (len(pics) - sum(p.photos for _, p in rows if not mine(p))) / max(pages / 2, 1)

    big = sum(map(generous, pics))

    def enough(option):
        spreads = sum(get(p.layouts[0]).span for _, p in option[1] if mine(p)) / 2
        floor = SPREAD_AVERAGE if big >= spreads // 2 else DENSE_AVERAGE      # a generous spread needs a photograph that can fill it
        return average(option) >= floor and len(pics) <= option[4]

    def dealt(option):
        return for_look(design, order.look, order.title, strict=True, target=average(option), standing=standing)

    def repeated(made, option):
        """How often the layout that most often had to come alone for its number comes; None: this size cannot be made."""
        try:
            rows, shares = plan_size(made, len(pics), [option[0]])
        except ComposeError:
            return None
        alone = {}
        for (_, p), n in zip(rows, shares):
            if mine(p) and single(p, n):
                key = (p.layouts[0], n)
                alone[key] = alone.get(key, 0) + 1
        return max(alone.values(), default=0)

    def unplaced(option):
        """Photographs that would find no place at this size: a look of few layouts (Birthday: one photograph or eleven) does
        not take every number."""
        try:
            return len(pics) - sum(plan_size(dealt(option), len(pics), [option[0]])[1])
        except ComposeError:
            return len(pics)

    fits = [o for o in possible if enough(o)]
    # the one that leaves the fewest photographs out, then the largest that keeps the average, else the smallest there is
    for best in sorted(fits or possible[:1], key=lambda o: (unplaced(o), -o[0])):
        made = dealt(best)
        times = repeated(made, best)
        if times is None:
            continue
        if times > SINGLE_TIMES:
            for larger in [o for o in possible if o[0] > best[0] and enough(o) and unplaced(o) <= unplaced(best)][:1]:     # never thinner than the average
                other = dealt(larger)
                if repeated(other, larger) is not None:
                    return other, [larger[0]]
        return made, [best[0]]
    return first, order.pages


def compose(design, pics, order, progress=lambda fraction: None):
    """Returns ([Page], notes)."""
    edits = order.edits or {}
    by_id = {p.id: p for p in pics}
    pinned = {p["asset"] for p in edits.get("pins", []) if p["asset"] in by_id} | {order.cover} & set(by_id)
    good, spare = grouping.set_aside(pics, pinned | {p.id for p in pics if p.name.lower().startswith(COVER_NAMES)})
    design, pages = look_design(design, order, pics)         # the size the Layout Designer decided, kept
    fewest = fewest_photos(design, pages)
    if len(good) < fewest:                          # weak pictures are better than no magazine
        good, spare = good + spare[:fewest - len(good)], spare[fewest - len(good):]
    rows, shares = plan_size(design, len(good), pages)
    if len(good) > sum(shares):
        ranked = sorted(good, key=lambda p: (p.id not in pinned, -grouping.quality(p)))
        good, spare = ranked[:sum(shares)], ranked[sum(shares):] + spare
    spoken_ = own_words(order.captions, edits)          # the day's order where no camera gave the time (the Photo Editor's)
    reading = looks.reading(order.look)                 # a day, a time, or no chronology at all
    pics = grouping.reading_order([p for p in pics if p in set(good)], reading=reading,
                                  moment=(lambda p: photo_editor.moment(p, order.look, spoken_)) if reading == "day" else None)
    notes = []
    if spare:
        note = LeftOut(left_out_words(len(spare)))
        note.photos = [p.id for p in spare]
        notes.append(note)

    filler = Filler(looks.cover_words(order.look, order.language))
    setting = setting_from(design.id, order.bleed, order.title, pics, order.captions, edits, look=order.look)
    spoken = own_words(order.captions, edits)

    # Which pages carry text has to be known before photographs are placed on them.
    role_texts = {}
    for e in edits.get("texts", []):
        if e["design"] == design.id:
            role_texts.setdefault(e["role"], {})[e["slot"]] = e["value"]
    chosen_layouts = edits.get("layouts", {})        # role -> the page the owner chose for that spread (services.set_layout)

    def layouts(shares):
        """The layouts to choose from for each position."""
        options, quote, used, last = [], True, set(), {}      # one quotation for the whole magazine; where each page came last
        for (role, position), n in zip(rows, shares):
            own, available = role_texts.get(role, {}), set()
            if own.get("body") or own.get("body") != "" and wants_text(position):
                available.add("body")
            if own.get("quote") or ("quote" not in own and quote):
                available.add("quote")
            group = variants(position, n, available, used)
            if (want := chosen_layouts.get(role)) and want in position.layouts and registry.get_template(want).photo_slots == n:
                # the owner chose this page for this spread in the editor: it stays, whatever the rhythm would deal
                options.append([registry.get_template(want)])
                used.add(re.sub(r"_v$", "", want))
                last[re.sub(r"_v$", "", want)] = len(options) - 1
                continue
            if role == "cover":                 # a look may keep a cover of its own, first; the others never get it
                mine, kept = looks.own_covers(order.look), looks.kept_covers()
                # a look's own covers, the one shown on "Make it yours" first: another arrangement of it only where the
                # photograph is calmer under its words (calmest_cover)
                group = sorted((t for t in group if t.id in mine), key=lambda t: mine.index(t.id)) or [t for t in group if t.id not in kept] or group
            if "quote" in group[0].needs and not own.get("quote"):
                quote = False
            if role not in FIXED and last.get(re.sub(r"_v$", "", group[0].id)) == len(options) - 1:
                # the Layout Designer: never the same page twice in a row while another of as many photographs fits,
                # even one with fewer words
                group = [t for t in variants(position, n, available, used, every=True) if not t.id.endswith("_v")] or group
            if role not in FIXED and n <= 2 and len(group) > 1 and group[0].id in looks.kept_layouts():
                # a look's page of one or two photographs: the one with fewer words first (never one without words before
                # one with them), so that a photograph is not told over and over
                group = sorted(group, key=lambda t: (t.id.endswith("_v"), sum(e.capacity or 0 for e in t.texts)))
            if role not in FIXED and len(group) > 1:    # a page that must come again, as far from the last time as can be
                group = sorted(group, key=lambda t: last.get(re.sub(r"_v$", "", t.id), -1_000))
            used.update(re.sub(r"_v$", "", t.id) for t in group[:1] if role not in FIXED)  # no page twice, while another fits
            if role not in FIXED:
                last[re.sub(r"_v$", "", group[0].id)] = len(options)
            options.append(group)
        return options

    tales = [p.id for p in pics if len(spoken.get(p.id, "")) > SHORT]
    table = Places(order.bleed, {a: row.get("zoom", 1) for a, row in edits.get("photos", {}).items()})
    ranked = {}                                     # covers are compared once for each set of photographs that may be there

    def arrange(shares):
        """(photographs too soft for their place, rows of those, layouts, photographs in running order)"""
        options = layouts(shares)
        front = options[0][0].images[0]
        places = [(role, group, e) for (role, _), group in zip(rows[1:], options[1:]) for e in group[0].images]
        at_row = [i for i, group in enumerate(options[1:], 1) for _ in group[0].images]
        slots = [(rows[0][0], front.slot)] + [(role, e.slot) for role, _, e in places]
        pins, mine = {}, {p.id: p for p in pics}
        for place, asset in state.pins_for(edits, design.id, slots).items():
            if asset in mine and asset not in pins.values():
                pins[place] = asset

        # The cover: what the user chose, or else the best of those that no one placed elsewhere.
        wanted = pins.pop(slots[0], "")
        open_ = [p for p in pics if p.id not in pins.values()] or pics
        chosen = [p for p in open_ if p.id == (wanted or order.cover)] or [p for p in open_ if p.name.lower().startswith(COVER_NAMES)]
        if not chosen and (key := frozenset(p.id for p in open_)) not in ranked:
            ranked[key] = rank_covers(open_, options[0][0], spoken, lambda p: table.soft(p, front))
        covers = chosen[:1] or ranked[key]

        def around(cover):
            rest = [p for p in pics if p is not cover]
            articles = [i for i, (role, _) in enumerate(rows) if role not in ("cover", "back", "letter")
                        and "body" in options[i][0].text_slots and "body" not in role_texts.get(role, {})]
            spots, found = [(group, e) for _, group, e in places], np.arange(len(places))
            subjects = photo_editor.fits([group[0].id for _, group, _ in places], rest, order.look, spoken)   # cake to Sweet things
            cost, soft = table.table(spots, rest, spoken=spoken, subjects=subjects)
            found = settle(cost, soft, found)
            for _ in range(2 if tales else 0):      # photographs and their texts are brought together
                pages = [{rest[j].id for j, row in zip(found, at_row) if row == i} for i in articles]
                told = dict(zip(articles, match_tales([t for t in tales if t != cover.id], pages)))
                cost, soft = table.table(spots, rest, [told.get(row) for row in at_row], spoken, subjects)
                found = settle(cost, soft, np.arange(len(places)))
            fixed, index = set(), {p.id: j for j, p in enumerate(rest)}
            for place, asset in pins.items():
                if asset in index:
                    i, j = slots.index(place) - 1, int(np.flatnonzero(found == index[asset])[0])
                    found[i], found[j] = found[j], found[i]
                    fixed.add(i)
            found = apart(found, rest, at_row, fixed, soft)
            found = best_of_burst(found, rest, [e.frame_mm.w * e.frame_mm.h for _, e in spots], fixed, soft)
            weak = lambda: [i for i in range(len(found)) if i not in fixed and soft[i, found[i]]]
            if fixed and weak():                    # whoever had to make room needs a place that suits it too
                found = settle(cost, soft, found, fixed)
            bad = weak()
            front_soft = not chosen and table.soft(cover, front)
            return len(bad) + front_soft, {at_row[i] for i in bad}, options, [cover] + [rest[j] for j in found]

        best = around(covers[0])
        others = {(p.width, p.height): p for p in reversed(covers)}        # the best cover of every size
        for cover in [p for p in covers if others[p.width, p.height] is p and p is not covers[0]][:6]:     # perhaps it took the only one for a spread
            if not best[0] or table.soft(cover, front):
                break
            best = min(best, around(cover), key=lambda found: found[0])
        return best

    sharp = {}

    def misses(shares):
        """How many places at least stay without a photograph that prints sharply, and in which positions."""
        wanted, owner, lost = {}, {}, []
        for row, group in enumerate(layouts(shares)):
            for e in group[0].images:
                key = group[0].id, len(group), e.slot
                if key not in sharp:
                    own = [x for t in group for x in t.images if x.slot == e.slot]
                    sharp[key] = [j for j, p in enumerate(pics) if not all(table.soft(p, x) for x in own)]
                wanted[row, e.slot] = sharp[key]
                if not give((row, e.slot), wanted, owner, set()):
                    lost.append(row)
        return len(lost), set(lost)

    best = arrange(shares)
    if best[0]:                                     # other pages for the same photographs, where these would print too soft
        placed = {p["role"] for p in edits.get("pins", []) if p["design"] == design.id}      # by hand: with another number the place may be gone
        # a look's own fixed page keeps its photograph too: a softer one there rather than the design's older page
        other = share_again([p for _, p in rows], shares, misses, {i for i, (role, p) in enumerate(rows)
                                                                   if role in placed or firmness(p) == HELD})
        best = min(best, arrange(other), key=lambda found: found[0]) if other != shares else best
    _, _, options, queue = best

    placed, at = [], 0
    for group in options:
        images = group[0].images
        placed.append({e.slot: queue[at + i] for i, e in enumerate(images)})
        at += len(images)
    saved = state.texts_for(edits, design.id, [
        (role, group[0].text_slots, [p.id for p in photos.values()]) for (role, _), group, photos in zip(rows, options, placed)])

    def told_about(photos, role):
        """Characters the owner gave about this page: under its photographs and in its chat."""
        return sum(len(spoken.get(p.id, "")) for p in photos) + sum(map(len, facts(edits, role)))

    assets = load_assets(by_id)
    pages, page, repeats, before = [], 1, {}, None
    used = {group[0].id for group in options}
    for i, ((role, position), group) in enumerate(zip(rows, options)):
        progress(i / len(rows))
        template, photos = group[0], {}
        if role not in FIXED and template.id in looks.kept_layouts() and chosen_layouts.get(role) != template.id:
            # a look's title or text only on a photograph calm enough (never instead of what the owner chose)
            steadier = steady(template, list(placed[i].values()), [*position.layouts, *(
                l for l in looks.own_layouts(order.look) if l not in looks.only_with_subject(order.look))], used, before)
            if steadier is not template:
                placed[i], group, template = dict(zip((e.slot for e in steadier.images), placed[i].values())), [steadier], steadier
                used.add(steadier.id)
        for slot, pic in placed[i].items():
            photos[slot] = framed(pic.id, edits.get("photos", {}).get(pic.id, {}))
        mine = {slot: e for (r, slot), e in saved.items() if r == role}

        def dressed(template):
            """The page in this layout with all its words: the user's, the photographs', the look's, and blind text in every
            other place, which the story is then written into."""
            content = Content(template_id=template.id, photos=photos, role=role, chapter=position.chapter,
                              texts={s: e["value"] for s, e in mine.items()}, edited=sorted(mine),
                              applied={s: e["id"] for s, e in mine.items()})
            from . import binding
            for s, e in mine.items():               # the owner's words, over ours or their own, on these photographs
                if e["value"] and edits.get("cover_lines", {}).get(s) == e["value"]:
                    binding.record(content, s, "ours", "issue")         # a cover line we wrote, kept as an edit
                elif e["value"]:
                    binding.record(content, s, "theirs_on_ours" if e.get("on_ours") else "theirs")
            say(template, content, setting, page, spoken)
            write(template, content, setting, page, order, position)
            fill(template, content, setting, page, filler)
            return content

        content, chosen = dressed(template), template.id
        if len(group) > 1 and role == "cover" and looks.own_covers(order.look):
            kept = edits.get("arrangement")             # chosen in the editor: kept whatever the photo
            chosen = kept if kept in {t.id for t in group} else calmest_cover(group, content, by_id)
        elif len(group) > 1:                        # never the page just before, while another fits (the Layout Designer's)
            # a look's own fixed page (Wedding's "Thank you" back) is never traded for the design's older one because the
            # photograph is busier under its words: the Art Director chooses among the look's own only (Our Wedding, page 20)
            own = set(looks.own_layouts(order.look)) if role in FIXED else set()
            group = [t for t in group if t.id in own] or group
            other = [t for t in group if re.sub(r"_v$", "", t.id) != before] or group
            chosen = clearest(other, content, setting, page, assets, by_id) if len(other) > 1 else other[0].id
        if chosen != template.id:                   # dressed again: a place only this layout has gets its words too
            template = registry.get_template(chosen)
            content = dressed(template)
        if role not in FIXED and chosen_layouts.get(role) != template.id and (other := stood_in(template, content, setting, page, told_about(placed[i].values(), role))) is not template:
            template = other
            content = dressed(template)
        if role not in FIXED:                       # a page that came before looks otherwise (the Layout Designer's)
            base = re.sub(r"_v$", "", template.id)
            content.variation, repeats[base] = repeats.get(base, 0), repeats.get(base, 0) + 1
            before = base
        pages.append(Page(page, template.span, content))
        page += template.span
    looks.dress_accessories(pages, order.look)      # the look's accessories, each once in the magazine
    return pages, notes


def fits_in(template, content, setting, page, slot, text):
    """Whether these words fit into their place."""
    edited = [s for s in content.edited if s != slot]
    trial = content.model_copy(update={"texts": content.texts | {slot: text}, "edited": edited})
    return not any(d.type == "text" and d.slot == slot and d.overflow for d in resolve(trial, setting, page).elements)


def say(template, content, setting, page, spoken):
    """Put the words of the photographs on their page: a few are always the caption of that photograph, which the resolver
    shows; more are the article, or else the introduction. Returns the photographs whose words found no place. Can be
    repeated after a change."""
    for slot in content.said:
        content.texts.pop(slot, None)
        if slot.startswith("caption_"):
            content.edited.remove(slot)
    content.said, silent = [], []
    for name, placed in content.photos.items():
        text = spoken.get(placed.asset_id)
        if not text:
            continue
        if len(text) <= SHORT:
            if f"caption_{name}" not in template.text_slots:
                silent.append(placed.asset_id)      # the cover
            continue
        free = [s for s in ("body", "standfirst") if s in template.text_slots and s not in content.edited and s not in content.said
                and content.role != "cover"]
        slot = next((s for s in free if s == "body" or fits_in(template, content, setting, page, s, text)), None)
        if slot:
            content.texts[slot] = text
            content.said.append(slot)
        elif "body" in content.said:
            content.texts["body"] += "\n" + text
        else:
            silent.append(placed.asset_id)
    return silent


def framed(asset_id, row):
    """A photograph in its place as the user framed it (`row`: its entry in edits["photos"])."""
    return PhotoPlacement(asset_id=asset_id, crop=Anchor(**row["crop"]) if row.get("crop") else None, zoom=row.get("zoom", 1),
                          turn=row.get("turn", 0), mirror=row.get("mirror", False))


def chosen(template, content, design_id, seed):
    """A title for every place that takes one of the design's choices (a badge: The detail, Behind the scenes...), at random
    but the same each time the magazine is made, and two badges of a page never alike while there are others."""
    choices, taken, out = registry.get_design(design_id).choices, set(), {}
    for e in template.texts:
        options = choices.get(re.sub(r"_\d+$", "", e.slot))
        if options:
            free = [o for o in options if o not in taken] or options
            out[e.slot] = random.Random(f"{seed}|{content.role}|{e.slot}").choice(free)
            taken.add(out[e.slot])
    return out


def printed_cover_words(look, language):
    """The cover lines printed as they are until the magazine has its own: the look's in English, the language's own in any
    other (looks.cover_words), never English on a cover in another language (Birthday, 30 December: "Make a wish")."""
    return looks.cover_words(look, language)


def write(template, content, setting, page, order, position):
    """What stands on every magazine."""
    look = getattr(order, "look", "")
    # every cover comes with its look's lines, true of any such magazine, printed as they are in English; each can be changed
    # like any text, and Cover > Write my cover lines writes the large ones from the photos
    own = printed_cover_words(look, order.language) if content.role == "cover" else {}
    if "subtitle_more" in own and "subtitle_more" not in template.text_slots:      # one line where the cover has no second
        own["subtitle"] = f"{own.get('subtitle', '')} {own.pop('subtitle_more')}".strip()
    proposed = {"masthead": order.title, "date_label": order.date, "issue_label": "Personal edition"} | own | position.texts
    # "Thank you!", in its language, where only the owner's words may stand otherwise; the title an example page was drawn
    # with ("Among friends") is never printed: blind text stands there, and the story is written into it
    proposed = {e.slot: e.default_text for e in template.texts if e.default_text and e.own_only} | proposed
    label = get_language(order.language).label
    for slot, title in chosen(template, content, setting.style_id, order.title).items():
        if slot not in content.texts and slot not in proposed:   # its sample: we write the title of what its badge tells
            content.placeholder[slot] = label(title)
    for e in template.texts:
        if e.slot in content.texts or e.slot in AUTOMATIC or e.slot.startswith("caption_"):
            continue
        # {title}: the magazine's own name, where the design names what it is about (the contents' first part: never "Our
        # wedding" on a Christmas party, 28 December)
        value = proposed.get(e.slot, "") if e.slot == "masthead" else dated(label(proposed.get(e.slot, "")), order.date).replace("{title}", order.title)
        if value:
            content.texts[e.slot] = value if e.slot == "masthead" else trimmed(template, content, setting, page, e, value)


SHORTEST_BLIND = ("Lorem ipsum", "Lorem")   # where the blind words of a place are too wide for it, even one of them


def ours(e, setting):
    """Whether we may put words in this place: not where only the user's words stand (own_only), apart from the day of a
    page (Wedding: the date) when the cameras do not tell it: then it is a title like any other, or the page has none."""
    return not e.own_only or (e.day and not setting.day)


def wordy(e, content, setting, filler):
    """Whether a text place takes words we write: not the page's automatic lines, not the name of the magazine, not a caption
    (captions have their own way), and only where blind words exist for it (who said a quote has none)."""
    return ours(e, setting) and not (e.slot in AUTOMATIC or e.slot == "masthead" or e.slot.startswith("caption_")) and bool(
        filler.words_for(e.slot, content.role, style=e.style))


def bare_places(template, content, setting, filler):
    """The places of this page that take words and have none: neither the user's, nor ours, nor blind text. The story is
    written only where blind text stands, so a bare place would stay empty without anyone knowing. Always [] once made."""
    return [e.slot for e in template.texts if wordy(e, content, setting, filler) and e.slot not in content.edited and e.slot not in content.bare
            and not content.texts.get(e.slot) and not content.placeholder.get(e.slot)]


def fill(template, content, setting, page, filler):
    """Blind text in every place that is still without words, cut to what fits there; the blind text already there stays.
    A place never stays bare: when not even one of its blind words fits, shorter ones stand there (SHORTEST_BLIND)."""
    for e in template.texts:
        if not ours(e, setting) or e.slot in AUTOMATIC or e.slot == "masthead" or e.slot in content.edited or e.slot in content.bare or content.texts.get(e.slot) \
                or content.placeholder.get(e.slot):
            continue                # a badge's title stands already: one of the design's, chosen in write()
        value = filler.words_for(e.slot, content.role, e.subheads, e.style)
        if not value:
            continue

        def fits(text):
            trial = content.model_copy(update={"placeholder": content.placeholder | {e.slot: text}})
            return not any(getattr(d, "overflow", False) and d.id == e.id for d in resolve(trial, setting, page).elements)

        for words in (value, *SHORTEST_BLIND):
            cut = words if fits(words) else split_to_fit(words, fits)[0]
            if cut:
                break
        content.placeholder[e.slot] = cut or SHORTEST_BLIND[-1]      # too small even for that: it still asks to be written


def too_busy(template, pics):
    """Whether a title or running text of this layout would stand on a photograph that is not calm there. `pics`: the
    photographs in the order of its places."""
    return any(unrest(pic, template, e, captions=False) > UNREST_LIMIT for e, pic in zip(template.images, pics) if words_on(template, e, False))


# --- the Art Director's, consulted by the Layout Designer while it chooses: words on a calm photograph (steady), the calmest
# cover arrangement, and of layouts for the same photographs the one that prints sharply and reads well, contrast
# included (clearest). The Layout Designer keeps the last word on order: never the page just before.

def steady(template, pics, layouts, used=(), before=None):
    """The layout, or, when its words would stand on a photograph too busy for them, another for the same photographs
    whose words stand beside them: of `layouts`, one with as many places, as wide and asking no other words, never the page
    just before (`before`, without its _v) while another will do, then a page not yet in the magazine. None is better than
    a title across faces: then it stays."""
    if not too_busy(template, pics):
        return template
    calm = [t for t in map(registry.get_template, dict.fromkeys(layouts)) if t.id != template.id and t.photo_slots == template.photo_slots
            and t.span == template.span and t.needs <= template.needs and not too_busy(t, pics) and not stand_in(t)]
    hides = lambda t: any((on := panels_on(t, e)) and faces_covered(p, e.frame_mm, on) for e, p in zip(t.images, pics))      # a card over a face is no better
    return min(calm, key=lambda t: (hides(t), re.sub(r"_v$", "", t.id) == before, t.id in used,
                                    sum(slot_cost(p, e) for e, p in zip(t.images, pics))), default=template)


def stood_in(template, content, setting, page, told):
    """The version of this page that stands in for it where it does not serve, or the page as it was drawn: with the title on a
    card of its own (birthday_toast_v), where the title would stand on a face and no step takes it off; with a larger
    photograph and a shorter article (wedding_ceremony_v), where the article asks more than its photographs can tell and the
    owner told us little about them (`told`: how many characters)."""
    other = f"{template.id}_v"
    if other not in looks.kept_layouts() or not stand_in(registry.get_template(other)):
        return template
    other = registry.get_template(other)
    if _titled_on_card(other):
        needed = {"headline", "standfirst"} & set(resolve(content, setting, page).over_face)
    else:
        needed = wordiness(template) > 0 and told < LITTLE_TOLD
    return other if needed else template


def _titled_on_card(template):
    return any(e.slot == "headline" and on_panel(template, e) for e in template.texts)


def stand_in(template):
    """Whether this is a version of a page that only stands in for it (stood_in), never dealt or chosen otherwise: the same
    words, with the title on a card or the article shorter."""
    base = template.id.removesuffix("_v")
    if base == template.id or (drawn := registry.get_template(base)).needs != template.needs:
        return False
    return _titled_on_card(template) and not _titled_on_card(drawn) or wordiness(template) < wordiness(drawn)


def calmest_cover(group, content, pics):
    """Of a look's cover arrangements, the first, unless another keeps its words clearly calmer: off a face, and on an
    even part of the photograph (unrest). The first is the one the customer saw, so it wins every near tie."""
    pic = pics.get(content.photos[group[0].images[0].slot].asset_id)
    if pic is None:
        return group[0].id
    cost = {t.id: unrest(pic, t, t.images[0]) for t in group}
    best = min(group, key=lambda t: cost[t.id])
    return best.id if cost[best.id] < cost[group[0].id] - CALMER else group[0].id


def clearest(group, content, setting, page, assets, pics):
    """Layouts for the same photographs: take the first one where they print sharply and the words stand clear and read well."""
    def problems(template):
        busy = any(unrest(pics[content.photos[e.slot].asset_id], template, e) > UNREST_LIMIT for e in template.images)
        instance = resolve(content.model_copy(update={"template_id": template.id}), setting, page)
        soft = sum(effective_ppi(*oriented(pics[e.asset_id].width, pics[e.asset_id].height, e.turn), e.frame_mm, (e.crop.x, e.crop.y), e.zoom, e.fit)
                   < settings.PPI_SERIOUS for e in instance.elements if e.type == "image" and e.asset_id)
        return soft, busy, len(contrast_findings(instance, assets, page))

    alike = [t for t in group if all(e.slot in content.photos for e in t.images)]  # only those with these photographs' places
    return min(alike or group[:1], key=problems).id
