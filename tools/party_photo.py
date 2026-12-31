"""The party things of Birthday, cut out of one photograph of a table (a gift, a cup, straws and confetti on white), so that
every piece on the page is real, with its own shadow: art/birthday_present.png, birthday_cup.png, birthday_shower.png (the
accessories a page takes in turn) and birthday_confetti.png (the contents page, 210 x 297 mm with the bleed).

    .venv\\Scripts\\python tools\\party_photo.py <photo> [--out <folder>]

The places are those of the photograph at 1568 pixels wide. Runs on the host: only Pillow and NumPy."""
import argparse
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ART = Path(__file__).resolve().parent.parent / "editorial_templates" / "looks" / "birthday" / "art"
TABLE = np.array([242.0, 238.0, 239.0])         # the white of the table in the photograph
WIDE = 1568


def cut(photo, box, solid=(), out=(), faint=0.025):
    """A part of the photograph without its table: the darker than the table, the less see-through, so shadows stay soft.
    `solid`: outlines that are whole (white parts of a thing are not the table); `out`: outlines left out."""
    k = photo.width / WIDE
    part = photo.crop([round(v * k) for v in box]).resize((2 * (box[2] - box[0]), 2 * (box[3] - box[1])), Image.Resampling.LANCZOS)

    def outlines(shapes, inside, soft):
        mask = Image.new("L", part.size, 255 - inside)
        for shape in shapes:
            ImageDraw.Draw(mask).polygon([(2 * (x - box[0]), 2 * (y - box[1])) for x, y in shape], fill=inside)
        return np.asarray(mask.filter(ImageFilter.GaussianBlur(soft)), float) / 255

    rgb = np.clip(np.asarray(part, float) / TABLE, 0, 1)
    whole = outlines(solid, 255, 1.2)
    alpha = np.clip((1 - rgb.min(axis=2) - faint) / (1 - faint), 0, 1) * outlines(out, 0, 3)
    h, w = alpha.shape
    y, x = np.mgrid[:h, :w]
    alpha = np.maximum(alpha * np.clip(np.minimum.reduce([x, y, w - 1 - x, h - 1 - y]) / 40, 0, 1), whole)
    colour = np.where(whole[..., None] > 0.5, rgb, (rgb - 1 + alpha[..., None]) / np.maximum(alpha[..., None], 1e-3))
    return Image.fromarray((np.dstack([np.clip(colour, 0, 1), alpha]) * 255).round().astype("uint8"), "RGBA")


def turned(piece, degrees, scale=1.0):
    """Turned and resized with its colours weighed by how much they cover, so that no edge darkens; trimmed to the thing."""
    p = np.asarray(piece, float).copy()
    p[..., :3] *= p[..., 3:] / 255
    size = [max(1, round(v * scale)) for v in piece.size]
    p = np.dstack([np.asarray(Image.fromarray(p[..., i].astype("float32")).resize(size, Image.Resampling.LANCZOS)
                              .rotate(degrees, Image.Resampling.BICUBIC, expand=True)) for i in range(4)])
    alpha = np.clip(p[..., 3:], 0, 255)
    p = np.dstack([np.clip(p[..., :3] * 255 / np.maximum(alpha, 1), 0, 255), alpha])
    found = Image.fromarray(p.round().astype("uint8"), "RGBA")
    return found.crop(found.getchannel("A").point(lambda v: 255 if v > 10 else 0).getbbox())


def circle(x, y, r, n=40):
    return [(x + r * np.cos(t), y + r * np.sin(t)) for t in np.linspace(0, 2 * np.pi, n, endpoint=False)]


def only(photo, box, shapes, thing=False):
    """Just what stands inside these outlines, whole: all of it (`thing`), or what is not the white of the table."""
    k = photo.width / WIDE
    part = photo.crop([round(v * k) for v in box]).resize((2 * (box[2] - box[0]), 2 * (box[3] - box[1])), Image.Resampling.LANCZOS)
    rgb = np.clip(np.asarray(part, float) / TABLE, 0, 1)
    mask = Image.new("L", part.size, 0)
    for shape in shapes:
        ImageDraw.Draw(mask).polygon([(2 * (x - box[0]), 2 * (y - box[1])) for x, y in shape], fill=255)
    alpha = np.asarray(mask.filter(ImageFilter.GaussianBlur(1.2)), float) / 255
    if not thing:
        alpha = alpha * np.clip((rgb.max(axis=2) - rgb.min(axis=2) - 0.14) / 0.1, 0, 1)      # paper and foil have a colour, the table and its shadows none
    return turned(Image.fromarray((np.dstack([rgb, alpha]) * 255).round().astype("uint8"), "RGBA"), 0)


# single confetti (x, y, radius) and the rounds of those that lie together
SINGLE = {"pink": [(565, 259, 47), (50, 857, 45), (355, 1243, 47), (272, 2155, 46), (1244, 312, 54), (1048, 122, 48)],
          "gold": [(632, 1457, 48), (153, 1472, 48), (115, 928, 44), (1480, 1203, 51)]}
GROUPS = {"heap": [(1370, 460, 50), (1446, 498, 50), (1404, 536, 50), (1501, 536, 50), (1459, 414, 50), (1435, 510, 62)],
          "pair": [(1275, 534, 50), (1271, 564, 49), (1285, 627, 48), (1326, 670, 48)],
          "three": [(1010, 1357, 48), (991, 1398, 47), (1027, 1445, 44)]}


def confetti(photo):
    def around(rounds):
        shapes = [circle(*r) for r in rounds]
        xs, ys = [x for s in shapes for x, _ in s], [y for s in shapes for _, y in s]
        return only(photo, (max(0, int(min(xs)) - 4), max(0, int(min(ys)) - 4), min(WIDE, int(max(xs)) + 4), int(max(ys)) + 4), shapes)
    return {name: [around([(x, y, r + 3)]) for x, y, r in places] for name, places in SINGLE.items()}, {name: around(s) for name, s in GROUPS.items()}


def lay(page, piece, x, y, lift=0):
    """`piece` with its middle at (x, y) of the page, cut by the page's edges; `lift`: how soft and far its shadow falls, px."""
    at = (round(x - piece.width / 2), round(y - piece.height / 2))
    if lift:
        dark = Image.new("L", page.size)
        dark.paste(piece.getchannel("A").point(lambda v: v * 0.3), (at[0] + round(lift * 0.6), at[1] - round(lift * 0.6)))
        shade = Image.new("RGBA", page.size, (60, 40, 45, 0))
        shade.putalpha(dark.filter(ImageFilter.GaussianBlur(lift)))
        page.alpha_composite(shade)
    sheet = Image.new("RGBA", page.size)
    sheet.paste(piece, at)
    page.alpha_composite(sheet)


def present(photo):
    piece = cut(photo, (880, 1280, 1568, 2100), solid=[[(1181.5, 1475), (1513.5, 1825), (1292, 2028.5), (967, 1684), (982, 1641)]],
                out=[[(870, 1270), (1070, 1270), (1002, 1304), (960, 1345), (930, 1355), (870, 1385)], circle(1538, 1290, 18),
                     [(1455, 1335), (1575, 1335), (1575, 1490), (1455, 1490)],
                     [(1160, 1960), (1230, 1960), (1296, 2033), (1330, 1995), (1340, 2060), (1160, 2080)]])
    return turned(piece, 38)


def cup(photo, single, groups):
    body = [(88, 1643), (92, 1632), (120, 1605), (180, 1565), (250, 1527), (310, 1502), (340, 1492), (352, 1494), (354, 1504), (350, 1515), (480, 1817),
            (476, 1830), (455, 1850), (420, 1875), (385, 1893), (350, 1906), (318, 1928), (303, 1922), (105, 1651)]
    straws = [[(775, 1495), (794, 1498), (620, 2163), (601, 2159)], [(829, 1501), (848, 1504), (649, 2167), (631, 2163)]]
    page = Image.new("RGBA", (1465, 974))
    lay(page, turned(only(photo, (590, 1480, 860, 2180), straws, True), -52), 700, 520, 14)
    lay(page, turned(only(photo, (80, 1480, 490, 1940), [body], True), 62), 800, 640, 30)
    for piece, x, y, a in ((single["gold"][0], 250, 840, 20), (single["pink"][0], 130, 600, 70), (groups["pair"], 1210, 250, 60),
                           (single["pink"][3], 330, 420, 10), (single["gold"][1], 1130, 845, 0)):
        lay(page, turned(piece, a), x, y, 6)
    return page


def shower(single, groups):
    page = Image.new("RGBA", (1465, 974))
    for piece, x, y, a, s in ((single["pink"][1], 1010, 560, 30, 1.3), (groups["heap"], 690, 600, 200, 1.35), (groups["pair"], 330, 560, 20, 1.3), (groups["three"], 960, 690, 40, 1.3),
                              (single["pink"][5], 480, 790, 200, 1.3), (single["gold"][3], 640, 830, 60, 1.2), (single["pink"][0], 130, 760, 0, 1.3), (single["gold"][0], 230, 810, 50, 1.3),
                              (single["gold"][3], 1180, 500, 0, 1.3), (single["pink"][4], 1180, 800, 0, 1.3), (single["pink"][5], 130, 430, 90, 1.3),
                              (single["gold"][2], 480, 380, 40, 1.3), (groups["three"], 860, 270, 200, 1.2), (single["pink"][3], 1330, 690, 40, 1.3)):
        lay(page, turned(piece, a, s), x, y, 8)
    return page


def contents(single, groups, dpi=220):
    """Confetti fallen over the white of the contents page (mm, bleed of 3): thick in two corners, thinner away from them, never
    under the words. The photographs of the page lie over it."""
    k = dpi / 25.4
    page = Image.new("RGBA", (round(216 * k), round(303 * k)))
    words = [(88, 10, 201, 52), (176, 0, 201, 12), (10, 92, 82, 203), (190, 283, 201, 292)]       # title and date, running head, list, folio
    rng, laid = random.Random(12), []
    pieces = [(p, 1) for p in single["pink"] * 3 + single["gold"] * 5]
    size = 11.0 / (2 * 47 * 2)                    # a confetti of eleven millimetres
    big = [(groups["heap"], 84, 24, 75), (groups["three"], 86, 70, 10), (groups["pair"], 6, 236, 0), (groups["heap"], 10, 284, 10),
           (groups["pair"], 86, 268, 200), (groups["three"], 207, 40, 90)]
    for p, x, y, a in big:
        lay(page, turned(p, a, size * k), (x + 3) * k, (y + 3) * k, 7)
        laid.append((x, y, 11))
    # middle, spread, how many; those under the photographs show only where they come out
    where = [(84, 0, 11, 60, 40), (87, 170, 5, 50, 7), (206, 26, 8, 30, 9), (4, 262, 12, 45, 24), (55, 290, 50, 7, 14), (130, 0, 45, 3, 4)]
    for cx, cy, sx, sy, many in where:
        placed = 0
        for _ in range(6000):
            if placed == many:
                break
            x, y = cx + rng.uniform(-sx, sx), cy + (abs(rng.gauss(0, sy)) if cy == 0 else rng.uniform(-sy, sy))
            much = rng.uniform(0.65, 1.15)
            r = 5.8 * much
            if not (-3 < x < 213 and -3 < y < 300) or any(a - r < x < c + r and b - r < y < d + r for a, b, c, d in words):
                continue
            if any((x - u) ** 2 + (y - v) ** 2 < (0.62 * (r + q)) ** 2 for u, v, q in laid):
                continue
            lay(page, turned(rng.choice(pieces)[0], rng.uniform(0, 360), size * k * much), (x + 3) * k, (y + 3) * k, 7)
            laid.append((x, y, r))
            placed += 1
    return page


def main():
    ask = argparse.ArgumentParser()
    ask.add_argument("photo")
    ask.add_argument("--out", default=str(ART))
    given = ask.parse_args()
    photo, out = Image.open(given.photo).convert("RGB"), Path(given.out)
    single, groups = confetti(photo)
    for name, piece in (("present", present(photo)), ("cup", cup(photo, single, groups)), ("shower", shower(single, groups)), ("confetti", contents(single, groups))):
        piece.save(out / f"birthday_{name}.png", optimize=True)
        print(name, piece.size)


if __name__ == "__main__":
    main()
