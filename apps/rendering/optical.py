"""Spacing of the letters in a heading by eye instead of by the font's tables.

The font puts every letter in a box of fixed width. The eye does not see the boxes, it sees the white between two shapes.
Both are measured here on the drawn letters, for any pair, without a list of special cases:

- the white between them: all the pairs of a heading are brought towards the same amount (A and V come closer);
- the nearest distance between them in any direction: where two feet almost touch, as in RA, the letters are moved apart;
- letters that already stand at the usual distance are not pulled apart to even out the white: two straight sides, as in UR,
  would otherwise drift away from each other beside open letters such as L and A;
- two sides that run side by side leave a band of white as wide at the top as at the foot. Measured row by row it looks
  narrow, but the eye sees a gap. Between two slants, as in AV, VA or WA, the band is kept no wider than BAND; between two
  straight stems without serifs, as in IN or NE, no wider than STEMS times the distance of the other letters of the heading.
"""
from functools import lru_cache

import numpy as np
from django.conf import settings
from PIL import Image, ImageDraw, ImageFont

from .text import advances, font_files

EM = 400                # size at which the shapes are measured
REACH = 0.13            # em: white deeper than this inside a letter (the bowl of c, under an r) is not seen as a gap
STRENGTH = 0.85         # 0 keeps the font's spacing, 1 makes the white exactly equal
MOST = 0.14             # em: the largest change to one pair for the sake of even white
NEAREST = 0.045         # em: letters nearer than this in any direction are moved apart, unless the whole heading is that dense,
SHARE = 0.5             # and so are those nearer than this part of what is usual in the heading
BAND = 0.18            # em: the widest band of white kept between two slanted sides that run side by side
SLANT = 0.2             # em: a side whose white changes this much from top to foot is slanted
PARALLEL = 0.12         # em: two sides run side by side when the white between them changes less than this
STEMS = 1.5             # two straight stems side by side: at most this many times the usual distance of the other letters
FARTHEST = 2.0          # nor any pair whose white is mostly open air (W e, T o): its nearest points at most this many times the usual
WEB = {"BodoniModa": "bodonimoda/BodoniModa.woff2"}      # what the browser draws the site's headings with


@lru_cache(maxsize=32)
def _font(name, weight):
    path = settings.FONT_DIR / WEB[name] if name in WEB else font_files()[name]
    font = ImageFont.truetype(str(path), EM, layout_engine=ImageFont.Layout.BASIC)
    try:
        axes = font.get_variation_axes()
    except OSError:                    # a font of one weight only
        axes = []
    if axes and axes[0]["name"] == b"Weight":
        font.set_variation_by_axes([min(max(weight, axes[0]["minimum"]), axes[0]["maximum"])])
    return font


@lru_cache(maxsize=1024)
def _sides(name, weight, letter):
    """The white left of the ink and right of it in every row of the letter's own box, in em; None without any ink."""
    font = _font(name, weight)
    wide, pad = font.getlength(letter), EM // 2
    image = Image.new("L", (int(wide) + 2 * pad, EM * 3 // 2))
    ImageDraw.Draw(image).text((pad, EM), letter, font=font, fill=255, anchor="ls")
    ink = np.asarray(image) > 127
    empty = ~ink.any(axis=1)
    if empty[:EM].all():
        return None
    left = np.where(empty, np.inf, ink.argmax(axis=1) - pad)
    right = np.where(empty, np.inf, wide - (ink.shape[1] - ink[:, ::-1].argmax(axis=1) - pad))
    return left / EM, right / EM


def _facing(a, b):
    """For every step up or down, in em: the narrowest place between the two shapes across that step."""
    steps = np.arange(-EM // 4, EM // 4 + 1, 2)
    rows = len(a)
    return steps / EM, np.array([(a[max(0, -s):rows - max(0, s)] + b[max(0, s):rows - max(0, -s)]).min() for s in steps])


@lru_cache(maxsize=4096)
def _pair(name, weight, one, two):
    """(white seen between two letters, the narrowest places between them, the band between two sides that run side by
    side or None, whether those sides are slanted) at plain widths."""
    first, second = _sides(name, weight, one), _sides(name, weight, two)
    if first is None or second is None:
        return None
    a, b = first[1], second[0]
    edge_a, edge_b = a[np.isfinite(a)].min(), b[np.isfinite(b)].min()
    top = max(np.flatnonzero(np.isfinite(side[:EM]))[0] for side in (a, b))      # the height both have, down to the line
    white = np.minimum(a[top:EM], edge_a + REACH) + np.minimum(b[top:EM], edge_b + REACH)
    across = a[top:EM] + b[top:EM]
    slanted = np.ptp(a[top:EM]) > SLANT and np.ptp(b[top:EM]) > SLANT
    straight = np.ptp(a[top:EM]) < SLANT and np.ptp(b[top:EM]) < SLANT
    band = float(across.min()) if np.ptp(across) < PARALLEL and (slanted or straight) else None
    return float(white.mean()), _facing(a, b), band, bool(slanted)


def _distance(facing, change):
    """The nearest distance between the two shapes in any direction."""
    steps, across = facing
    return float(np.hypot(np.maximum(across + change, 0), steps).min())


def _apart(facing, distance):
    """The smallest change that keeps the two shapes this far from each other."""
    steps, across = facing
    near = np.abs(steps) < distance
    if not near.any():                                             # never this near, whatever the change: no limit
        return float("-inf")
    return float((np.sqrt(distance ** 2 - steps[near] ** 2) - across[near]).max())


@lru_cache(maxsize=512)
def spacing(text, weight=500, name="BodoniModa", tracking=0):
    """The change after every letter, in em, against the font's plain widths. It takes the place of the font's kerning.
    `tracking` is added to every letter by whoever draws the heading; here it only tells how near the letters really are."""
    plain = [advances(c, name)[0] for c in text]
    change = [kerned - width for kerned, width in zip(advances(text, name), plain)]
    pairs = [(i, _pair(name, weight, *text[i:i + 2])) for i in range(len(text) - 1) if text[i].isalnum() and text[i + 1].isalnum()]
    pairs = [(i, pair) for i, pair in pairs if pair]               # beside a space, a hyphen or an apostrophe the font decides
    if len(pairs) > 1:
        even = float(np.median([white + change[i] for i, (white, *_) in pairs]))       # the heading keeps its own tone
        usual = float(np.median([_distance(facing, change[i] + tracking) for i, (_, facing, *_) in pairs]))
        least = min(max(NEAREST, SHARE * usual), usual)
        for i, (white, facing, band, slanted) in pairs:
            wish = change[i] + min(max((even - white - change[i]) * STRENGTH, -MOST), MOST)
            if wish > change[i]:                                   # further apart, but never beyond the usual distance
                wish = max(change[i], min(wish, _apart(facing, usual) - tracking))
            if band is not None and slanted:                       # two slants side by side: the band is closed in
                wish = min(wish, BAND - band)
            change[i] = max(wish, _apart(facing, least) - tracking)
        # a diagonal or an overhang leaves a deep open triangle that counts as white, but the eye measures the nearest points
        for i, (_, facing, band, _) in pairs:
            if band is None and _distance(facing, change[i] + tracking) > FARTHEST * usual:
                closer = _apart(facing, FARTHEST * usual) - tracking
                change[i] = closer if np.isfinite(closer) else change[i]
        # two straight stems side by side: measured against the letters around them, once those have their place
        others = [_distance(facing, change[i] + tracking) for i, (_, facing, band, _) in pairs if band is None]
        if others:
            widest = STEMS * float(np.median(others))
            for i, (_, facing, band, slanted) in pairs:
                if band is not None and not slanted and band + change[i] + tracking > widest:
                    change[i] = max(widest - band - tracking, _apart(facing, least) - tracking)
    return [round(c, 4) for c in change]
