r"""Draws the party things behind the present of Birthday's Toast (our own drawing, transparent): bunting, balloons, a hat,
a party blower and a few stars.

    .venv\Scripts\python tools\party.py editorial_templates\looks\birthday\art\birthday_party.png
"""
import math
import sys

from PIL import Image, ImageDraw, ImageFilter

W, H, S = 80, 44, 36                    # mm, and dots a millimetre while drawing (half as many are kept)
RED, PINK, GOLD, TEAL, BLUE, ORANGE = (239, 71, 111), (255, 143, 168), (255, 209, 102), (47, 185, 163), (79, 134, 232), (247, 140, 75)


def lit(c, k):
    return tuple(int(v * k) if k < 1 else int(v + (255 - v) * (k - 1)) for v in c) + (255,)


class Page:
    def __init__(self):
        self.im = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))

    def layer(self):
        im = Image.new("RGBA", self.im.size, (0, 0, 0, 0))
        return im, ImageDraw.Draw(im)

    def put(self, im, shadow=0.16):
        shade = Image.new("RGBA", im.size, (40, 25, 40, 0))
        shade.putalpha(im.getchannel("A").point(lambda v: int(v * shadow)).filter(ImageFilter.GaussianBlur(0.5 * S)))
        self.im.alpha_composite(shade, (int(0.3 * S), int(0.6 * S)))
        self.im.alpha_composite(im)


def dots(points):
    return [(x * S, y * S) for x, y in points]


def balloon(page, x, y, r, colour, foot):
    im, d = page.layer()
    d.line(dots([(x + math.sin(t / 5) * 0.5 + (foot[0] - x) * t / 30, y + r * 1.25 + (foot[1] - y - r * 1.25) * t / 30) for t in range(31)]), fill=(150, 140, 140, 255), width=int(0.16 * S))
    d.polygon(dots([(x, y + r * 1.12), (x - r * 0.16, y + r * 1.36), (x + r * 0.16, y + r * 1.36)]), fill=lit(colour, 0.8))
    for i in range(60, 0, -1):          # round: darker at its edge, the light falling from the upper left
        k = i / 60
        cx, cy = x - r * 0.3 * (1 - k), y - r * 0.36 * (1 - k)
        d.ellipse((*dots([(cx - r * k, cy - r * 1.18 * k)])[0], *dots([(cx + r * k, cy + r * 1.18 * k)])[0]), fill=lit(colour, 0.84 + 0.62 * (1 - k)))
    shine = Image.new("RGBA", im.size, (255, 255, 255, 0))
    ImageDraw.Draw(shine).ellipse((*dots([(x - r * 0.58, y - r * 0.78)])[0], *dots([(x - r * 0.26, y - r * 0.3)])[0]), fill=(255, 255, 255, 170))
    im.alpha_composite(shine.filter(ImageFilter.GaussianBlur(0.25 * S)))
    page.put(im)


def hat(page, x, y, w, h, turn):
    im, d = page.layer()
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).polygon(dots([(x, y - h), (x - w / 2, y), (x - w / 4, y + 0.9), (x, y + 1.2), (x + w / 4, y + 0.9), (x + w / 2, y)]), fill=255)
    for i in range(-3, 9):
        a = y + 2 - i * h / 5.2
        d.polygon(dots([(x - w, a), (x + w, a - w * 0.9), (x + w, a - w * 0.9 - h / 5.2), (x - w, a - h / 5.2)]), fill=lit((TEAL, GOLD, RED)[i % 3], 1))
    side = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(side).polygon(dots([(x, y - h), (x + w * 0.12, y + 1.2), (x + w / 2, y)]), fill=(40, 20, 40, 45))
    im.alpha_composite(side.filter(ImageFilter.GaussianBlur(0.3 * S)))
    im.putalpha(mask)
    d = ImageDraw.Draw(im)
    for i in range(22):                 # its pompon
        a = i * 2 * math.pi / 22
        d.line(dots([(x, y - h), (x + 2.1 * math.cos(a), y - h + 2.1 * math.sin(a))]), fill=lit(PINK, 0.95 + 0.3 * (i % 2)), width=int(0.42 * S))
    page.put(im.rotate(turn, Image.Resampling.BICUBIC, center=dots([(x, y)])[0]))


def blower(page, x, y, turn):
    im, d = page.layer()
    d.polygon(dots([(x - 12, y - 0.5), (x - 7.5, y - 1.1), (x - 7.5, y + 1.1), (x - 12, y + 0.5)]), fill=lit(GOLD, 0.92))
    for i in range(7):
        d.rectangle((*dots([(x - 7.5 + i * 1.3, y - 1.1)])[0], *dots([(x - 7.5 + (i + 1) * 1.3, y + 1.1)])[0]), fill=lit((BLUE, GOLD)[i % 2], 1))
    for i in range(420):                # the end still rolled up
        t = i / 420
        a, r = -math.pi * 0.5 - (1 - t) * math.pi * 4.4 + math.pi, 0.7 + 2.3 * t
        cx, cy = x + 1.6 + r * math.cos(a), y + 1.1 - 3 + r * math.sin(a)
        d.ellipse((*dots([(cx - 0.42, cy - 0.42)])[0], *dots([(cx + 0.42, cy + 0.42)])[0]), fill=lit((BLUE, GOLD)[int(t * 16) % 2], 1))
    page.put(im.rotate(turn, Image.Resampling.BICUBIC, center=dots([(x, y)])[0]))


def bunting(page, a, b, sag, count):
    im, d = page.layer()
    at = lambda t: (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t + sag * 4 * t * (1 - t))
    for i in range(count):
        t0, t1 = (i + 0.1) / count, (i + 0.9) / count
        p, q = at(t0), at(t1)
        m = ((p[0] + q[0]) / 2 - (q[1] - p[1]) * 0.9, (p[1] + q[1]) / 2 + (q[0] - p[0]) * 1.12)
        colour = (RED, GOLD, TEAL, PINK, BLUE, ORANGE)[i % 6]
        d.polygon(dots([p, q, m]), fill=lit(colour, 1))
        d.polygon(dots([((p[0] + q[0]) / 2, (p[1] + q[1]) / 2), q, m]), fill=lit(colour, 0.92))
    d.line(dots([at(t / 80) for t in range(81)]), fill=(120, 105, 95, 255), width=int(0.28 * S))
    page.put(im)


def star(page, x, y, r, colour, turn):
    im, d = page.layer()
    pts = [(x + (r if i % 2 == 0 else r * 0.46) * math.sin(turn + i * math.pi / 5), y - (r if i % 2 == 0 else r * 0.46) * math.cos(turn + i * math.pi / 5)) for i in range(10)]
    for i in range(10):                 # folded like foil
        d.polygon(dots([(x, y), pts[i], pts[(i + 1) % 10]]), fill=lit(colour, 1.2 if i % 2 else 0.92))
    page.put(im)


def main():
    page = Page()
    bunting(page, (1, 1.2), (79, 1.2), 5, 13)
    balloon(page, 20.5, 19.5, 5.6, BLUE, (17, 43))
    balloon(page, 11, 21.5, 6.2, RED, (16, 43))
    balloon(page, 17, 28.5, 4.9, GOLD, (16.5, 43.5))
    hat(page, 65, 37.5, 11.5, 17, -14)
    blower(page, 57, 41, 8)
    for x, y, r, colour, turn in ((29, 15.5, 1.9, GOLD, 0.2), (54, 16.5, 1.5, PINK, 0.5), (73.5, 15, 2, GOLD, 0.35), (27.5, 38, 1.4, TEAL, 0.1), (4, 37, 1.6, PINK, 0.4), (75.5, 30, 1.4, BLUE, 0.2)):
        star(page, x, y, r, colour, turn)
    page.im.resize((W * S // 2, H * S // 2), Image.Resampling.LANCZOS).save(sys.argv[1], optimize=True)


if __name__ == "__main__":
    main()
