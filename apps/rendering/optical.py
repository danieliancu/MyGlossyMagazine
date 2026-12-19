"""Spacing of the letters in a heading by eye instead of by the font's tables.

The font puts every letter in a box of fixed width. The eye does not see the boxes, it sees the white between two shapes:
round and slanted letters look further apart than straight ones, and thin serifs almost touch while their stems stand wide.
Here the white between every two letters is measured on their drawn shapes, and all the pairs of a heading are brought
towards the same amount of it.
"""
from functools import lru_cache

import numpy as np
from django.conf import settings
from PIL import Image, ImageDraw, ImageFont

EM = 400                # size at which the shapes are measured
REACH = 0.13            # em: white deeper than this inside a letter (the bowl of c, under an r) is not seen as a gap
NEAREST = 0.035         # em: no two letters come closer than this at any height
SMOOTH = 0.02           # em: a hairline keeps its neighbour away a little above and below itself too
STRENGTH = 0.85         # 0 keeps the font's spacing, 1 makes the white exactly equal
MOST = 0.06             # em: the largest change to one pair
FACES = {"bodoni": "bodonimoda/BodoniModa.woff2"}      # the very file the browser draws with


@lru_cache(maxsize=32)
def _font(face, weight):
    font = ImageFont.truetype(str(settings.FONT_DIR / FACES[face]), EM, layout_engine=ImageFont.Layout.BASIC)
    font.set_variation_by_axes([weight])
    return font


@lru_cache(maxsize=1024)
def _sides(face, weight, letter):
    """(white left of the ink, white right of it) for every row, in pixels inside the letter's own box, and the box's width."""
    font = _font(face, weight)
    wide, pad = font.getlength(letter), EM // 2
    image = Image.new("L", (int(wide) + 2 * pad, EM * 3 // 2))
    ImageDraw.Draw(image).text((pad, EM), letter, font=font, fill=255, anchor="ls")
    ink = np.asarray(image) > 127
    empty = ~ink.any(axis=1)
    left = np.where(empty, np.inf, ink.argmax(axis=1) - pad)
    right = np.where(empty, np.inf, wide - (ink.shape[1] - ink[:, ::-1].argmax(axis=1) - pad))
    return left, right, wide


def _near(side):
    """The side with every edge carried a little up and down."""
    reach = int(SMOOTH * EM)
    return np.min([np.roll(side, step) for step in range(-reach, reach + 1, 2)], axis=0)


def _band(sides):
    """The rows a letter fills, from its top to the baseline: tails below the line do not set the rhythm."""
    rows = np.flatnonzero(np.isfinite(sides[0][:EM]))
    return rows[0] if len(rows) else EM


def _pair(face, weight, one, two):
    """(the white seen between two letters in em, how much closer they may come) with the font's own widths."""
    a, b = (_sides(face, weight, letter) for letter in (one, two))
    reach = REACH * EM
    edge_a, edge_b = a[1][np.isfinite(a[1])].min(), b[0][np.isfinite(b[0])].min()
    top = max(_band(a), _band(b))                                   # the height both of them have
    rows = slice(top, EM)
    white = np.minimum(a[1][rows], edge_a + reach) + np.minimum(b[0][rows], edge_b + reach)
    return white.mean() / EM, (_near(a[1]) + _near(b[0])).min() / EM - NEAREST


@lru_cache(maxsize=256)
def spacing(text, weight=500, face="bodoni"):
    """The change after every letter, in em, against the font's plain widths (without its kerning)."""
    pairs = [(i, *_pair(face, weight, *text[i:i + 2])) for i in range(len(text) - 1) if not text[i:i + 2].count(" ")]
    change = [0.0] * len(text)
    if len(pairs) < 2:
        return change
    even = float(np.median([white for _, white, _ in pairs]))       # the heading keeps its own tone, light or dense
    for i, white, room in pairs:
        wish = min(max((even - white) * STRENGTH, -MOST), MOST)
        change[i] = round(float(max(wish, -room)), 4)
    return change
