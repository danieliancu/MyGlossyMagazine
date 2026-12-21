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


def cover_words(slug):
    """The words a look's own cover shows until the magazine has its own (Wedding: the lines of the sample cover)."""
    return dict(looks().get(slug or "", {}).get("cover_words", {}))


NAMES = {"Pink": (194, 2, 85), "Rose": (232, 140, 160), "Red": (190, 30, 40), "Orange": (230, 110, 30), "Gold": (200, 160, 60),
         "Yellow": (240, 205, 40), "Green": (40, 130, 70), "Teal": (20, 130, 130), "Blue": (30, 90, 190), "Navy": (20, 35, 80),
         "Purple": (110, 50, 150), "Brown": (120, 75, 40), "Black": (20, 20, 20), "Grey": (128, 128, 128), "White": (250, 250, 250)}


def coloured(colour):
    """Neither white, black nor grey: a colour of its own."""
    channels = rgb(colour)
    return max(channels) - min(channels) > 40


def colour_name(slug, colour=""):
    """What the cover's own colour is called in the Edit menu: the look's word for it (Wedding: Pink), else the nearest of
    a few plain names."""
    named = (looks().get(slug or "", {}).get("masthead") or {}).get("color_name")
    if named or not colour:
        return named or "Colour"
    r, g, b = rgb(colour)
    return min(NAMES, key=lambda n: sum((x - y) ** 2 for x, y in zip((r, g, b), NAMES[n])))


def kept_covers():
    """Cover layouts that belong to one look: no other magazine gets them."""
    return {page["cover"] for page in looks().values() if page.get("cover")}


def masthead(slug):
    """The look's own setting for the name on the cover, ready for the resolver; {} keeps the template's."""
    found = looks().get(slug or "", {}).get("masthead")
    if not found:
        return {}
    uppercase = bool(found.get("uppercase"))
    ascent, descent = metrics(found["font"], uppercase)
    return {"font": found["font"], "uppercase": uppercase, "tracking": found.get("tracking", 0),
            "color": found.get("color"), "even": bool(found.get("even")), "ascent": ascent, "descent": descent}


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
