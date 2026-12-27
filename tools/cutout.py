"""Cuts a thing photographed on white out of its background, as an accessory of a look (art of the design).

    python tools/cutout.py <photo> <name> [--design editorial_classic] [--source "<url> (<licence>)"] [--tolerance 18] [--whiten | --key] [--shadow]

The white reached from the edges of the photograph becomes transparent (white inside the thing, a pearl or a ring's light,
stays), its edge is softened by a pixel, the picture is trimmed to the thing and at most 1600 pixels wide or high (a large
accessory, cut by the page's edges, still prints sharp), and saved
as editorial_templates/<design>/art/<name>.png. --source is written to that folder's credits.json; the sides where the
photograph itself cut the thing (a bow tie's strap running out of it) go to edges.json, so a page lays that side on its
own edge, the picture mirrored if need be. Then add <name>.png to
the look's "accessories" in editorial_templates/looks/<look>/look.json: the pages with a place for one take it in turn.
--whiten first brightens a cream or light grey backdrop to white (each colour scaled by the photograph's edges); --key takes
away the backdrop's own colour instead, for a white thing on grey (a card; with --whiten it is brightened after); --shadow lays a soft shadow under the thing,
so a white one still shows on a white page.
Runs on the host: only Pillow and NumPy."""
import argparse
import json
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent.parent / "editorial_templates"
LARGEST = 1600


def background(rgb, tolerance, paper=None):
    """The near-white pixels reached from the edges, walking only over near-white ones (or, given `paper`, over those of
    that colour)."""
    h, w, _ = rgb.shape
    if paper is None:
        light = (rgb.min(axis=2) >= 255 - tolerance) & (rgb.max(axis=2) - rgb.min(axis=2) <= tolerance)
    else:
        light = np.abs(rgb.astype(int) - paper).max(axis=2) <= tolerance
    seen = np.zeros((h, w), bool)
    queue = deque((y, x) for y in range(h) for x in (0, w - 1) if light[y, x])
    queue.extend((y, x) for x in range(w) for y in (0, h - 1) if light[y, x])
    for y, x in queue:
        seen[y, x] = True
    while queue:
        y, x = queue.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and light[ny, nx] and not seen[ny, nx]:
                seen[ny, nx] = True
                queue.append((ny, nx))
    return seen


def the_thing(solid, rgb, step=4):
    """Of what is not backdrop, the thing itself: the largest piece and those near its size, never a pale patch left by a
    backdrop that was not quite white (a shadow, a vignette). Worked out on a smaller copy, `step` pixels a cell."""
    small, tone = solid[::step, ::step], rgb[::step, ::step].min(axis=2)
    h, w = small.shape
    label = np.zeros((h, w), int)
    pieces = []
    for y0 in range(h):
        for x0 in range(w):
            if not small[y0, x0] or label[y0, x0]:
                continue
            label[y0, x0] = len(pieces) + 1
            queue, cells = deque([(y0, x0)]), []
            while queue:
                y, x = queue.popleft()
                cells.append((y, x))
                for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                    if 0 <= ny < h and 0 <= nx < w and small[ny, nx] and not label[ny, nx]:
                        label[ny, nx] = label[y0, x0]
                        queue.append((ny, nx))
            ys, xs = zip(*cells)
            pieces.append((len(cells), float(tone[ys, xs].mean())))
    if not pieces:
        return solid
    largest = max(size for size, _ in pieces)
    kept = [0] + [i + 1 for i, (size, pale) in enumerate(pieces)
                  if size == largest or (size >= largest * 0.1 and pale < 225)]
    keep = np.isin(label, kept) & small
    return solid & np.kron(keep, np.ones((step, step), bool))[:solid.shape[0], :solid.shape[1]]


def backdrop(rgb):
    """The colour of the photograph's edges."""
    return np.median(np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]]).astype(float), axis=0)


def whitened(rgb):
    """The photograph with the colour of its edges (the backdrop) brought to white."""
    paper = backdrop(rgb)
    return np.clip(rgb.astype(float) * (255 / np.maximum(paper, 1)), 0, 255).astype(np.uint8)


def shadowed(out, strength=0.22):
    """The cut-out thing over a soft grey shadow, a little below it."""
    pad = max(8, out.width // 40)
    canvas = Image.new("RGBA", (out.width + pad * 2, out.height + pad * 2), (0, 0, 0, 0))
    shade = Image.new("RGBA", canvas.size, (60, 60, 60, 0))
    mask = Image.new("L", canvas.size, 0)
    mask.paste(out.getchannel("A").point(lambda v: int(v * strength)), (pad, pad + pad // 2))
    shade.putalpha(mask.filter(ImageFilter.GaussianBlur(pad / 2)))
    canvas.alpha_composite(shade)
    canvas.alpha_composite(out, (pad, pad))
    return canvas


def cut_sides(solid, share=0.01):
    """The sides of the photograph the thing runs out of."""
    rows, cols = solid.shape
    found = {"left": solid[:, 0], "right": solid[:, -1], "top": solid[0], "bottom": solid[-1]}
    return [side for side, line in found.items() if line.sum() > share * len(line)]


def cut(photo, tolerance=18, whiten=False, key=False, shadow=False, sides=None):
    """The thing cut out (RGBA). Given a list as `sides`, the sides the photograph cut it on are added to it."""
    image = Image.open(photo).convert("RGB")
    image.thumbnail((LARGEST * 2, LARGEST * 2))
    rgb = np.asarray(image)
    if key:                                             # the backdrop's colour away first, then (if asked) brightened
        solid = the_thing(~background(rgb, tolerance, backdrop(rgb)), rgb)
    if whiten:
        rgb = whitened(rgb)
        image = Image.fromarray(rgb)
    if not key:
        solid = the_thing(~background(rgb, tolerance), rgb)
    if sides is not None:
        sides.extend(cut_sides(solid))
    alpha = Image.fromarray(np.where(solid, 255, 0).astype(np.uint8))
    alpha = alpha.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(1))     # no white fringe, a soft edge
    out = image.convert("RGBA")
    out.putalpha(alpha)
    out = out.crop(alpha.point(lambda v: 255 if v > 8 else 0).getbbox())
    out.thumbnail((LARGEST, LARGEST))
    return shadowed(out) if shadow else out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("photo")
    parser.add_argument("name")
    parser.add_argument("--design", default="editorial_classic")
    parser.add_argument("--source", default="")
    parser.add_argument("--tolerance", type=int, default=18)
    parser.add_argument("--whiten", action="store_true")
    parser.add_argument("--key", action="store_true")
    parser.add_argument("--shadow", action="store_true")
    args = parser.parse_args()
    folder = ROOT / args.design / "art"
    name = args.name.removesuffix(".png")
    target = folder / f"{name}.png"
    sides = []
    cut(args.photo, args.tolerance, args.whiten, args.key, args.shadow, sides).save(target, optimize=True)
    edges = folder / "edges.json"
    found = json.loads(edges.read_text(encoding="utf-8")) if edges.exists() else {}
    found.pop(target.name, None)
    if sides:
        found[target.name] = sides
    if found or edges.exists():
        edges.write_text(json.dumps(found, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.source:
        credits = folder / "credits.json"
        found = json.loads(credits.read_text(encoding="utf-8")) if credits.exists() else {}
        found[target.name] = f"{args.source}, cut out"
        credits.write_text(json.dumps(found, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(target)


if __name__ == "__main__":
    main()
