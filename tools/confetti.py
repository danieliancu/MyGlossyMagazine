r"""Draws the confetti behind the contents of Birthday (our own drawing, transparent), away from the words of the page:
thrown in a few handfuls, thick where they fell and thin around, the rest of the page left clean, with two streamers.

    .venv\Scripts\python tools\confetti.py editorial_templates\looks\birthday\art\birthday_confetti.png [seed]
"""
import math
import random
import sys

from PIL import Image, ImageDraw, ImageFilter

random.seed(int(sys.argv[2]) if len(sys.argv) > 2 else 5)
DOT, FINE, BLEED = 220 / 25.4, 3, 3                      # dots a millimetre; drawn three times finer; the page with its bleed
COLOURS = ["#FFD166", "#F2B632", "#EF476F", "#FF8FA8", "#2FB9A3", "#8ADBC9", "#4F86E8", "#F78C4B"]
# the places of the words, in mm of the page: the title and its date, the running head, the folio, the rows of the list
WORDS = [(92, 12, 198, 51), (120, 4, 200, 12), (176, 284, 200, 294)] + [(12, 94 + 26 * k, 79, 94 + 26 * k + 17.5) for k in range(7)]
# (where a handful fell, how far it spread across and down, how many)
HANDFULS = [((203, 14), (9, 26), 34), ((84, 40), (8, 20), 20), ((150, 1), (26, 5), 12), ((84, 205), (6, 16), 13), ((22, 284), (26, 11), 38), ((5, 200), (5, 26), 9)]
STRAY = 12


def rgb(colour):
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def lit(colour, k):
    return tuple(int(v * k) if k < 1 else int(v + (255 - v) * (k - 1)) for v in colour) + (255,)


def lay(page, layer, x, y):
    """A piece on the page, with its soft shadow; x, y: its top left corner, in dots."""
    shade = Image.new("RGBA", layer.size, (30, 20, 30, 0))
    shade.putalpha(layer.getchannel("A").point(lambda v: int(v * 0.22)).filter(ImageFilter.GaussianBlur(DOT * 0.35)))
    for one, dx, dy in ((shade, round(0.22 * DOT), round(0.45 * DOT)), (layer, 0, 0)):
        whole = Image.new("RGBA", one.size, (0, 0, 0, 0))
        box = (max(x + dx, 0), max(y + dy, 0), min(x + dx + one.width, page.width), min(y + dy + one.height, page.height))
        if box[2] > box[0] and box[3] > box[1]:
            whole = one.crop((box[0] - x - dx, box[1] - y - dy, box[2] - x - dx, box[3] - y - dy))
            page.alpha_composite(whole, box[:2])


def piece(size, kind, colour):
    n = int(size * 2.6 * DOT * FINE)
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d, c, u, tilt, base = ImageDraw.Draw(im), n / 2, size * DOT * FINE / 2, random.uniform(0.35, 1), rgb(colour)
    if kind == "dot":
        d.ellipse((c - u, c - u * tilt, c + u, c + u * tilt), fill=base + (255,))
    elif kind == "strip":
        w = u * 0.36
        pts = [(c - u, c - w), (c, c - w * 1.35), (c + u, c - w), (c + u, c + w), (c, c + w * 0.7), (c - u, c + w)]
        d.polygon(pts, fill=base + (255,))
        d.polygon(pts[1:5], fill=lit(base, 1.28))
    else:
        w = u * 0.72
        d.polygon([(c - w, c - w * tilt), (c + w, c - w * tilt), (c + w, c + w * tilt), (c - w, c + w * tilt)], fill=base + (255,))
        d.polygon([(c - w, c - w * tilt), (c + w, c - w * tilt), (c - w, c + w * tilt)], fill=lit(base, 1.22))
    return im.rotate(random.uniform(0, 360), Image.Resampling.BICUBIC).resize((n // FINE, n // FINE), Image.Resampling.LANCZOS)


def streamer(page, path, colour, turns, wide, thick):
    """A paper streamer uncoiling along `path` (points in mm): loops that open and close, its inside darker than its outside."""
    base, steps, points = rgb(colour), 2600, []
    for i in range(steps + 1):
        a = i / steps
        at = a * (len(path) - 1)
        k = min(int(at), len(path) - 2)
        p = [path[min(max(k + j, 0), len(path) - 1)] for j in (-1, 0, 1, 2)]
        t = at - k                                        # a smooth line through the points (Catmull-Rom)
        x, y = (0.5 * (2 * p[1][n] + (p[2][n] - p[0][n]) * t + (2 * p[0][n] - 5 * p[1][n] + 4 * p[2][n] - p[3][n]) * t * t
                       + (3 * p[1][n] - p[0][n] - 3 * p[2][n] + p[3][n]) * t ** 3) for n in (0, 1))
        turn = 2 * math.pi * turns * (a + 0.035 * math.sin(a * 9))
        r = wide * (0.72 + 0.28 * math.sin(a * 7 + 1))
        points.append((x + r * math.cos(turn), y + 0.62 * r * math.sin(turn), math.sin(turn)))
    s = DOT * 2
    left, top = min(p[0] for p in points) - 3, min(p[1] for p in points) - 3
    size = [int((max(p[n] for p in points) + 3 - low) * s) for n, low in ((0, left), (1, top))]
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for x, y, depth in points:
        w = thick * (0.62 + 0.38 * abs(depth)) * s / 2       # narrow where the paper turns
        X, Y = (x - left) * s, (y - top) * s
        d.ellipse((X - w * 0.55, Y - w, X + w * 0.55, Y + w), fill=lit(base, 0.84 + 0.36 * (depth + 1) / 2))
    im = im.resize((size[0] // 2, size[1] // 2), Image.Resampling.LANCZOS)
    lay(page, im, round((left + BLEED) * DOT), round((top + BLEED) * DOT))


def main():
    page = Image.new("RGBA", (round(216 * DOT), round(303 * DOT)), (0, 0, 0, 0))
    streamer(page, [(80, -6), (86, 14), (83, 34), (87, 56), (84, 82), (88, 104), (97, 122)], "#EF476F", 15, 4.6, 1.5)
    streamer(page, [(-5, 236), (5, 250), (6, 268), (16, 285), (40, 290), (66, 289), (90, 292), (112, 301)], "#2FB9A3", 17, 4.6, 1.5)
    placed = []

    def put(x, y, size):
        if any(a - size * 0.62 < x < c + size * 0.62 and b - size * 0.62 < y < d + size * 0.62 for a, b, c, d in WORDS) \
                or any(math.hypot(x - a, y - b) < (size + s) * 0.42 for a, b, s in placed):      # they may lie a little over each other
            return False
        placed.append((x, y, size))
        im = piece(size, random.choices(["dot", "strip", "square"], [3, 4, 3])[0], random.choice(COLOURS))
        lay(page, im, round((x + BLEED) * DOT) - im.width // 2, round((y + BLEED) * DOT) - im.height // 2)
        return True

    for (x, y), (across, down), count in HANDFULS:
        done = tries = 0
        while done < count and tries < 4000:
            tries += 1
            done += put(random.gauss(x, across), random.gauss(y, down), min(max(random.lognormvariate(1.05, 0.38), 1.4), 6.2))
    done = 0
    while done < STRAY:
        done += put(random.uniform(0, 210), random.uniform(0, 297), random.uniform(1.6, 3.4))
    page.save(sys.argv[1], optimize=True)


if __name__ == "__main__":
    main()
