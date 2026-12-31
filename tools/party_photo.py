"""The party things of Birthday, cut out of one photograph of a table (a gift, a cup, straws and confetti on white), so that
every piece on the page is real, with its own shadow: art/birthday_present.png, birthday_cup.png, birthday_shower.png (the
accessories a page takes in turn) and birthday_table.png (the back cover and the contents page, 210 x 297 mm
with the bleed).

    .venv\\Scripts\\python tools\\party_photo.py <photo> [--out <folder>]

The places are those of the photograph at 1568 pixels wide. Runs on the host: only Pillow and NumPy."""
import argparse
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
    page = Image.new("RGBA", (1465, 1318))        # 100 x 90 mm: the cup upside down, its foot under the large photograph above it
    for piece, x, y, a in ((groups["pair"], 1090, 420, 60), (single["pink"][0], 180, 420, 70)):
        lay(page, turned(piece, a, 1.2), x, y, 6)
    lay(page, turned(only(photo, (80, 1480, 490, 1940), [body], True), 152, 1.4), 640, 625, 30)
    for piece, x, y, a in ((single["gold"][0], 185, 1130, 20), (single["pink"][3], 110, 800, 10), (single["gold"][1], 1085, 1150, 0)):
        lay(page, turned(piece, a, 1.2), x, y, 6)
    return page


def shower(single, groups):
    page = Image.new("RGBA", (1465, 974))
    for piece, x, y, a, s in ((single["pink"][1], 1010, 560, 30, 1.3), (groups["heap"], 690, 600, 200, 1.35), (groups["pair"], 330, 560, 20, 1.3), (groups["three"], 960, 690, 40, 1.3),
                              (single["pink"][5], 480, 790, 200, 1.3), (single["gold"][3], 640, 830, 60, 1.2), (single["pink"][0], 130, 760, 0, 1.3), (single["gold"][0], 230, 810, 50, 1.3),
                              (single["gold"][3], 1180, 500, 0, 1.3), (single["pink"][4], 1180, 800, 0, 1.3), (single["pink"][5], 130, 430, 90, 1.3),
                              (single["gold"][2], 480, 380, 40, 1.3), (groups["three"], 860, 270, 200, 1.2), (single["pink"][3], 1330, 690, 40, 1.3)):
        lay(page, turned(piece, a, s), x, y, 8)
    return page


def table(photo, single, groups, dpi=220):
    """The back cover and the contents page (mm, bleed of 3): the cake, the gift, the cup, the straws and confetti, large, lying under the photographs
    and seen in the white round and between them, and running out of the page."""
    k = dpi / 25.4
    page = Image.new("RGBA", (round(216 * k), round(303 * k)))

    def put(piece, x, y, wide, turn=0, lift=9):
        """`wide`: millimetres the piece measures across before it is turned."""
        lay(page, turned(piece, turn, wide * k / piece.width), (x + 3) * k, (y + 3) * k, lift)

    rim = [(735, 557), (640, 585), (520, 662), (440, 755), (393, 860), (376, 960), (385, 1080), (420, 1175), (505, 1262), (565, 1310), (680, 1352), (800, 1363),
           (905, 1346), (985, 1309), (1078, 1235), (1143, 1140), (1180, 1030), (1191, 915), (1172, 815), (1115, 705), (1020, 620), (935, 585), (850, 566)]
    for _ in range(3):                            # rounded: every corner cut, three times
        rim = [((a * x + b * u) / 4, (a * y + b * v) / 4) for (x, y), (u, v) in zip(rim, rim[1:] + rim[:1]) for a, b in ((3, 1), (1, 3))]
    cake = only(photo, (366, 547, 1201, 1373), [rim], True)
    cream = np.asarray(cake, float) / 255               # its cream a little deeper than the paper it lies on
    cream[..., :3] = cream[..., :3] ** 1.2 * [0.985, 0.965, 0.93]
    cake = Image.fromarray((cream * 255).round().astype("uint8"), "RGBA")
    straws = only(photo, (590, 1480, 860, 2180), [[(775, 1495), (794, 1498), (620, 2163), (601, 2159)], [(829, 1501), (848, 1504), (649, 2167), (631, 2163)]], True)
    body = [(88, 1643), (92, 1632), (120, 1605), (180, 1565), (250, 1527), (310, 1502), (340, 1492), (352, 1494), (354, 1504), (350, 1515), (480, 1817),
            (476, 1830), (455, 1850), (420, 1875), (385, 1893), (350, 1906), (318, 1928), (303, 1922), (105, 1651)]
    glass = only(photo, (80, 1480, 490, 1940), [body], True)
    box = only(photo, (960, 1470, 1520, 2035), [[(1181.5, 1475), (1513.5, 1825), (1292, 2028.5), (967, 1684), (982, 1641)]], True)
    pink, gold, heap, pair, three = single["pink"], single["gold"], groups["heap"], groups["pair"], groups["three"]
    dot = 19                                      # a confetti of nineteen millimetres
    for piece, x, y, wide, turn in (
            (heap, 24, 14, 46, 20), (pink[0], 58, 10, dot, 0), (gold[0], 78, 20, dot, 40), (pink[4], 9, 44, dot, 70), (gold[3], 22, 60, dot, 0),
            (pink[2], 3, 78, dot, 30), (pair, 200, 178, 30, 0), (pink[3], 187, 160, dot, 0), (gold[1], 104, 285, dot, 0), (pink[1], 121, 276, dot, 20)):
        put(piece, x, y, wide, turn, 6)
    put(cake, 176, 40, 146, 0, 16)
    put(straws, 42, 203, 66, 42)
    put(glass, 37, 257, 88, 100, 14)
    put(box, 180, 262, 116, 180, 16)
    return page


def main():
    ask = argparse.ArgumentParser()
    ask.add_argument("photo")
    ask.add_argument("--out", default=str(ART))
    given = ask.parse_args()
    photo, out = Image.open(given.photo).convert("RGB"), Path(given.out)
    single, groups = confetti(photo)
    for name, piece in (("present", present(photo)), ("cup", cup(photo, single, groups)), ("shower", shower(single, groups)), ("table", table(photo, single, groups))):
        piece.save(out / f"birthday_{name}.png", optimize=True)
        print(name, piece.size)


if __name__ == "__main__":
    main()
