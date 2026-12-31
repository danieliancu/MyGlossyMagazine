"""The look a magazine was made from (Wedding, Sports, ...): how its name stands on the cover, and in which colour so
that it can be read on the photograph beneath it."""
from functools import lru_cache

from PIL import Image, ImageFont

from .collections import collections

# WCAG contrast that large display type needs to be read without effort.
READABLE = 3.0
WHITE, INK = "#FFFFFF", "#12212B"
DEEP = 52       # the brightest channel of a shade, 0..255


def looks():
    return {page["slug"]: page for group in collections() for page in group["pages"]}


READINGS = ("day", "time", "subject")


def reading(slug):
    """How the look's magazine is read: "day" (one day in its order: Wedding, Birthday), "time" (days, months or years in
    their order: Travel, Baby's First Year) or "subject" (no chronology: Pets, Fashion, the styles). Without one, "time"."""
    found = looks().get(slug or "", {}).get("reading", "time")
    return found if found in READINGS else "time"


@lru_cache(maxsize=64)
def metrics(font, uppercase):
    """(ascent, descent) in em of what this name will need: capitals only, or letters with ascenders and descenders."""
    from apps.rendering.text import font_files

    face = ImageFont.truetype(str(font_files()[font]), 1000)
    top = face.getbbox("H" if uppercase else "Hdhkl", anchor="ls")[1]
    bottom = face.getbbox("H" if uppercase else "gjpqy", anchor="ls")[3]
    return round(-top / 1000 + 0.01, 3), round(max(bottom, 0) / 1000 + 0.01, 3)


def own_cover(slug):
    """The cover layout a look keeps for itself (Wedding: the bridal one), or ""."""
    return looks().get(slug or "", {}).get("cover", "")


def own_covers(slug):
    """Every cover layout a look keeps: its own first (the one on Make it yours), then the other arrangements of it
    (`more_covers`), of which the photograph picks the one whose words stand on its calmest parts."""
    page = looks().get(slug or "", {})
    return [page["cover"], *page.get("more_covers", [])] if page.get("cover") else []


def cover_words(slug, language="en"):
    """The words a look's own cover shows until the magazine has its own (Wedding: the lines of the sample cover). They are
    English: in another language every place has a line of that language instead (languages.json, `cover`), true of any
    magazine, so that no English is ever left on such a cover, whether the Writer wrote it, could not, or was not asked."""
    from .languages import get_language

    words = dict(looks().get(slug or "", {}).get("cover_words", {}))
    if language == "en":
        return words
    theirs = get_language(language)
    said = lambda slot, line: theirs.label(line) if theirs.label(line) != line or not any(c.isalpha() for c in line) else theirs.cover.get(slot, "")
    return {slot: said(slot, line) for slot, line in words.items()}


def accent(slug):
    """The look's own colour for everything the design sets in its accent (the drop cap, subheadings, a Top tip), the same on
    every page whatever colours the examples its pages were drawn from had; "" keeps the design's. `accents` in
    its look.json: the colour, then at most two alternatives."""
    found = looks().get(slug or "", {}).get("accents") or []
    return found[0] if found else ""


def accents(slug):
    """The look's accent and its alternatives, for titles that follow the colour of a photograph."""
    return tuple(looks().get(slug or "", {}).get("accents") or ())


def coloured(colour):
    """Neither white, black nor grey: a colour of its own."""
    channels = rgb(colour)
    return max(channels) - min(channels) > 40


def kept_covers():
    """Cover layouts that belong to one look: no other magazine gets them."""
    return {cover for slug in looks() for cover in own_covers(slug)}


def own_layouts(slug):
    """Inside layouts a look keeps for itself (Wedding: its stories and galleries), in the order of its list."""
    return list(looks().get(slug or "", {}).get("layouts", []))


def only_with_subject(slug):
    """A look's pages drawn for one subject (Wedding: the music, with its violin), dealt only when a photograph shows it."""
    return set(looks().get(slug or "", {}).get("only_with_subject", []))


def accessories(slug):
    """The cut-out things of a look's table (Wedding: shoes, earrings...), in the art/ of its folder: the pages
    with a place for one take them in turn."""
    return list(looks().get(slug or "", {}).get("accessories", []))


def dress_accessories(pages, slug):
    """Every place for an accessory in the magazine (`pages`: [Page]) gets one of the look's, each once while there are others:
    never one the magazine already shows (the rings of the contents), the first ones first. A page already given one keeps
    it, so a page made again elsewhere does not change the others."""
    from apps.layouts import registry
    pool = accessories(slug)
    shown, wanting = [], []
    for page in pages:
        for e in registry.get_template(page.content.template_id).elements:
            if e.type != "art":
                continue
            if not e.pool:
                shown.append(e.src)
            elif page.content.art.get(e.id) in pool:
                shown.append(page.content.art[e.id])
            else:
                wanting.append((page, e))
    for page, e in wanting:
        if not pool:
            continue
        pick = min(pool, key=lambda a: (shown.count(a), pool.index(a)))
        page.content.art = {**page.content.art, e.id: pick}
        shown.append(pick)


def kept_layouts():
    """Inside layouts that belong to one look: no other magazine gets them."""
    return {i for page in looks().values() for i in page.get("layouts", [])}


def masthead(slug):
    """The look's own setting for the name on the cover, ready for the resolver; {} keeps the template's."""
    found = looks().get(slug or "", {}).get("masthead")
    if not found:
        return {}
    uppercase = bool(found.get("uppercase"))
    ascent, descent = metrics(found["font"], uppercase)
    return {"font": found["font"], "uppercase": uppercase, "tracking": found.get("tracking", 0),
            "color": found.get("color"), "even": True, "ascent": ascent, "descent": descent}


def _luminance(rgb):
    def channel(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(one, two):
    a, b = sorted((_luminance(one), _luminance(two)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def rgb(hex_colour):
    hex_colour = hex_colour.lstrip("#")
    return tuple(int(hex_colour[i:i + 2], 16) for i in (0, 2, 4))


def legible(colour, beneath):
    """How well a colour reads on a busy background: its contrast with the patches beneath it, leaving out the worst
    tenth (a few dark windows behind a light title do no harm; half the title on them does)."""
    seen = sorted(contrast(rgb(colour), patch) for patch in beneath)
    return seen[len(seen) // 10]


def shade_for(beneath):
    """The shade behind a title that no colour can make readable: the photograph's own tone there, made deep."""
    if isinstance(beneath[0], (int, float)):
        beneath = [beneath]
    tone = [sum(c) / len(beneath) for c in zip(*beneath)]
    light = max(*tone, 1)
    return "#" + "".join(f"{round((c / light) ** 3 * min(light, DEEP)):02X}" for c in tone)      # ** 3: richer, not grey


def readable(preferred, beneath):
    """The preferred colour when it can be read on `beneath` (the colours of the patches under the text, or one colour),
    otherwise white or ink, whichever reads better."""
    if not beneath:
        return preferred
    if isinstance(beneath[0], (int, float)):
        beneath = [beneath]
    for colour in (preferred, WHITE, INK):
        if legible(colour, beneath) >= READABLE:
            return colour
    return max((WHITE, INK), key=lambda c: legible(c, beneath))


def patches(image, box, across=12, down=4):
    """The colours of `box` (0..1: left, top, right, bottom) of an image, as a grid of small patches, each its average."""
    w, h = image.size
    part = image.convert("RGB").crop((int(box[0] * w), int(box[1] * h), max(int(box[2] * w), int(box[0] * w) + 1),
                                      max(int(box[3] * h), int(box[1] * h) + 1)))
    small = part.resize((across, down), Image.Resampling.BOX)
    return [small.getpixel((x, y)) for y in range(down) for x in range(across)]


def photo_tone(asset_id, box):
    """The colours of part of a photograph of the library, from its small working copy."""
    from apps.library.importer import derived_path

    try:
        image = _thumb(str(derived_path(asset_id, "thumb")))
    except (OSError, ValueError):
        return None
    return patches(image, box)


def thumb(path):
    """An image, opened once and kept: the small copies of photos, the blank sample covers."""
    return _thumb(path)


@lru_cache(maxsize=256)
def _thumb(path):
    with Image.open(path) as image:
        return image.convert("RGB").copy()


HORIZON_EDGE = 14       # 0..255: how much brighter one side of a straight line across the picture must be than the other


def horizon(asset_id):
    """Where the horizon of a photograph of the library stands, 0..1 from the top, from its small working copy; None when
    it has no clear, level one (the sky and the land or the sea meet in a straight line across the whole picture)."""
    from apps.library.importer import derived_path

    try:
        return _horizon(str(derived_path(asset_id, "thumb")))
    except (OSError, ValueError):
        return None


@lru_cache(maxsize=512)
def _horizon(path):
    import numpy as np

    grey = np.asarray(_thumb(path).convert("L"), dtype=float)
    height = grey.shape[0]
    if height < 20:
        return None

    def line(part):
        rows = np.convolve(part.mean(axis=1), np.ones(3) / 3, mode="same")
        edge = np.abs(np.diff(rows))
        low, high = int(height * 0.15), int(height * 0.85)
        at = low + int(np.argmax(edge[low:high]))
        return at, edge[at]

    halves = [line(grey[:, :grey.shape[1] // 2]), line(grey[:, grey.shape[1] // 2:])]
    (a, strong_a), (b, strong_b) = halves
    if min(strong_a, strong_b) < HORIZON_EDGE or abs(a - b) > height * 0.03:   # not clear, or not level
        return None
    return (a + b + 1) / 2 / height
