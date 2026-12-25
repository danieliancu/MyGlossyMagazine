"""Proposes the boxes of an example page: the photographs, the blocks of words and the round badges, measured on the picture.

The example is stretched over our page (420 x 297 mm for a spread) and read on a grid of one millimetre: a cell where nearly
every pixel differs from the paper is part of a photograph; a cell with a few dark pixels is part of a text. Photographs are
then measured to a fraction of a millimetre on their edges. For each block of words the lines are counted and measured, which
tells a title from a standfirst, running text, a caption or a folio, and gives its alignment and whether it is grey.
It is a first draft: the owner corrects it in the lab, and the character of the words (italic or upright) is read by eye.
"""
import re
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

PX = 4                       # pixels per millimetre the picture is read at
INK = 38                     # how far from the paper a pixel must be to count
PHOTO_FILL = 0.9             # share of a cell's pixels that differ from the paper in a photograph
MIN_PHOTO_MM = 15
SMALL_MM = 4.2               # lines of running text measure less than this, even on a soft scan
TEXT_MIN = 0.015


def _picture(path, width_mm, height_mm):
    with Image.open(path) as image:
        picture = ImageOps.exif_transpose(image).convert("RGB")
    return np.asarray(picture.resize((width_mm * PX, height_mm * PX), Image.Resampling.LANCZOS)).astype(np.int16)


def _paper(pixels):
    """The colour of the paper: the usual colour of the light pixels."""
    flat = pixels.reshape(-1, 3)
    light = flat[flat.sum(axis=1) > np.percentile(flat.sum(axis=1), 60)]
    return np.median(light, axis=0)


def _local_paper(luminance):
    """The brightness of the paper around every millimetre: the lightest cells within 12 mm. A scan is rarely even: it is
    darker towards the fold and at the edges, and its white is a little yellow."""
    h, w = luminance.shape
    blocks = luminance.reshape(h // PX, PX, w // PX, PX).transpose(0, 2, 1, 3).reshape(h // PX, w // PX, PX * PX)
    cells = np.percentile(blocks, 75, axis=2)        # not the brightest pixel: a scan has specks
    light = cells.copy()
    for d in range(1, 13, 2):                      # a 25 mm window, grown in steps
        grown = light.copy()
        for x, y in ((d, 0), (-d, 0), (0, d), (0, -d)):
            grown = np.maximum(grown, np.roll(np.roll(light, y, axis=0), x, axis=1))
        light = grown
    # Inside a large dark photograph the lightest cell near by is still dark: paper is never much darker than the page's own.
    light = np.maximum(light, np.percentile(cells, 90) - 45)
    return np.kron(light, np.ones((PX, PX)))


def _ink(pixels):
    """(ink, paper): pixels that are not paper (darker than the paper near them, or coloured), and pixels that are surely
    paper (as light and as plain as it)."""
    luminance = pixels.mean(axis=2)
    chroma = pixels.max(axis=2) - pixels.min(axis=2)
    light = luminance >= np.percentile(luminance, 90)
    paper_chroma = float(np.median(chroma[light])) if light.any() else 0
    below = _local_paper(luminance) - luminance
    return (below > INK) | (chroma - paper_chroma > 45), (below < 24) & (chroma - paper_chroma < 22)


def _cells(mask):
    """Share of marked pixels in every millimetre cell."""
    h, w = mask.shape
    return mask.reshape(h // PX, PX, w // PX, PX).mean(axis=(1, 3))


def _shift_or(mask, dx, dy):
    out = mask.copy()
    for x in range(-dx, dx + 1):
        for y in range(-dy, dy + 1):
            out |= np.roll(np.roll(mask, y, axis=0), x, axis=1)
    return out


def _shift_and(mask, d):
    out = mask.copy()
    for x in range(-d, d + 1):
        for y in range(-d, d + 1):
            out &= np.roll(np.roll(mask, y, axis=0), x, axis=1)
    return out


def _regions(mask):
    """The 4-connected regions of a grid: [(cells as (rows, cols) arrays)]."""
    seen = np.zeros_like(mask, dtype=bool)
    h, w = mask.shape
    found = []
    for start in zip(*np.nonzero(mask)):
        if seen[start]:
            continue
        seen[start] = True
        queue, rows, cols = deque([start]), [], []
        while queue:
            r, c = queue.popleft()
            rows.append(r)
            cols.append(c)
            for nr, nc in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                if 0 <= nr < h and 0 <= nc < w and mask[nr, nc] and not seen[nr, nc]:
                    seen[nr, nc] = True
                    queue.append((nr, nc))
        found.append((np.array(rows), np.array(cols)))
    return found


def _edge(profile, start, end, rising):
    """Where along a profile the share of photograph pixels crosses one half, near a cell edge: in pixels."""
    start, end = max(start, 0), min(end, len(profile))
    for i in range(start, end) if rising else range(end - 1, start - 1, -1):
        if profile[i] >= 0.5:
            return i if rising else i + 1
    return None


def _refine(ink, top, left, bottom, right):
    """The edges of a photograph to a quarter of a millimetre, from the pixels around the edges of its cells."""
    t, l, b, r = top * PX, left * PX, bottom * PX, right * PX
    inner = ink[t:b, l:r]
    cols = ink[t + PX:b - PX, :].mean(axis=0) if b - t > 2 * PX else inner.mean(axis=0)
    rows = ink[:, l + PX:r - PX].mean(axis=1) if r - l > 2 * PX else inner.mean(axis=1)
    l2 = _edge(cols, l - 2 * PX, l + 2 * PX, True)
    r2 = _edge(cols, r - 2 * PX, r + 2 * PX, False)
    t2 = _edge(rows, t - 2 * PX, t + 2 * PX, True)
    b2 = _edge(rows, b - 2 * PX, b + 2 * PX, False)
    return [(v if v is not None else d) / PX for v, d in ((t2, t), (l2, l), (b2, b), (r2, r))]


def _core(plain, t, l, b, r):
    """The rectangle of a photograph without what clings to its sides: a dark line along the edge of the scan, a shadow."""
    for _ in range(3):
        picture = ~plain[t:b, l:r]
        if picture.size == 0:
            return None
        cols, rows = picture.mean(axis=0), picture.mean(axis=1)
        keep_c, keep_r = np.nonzero(cols > 0.55)[0], np.nonzero(rows > 0.55)[0]
        if not len(keep_c) or not len(keep_r):
            return None
        t, b, l, r = t + keep_r[0], t + keep_r[-1] + 1, l + keep_c[0], l + keep_c[-1] + 1
    return t, l, b, r


def _letters(patch):
    """Whether a patch is not a photograph but large black type on the paper (the letters of a title, its large quotation
    marks): hardly any colour, and almost only very dark or very light pixels."""
    lum = patch.mean(axis=2)
    chroma = (patch.max(axis=2) - patch.min(axis=2)).mean()
    middle = ((lum > 70) & (lum < 190)).mean()
    small = patch.shape[0] * patch.shape[1] < (40 * PX) ** 2
    # or a small grey patch without any colour: the shadow of the fold, a mark of the scan
    return chroma < 15 and middle < 0.25 or chroma < 6 and small


def _upright(mask, also=None):
    """Words set at a slant, as on a badge, turned level: the turn at which their lines stand most clearly apart. `also`: a
    second mask of the same words, turned alike; then both are returned."""
    from PIL import Image

    picture = Image.fromarray(mask.astype(np.uint8) * 255)
    best, chosen, angle = -1.0, mask, 0
    for a in range(-24, 25, 2):
        turned = np.asarray(picture.rotate(a, resample=Image.BILINEAR)) > 127
        score = float((turned.sum(axis=1).astype(float) ** 2).sum())
        if score > best:
            best, chosen, angle = score, turned, a
    if also is None:
        return chosen
    return chosen, np.asarray(Image.fromarray(also.astype(np.uint8) * 255).rotate(angle, resample=Image.BILINEAR)) > 127


def _capitals(piece, lines):
    """Whether the lines are set in capitals, as on the badge: capitals fill their lines from top to bottom, small
    letters leave the top to the few that rise. Most of the lines decide."""
    votes = []
    for t, b in lines:
        profile = piece[t:b].mean(axis=1)
        third = max(len(profile) // 3, 1)
        middle = profile[third:2 * third].mean() if len(profile) > third else 0
        if middle:
            votes.append(bool(profile[:third].mean() > 0.6 * middle))
    return bool(votes) and sum(votes) * 2 > len(votes)


def _badge_words(pixels, top, left, side):
    """The words inside a round badge, measured as the example sets them: {title_pt, title_upper, text_pt} (sizes in points,
    from the height of the capitals or the distance between lines), or {} when nothing reads there."""
    r = side / 2
    cy, cx = (top + r) * PX, (left + r) * PX
    yy, xx = np.mgrid[0:pixels.shape[0], 0:pixels.shape[1]]
    near = (np.abs(yy - cy) < r * PX) & (np.abs(xx - cx) < r * PX)
    dist = np.hypot(yy - cy, xx - cx)
    ring = near & (dist > 0.75 * r * PX) & (dist < 0.92 * r * PX)
    if not ring.any():
        return {}
    paper = np.median(pixels[ring].reshape(-1, 3), axis=0)
    t, b, l, rr = int(cy - 0.8 * r * PX), int(cy + 0.8 * r * PX), int(cx - 0.8 * r * PX), int(cx + 0.8 * r * PX)
    inside = (np.hypot(yy[t:b, l:rr] - cy, xx[t:b, l:rr] - cx) < 0.8 * r * PX)
    apart = np.abs(pixels[t:b, l:rr].astype(int) - paper).max(axis=2)
    # the lines by a strict measure, the weight of the type as a black one on white paper is read (INK of the contrast)
    bright = apart[inside] > np.percentile(apart[inside], 90)
    colours = (paper, np.median(pixels[t:b, l:rr][inside][bright].reshape(-1, 3), axis=0))
    letters, ink = _upright((apart > 60) & inside, (apart > max(INK / 255 * np.percentile(apart[inside], 98), 20)) & inside)
    lines = [(a, z) for a, z in _lines(letters) if z - a >= PX]
    # words are a few lines, each small beside the badge: one large patch is a round thing in a photograph, not a badge
    if len(lines) < 2 or max(z - a for a, z in lines) / PX > 0.3 * side:
        return {}
    heights = [(z - a) / PX for a, z in lines]
    big = max(heights)
    title = [ln for ln, h in zip(lines, heights) if h > 0.75 * big]
    rest = [ln for ln, h in zip(lines, heights) if h <= 0.75 * big and ln[0] > title[-1][0]]
    a, z = title[0]
    band = letters[a:z]
    profile = band.mean(axis=1)
    third = max(len(profile) // 3, 1)
    # capitals fill their lines from top to bottom; small letters leave the top to the few that rise
    upper = bool(profile[:third].mean() > 0.6 * profile[third:2 * third].mean()) if profile[third:2 * third].mean() else False
    title_mm = (z - a) / PX
    found = {"title_upper": upper, "title_face": (*_weight(ink, title), title_mm, colours),
             "title_pt": round(title_mm / (0.7 if upper else 0.95) / 0.3528, 1), "title_lines": len(title)}
    if rest:                                      # how heavy and how slanted the words under the title are set
        found["text_face"] = (*_weight(ink, rest), float(np.median([(z - a) / PX for a, z in rest])), colours)
    if len(rest) >= 2:
        pitch = (rest[-1][0] - rest[0][0]) / (len(rest) - 1) / PX
        found.update(text_pt=round(pitch / 1.3 / 0.3528, 1), text_lines=len(rest))
    elif rest:
        found.update(text_pt=round((rest[0][1] - rest[0][0]) / PX / 0.95 / 0.3528, 1), text_lines=1)
    return found


def _ridges(pixels):
    """Pixels lighter than those a millimetre to either side (upright gaps) and above and below (level gaps): on a small scan
    the white line between two photographs is a pixel wide and never quite as white as the paper."""
    lum = pixels.mean(axis=2)
    o = PX
    side = np.pad(lum, ((0, 0), (o, o)), mode="edge")
    level = np.pad(lum, ((o, o), (0, 0)), mode="edge")
    upright = (lum > np.maximum(side[:, :-2 * o], side[:, 2 * o:]) + 10) & (lum > 140)
    across = (lum > np.maximum(level[:-2 * o], level[2 * o:]) + 10) & (lum > 140)
    return upright, across


def _ring_scores(img, r, off, angles):
    """How round and even a patch of colour of radius r (in cells) centred on every cell is: the share of the circle where
    the colour just inside is the patch's own and the colour just outside is another."""
    h, w = img.shape[:2]
    pad = int(r + off + 2)
    big = np.pad(img, ((pad, pad), (pad, pad), (0, 0)), mode="edge")

    def ring(radius):
        return np.stack([big[pad + int(round(radius * np.sin(a))):pad + h + int(round(radius * np.sin(a))),
                             pad + int(round(radius * np.cos(a))):pad + w + int(round(radius * np.cos(a)))] for a in angles])
    inner, outer = ring(r - off), ring(r + off)
    mean = inner.mean(axis=0)
    score = ((np.abs(inner - mean).max(axis=3) < 28) & (np.abs(inner - outer).max(axis=3) > 40)).mean(axis=0)
    score[(mean.max(axis=2) - mean.min(axis=2) < 30) & (mean.min(axis=2) < 215)] = 0   # a badge is in colour, or white
    return score


def _white(mm, cy, cx, r):
    """A white badge on the photographs: white all round just inside its edge (its words are then read, or it is none)."""
    angles = np.linspace(0, 2 * np.pi, 48, endpoint=False)
    h, w = mm.shape[:2]
    ys = np.clip(np.round(cy + (r - 2) * np.sin(angles)).astype(int), 0, h - 1)
    xs = np.clip(np.round(cx + (r - 2) * np.cos(angles)).astype(int), 0, w - 1)
    return bool((mm[ys, xs].min(axis=1) > 215).mean() > 0.75)


def _badges(pixels):
    """Round badges of one colour (a Top tip) laid over the photographs: [(top, left, side)] in millimetres. Looked for on a
    grid of 2 mm, then to the millimetre; only of the size a badge has, so that a round lantern in a photograph is not one."""
    found = []
    h, w = pixels.shape[0] // PX, pixels.shape[1] // PX
    mm = pixels[:h * PX, :w * PX].astype(np.float32).reshape(h, PX, w, PX, 3).mean(axis=(1, 3))
    coarse = mm[:h // 2 * 2, :w // 2 * 2].reshape(h // 2, 2, w // 2, 2, 3).mean(axis=(1, 3))
    angles = np.linspace(0, 2 * np.pi, 24, endpoint=False)
    candidates = []
    for r in range(6, 14):                                         # 12 to 26 mm across the radius
        score = _ring_scores(coarse, r, 1, angles)
        for y, x in zip(*np.nonzero(score >= 0.6)):
            candidates.append((float(score[y, x]), y * 2, x * 2, r * 2))
    candidates.sort(reverse=True)
    fine = np.linspace(0, 2 * np.pi, 36, endpoint=False)
    for _, y, x, r in candidates[:12]:
        if any(abs(y - fy) < fr and abs(x - fx) < fr for fy, fx, fr in found):
            continue
        t, l = max(y - r - 8, 0), max(x - r - 8, 0)
        crop = mm[t:y + r + 9, l:x + r + 9]
        tried = []
        for rr in range(r - 2, r + 3):
            score = _ring_scores(crop, rr, 1.5, fine)
            cy, cx = np.unravel_index(score.argmax(), score.shape)
            tried.append((float(score[cy, cx]), t + cy, l + cx, rr))
        tried = [b for b in tried if b[3] >= 12]
        # a badge of colour stands out clearly; a white one less (its thin line is lost at a millimetre), when white within
        best = max([b for b in tried if b[0] >= 0.78] or [b for b in tried if b[0] >= 0.6 and _white(mm, *b[1:])] or [None],
                   key=lambda b: b[0] if b else 0)
        if best:
            found.append(best[1:])
    return [(cy - r, cx - r, 2 * r) for cy, cx, r in found]


def _cut(plain, t, l, b, r, depth=0, gaps=None):
    """Photographs set a thin white gap apart, one region on the grid: cut along the gaps, across then down, again and again
    (the cut a page reader makes). Each piece is a photograph when hardly anything in it is paper."""
    gaps = gaps or (plain, plain)
    core = _core(plain, t, l, b, r)
    if core is None:
        return []
    t, l, b, r = core
    if depth < 8:
        for axis in (1, 0):                            # a gap from top to bottom, then one from side to side
            profile = gaps[0 if axis == 1 else 1][t:b, l:r].mean(axis=0 if axis == 1 else 1)
            gap = profile > 0.6
            runs, start = [], None
            for i, g in enumerate(list(gap) + [False]):
                if g and start is None:
                    start = i
                elif not g and start is not None:
                    if start > 6 * PX and i < len(gap) - 6 * PX:     # inside, with a photograph on both sides
                        runs.append((start, i))
                    start = None
            if runs:
                a, z = max(runs, key=lambda run: run[1] - run[0])
                if axis == 1:
                    return _cut(plain, t, l, b, l + a, depth + 1, gaps) + _cut(plain, t, l + z, b, r, depth + 1, gaps)
                return _cut(plain, t, l, t + a, r, depth + 1, gaps) + _cut(plain, t + z, l, b, r, depth + 1, gaps)
    if (~plain[t:b, l:r]).mean() < 0.8:
        return []
    return [(t, l, b, r)]


def _split(dark, offset):
    """A run of rows that never quite empties can be several large lines held together by their descenders and accents (a
    title in three lines): cut it where the rows are thinnest, when those are much thinner than the lines."""
    h = len(dark)
    if h < 14 * PX:
        return [(offset, offset + h)]
    density = np.convolve(dark.mean(axis=1), np.ones(PX) / PX, mode="same")
    peak = density.max()
    cuts, i = [], 4 * PX
    while i < h - 4 * PX:
        window = density[i - 4 * PX:i + 4 * PX + 1]
        if density[i] == window.min() and density[i] < 0.25 * peak:
            cuts.append(i)
            i += 6 * PX
        else:
            i += 1
    edges = [0, *cuts, h]
    # a piece much shorter than the others is the top of a line where only a few letters rise: it stays with the line beneath
    # and so is a piece where the ink is thin all the way (the tops of k, h and t above the rest of their line)
    while len(edges) > 2:
        sizes = [b - a for a, b in zip(edges, edges[1:])]
        thin = [density[a:b].max() < 0.5 * peak for a, b in zip(edges, edges[1:])]
        short = min(range(len(sizes)), key=lambda i: (not thin[i], sizes[i]))
        if not thin[short] and sizes[short] >= 0.45 * float(np.median(sizes)):
            break
        edges.pop(short + 1 if short + 1 < len(edges) - 1 else short)
    # a little apart at each cut, so that they are not joined again as an accent to its line
    return [(offset + a + (2 if a else 0), offset + b) for a, b in zip(edges, edges[1:]) if b - a >= 4]


def _lines(dark):
    """The lines of a block of words: [(top, bottom)] in pixels within the block."""
    rows = dark.mean(axis=1) > 0.004
    found, start = [], None
    for i, on in enumerate(list(rows) + [False]):
        if on and start is None:
            start = i
        elif not on and start is not None:
            if 2 <= i - start <= 120 * PX:
                found += _split(dark[start:i], start)
            start = None
    merged = []
    for top, bottom in found:                      # accents and descenders that stand apart belong to their line
        if merged and top - merged[-1][1] <= 1:
            merged[-1] = (merged[-1][0], bottom)
        else:
            merged.append((top, bottom))
    return merged


def _weight(piece, lines):
    """How much of each line's band the ink covers (thin type little, heavy type much), and whether its letters lean: the
    columns of upright letters are sharpest as they are, of italic ones once the rows are slid back by the slant."""
    shares, sharp, leaning = [], 0.0, 0.0
    for t, b in lines:
        band = piece[t:b]
        cols = np.nonzero(band.any(axis=0))[0]
        if b - t < 2 or not len(cols):
            continue
        band = band[:, cols[0]:cols[-1] + 1]
        shares.append(float(band.mean()))
        h, w = band.shape
        slid = np.zeros((h, w + h), dtype=float)
        for y in range(h):
            dx = int(round(0.2 * y))                  # the lower rows slid on: an italic stands up, about 11 degrees
            slid[y, dx:dx + w] = band[y]
        sharp += float((band.sum(axis=0) ** 2).sum())
        leaning += float((slid.sum(axis=0) ** 2).sum())
    if not shares:
        return 0.0, False
    return float(np.median(shares)), leaning > 1.08 * sharp


FACES = {}
DISPLAY = ("feature_headline", "chapter_title", "quote", "cover_name", "cover_display", "cover_italic", "cover_lead",
           "cover_lead_roman", "cover_caps")         # the styles of large type: the families a title may be set in


WORDS = ("kicker", "standfirst", "body", "caption", "label", "folio", "cover_line")   # the families of the smaller type


def _face_of(font, height_mm, scan_px_mm, words="the aisle to a rock", colours=None):
    """(share, italic) of a face, set as large as the example's lines and read as the example was: at the resolution of its
    scan, then measured like it. `colours`: (paper, ink) of a badge, whose words are read against their own paper."""
    from PIL import Image, ImageDraw, ImageFont
    from apps.rendering.text import font_files

    paper, ink = colours or ((255, 255, 255), (0, 0, 0))
    key = (font, round(height_mm), round(scan_px_mm, 1), words, tuple(paper), tuple(ink))
    if key not in FACES:
        size = max(int(height_mm * scan_px_mm * 1.1), 8)
        face = ImageFont.truetype(str(font_files()[font]), size)
        canvas = Image.new("RGB", (size * 12, size * 2), tuple(int(c) for c in paper))
        ImageDraw.Draw(canvas).text((size // 2, size // 3), words, font=face, fill=tuple(int(c) for c in ink))
        scaled = canvas.resize((int(canvas.width * PX / scan_px_mm), int(canvas.height * PX / scan_px_mm)), Image.BILINEAR)
        apart = np.abs(np.asarray(scaled).astype(int) - np.asarray(paper, dtype=int)).max(axis=2)
        dark = apart > max(INK / 255 * apart.max(), 20)
        rows = np.nonzero(dark.any(axis=1))[0]
        FACES[key] = _weight(dark, [(rows[0], rows[-1] + 1)]) if len(rows) else (0.0, False)
    return FACES[key]


def closest_font(design, share, italic, height_mm, scan_px_mm, default, among=DISPLAY, words="the aisle to a rock", colours=None):
    """The face nearest the example's among the faces of the families the design uses for `among` (by default its titles and
    its cover), the slant first: None when the design's own is already the nearest."""
    from apps.layouts import registry
    from apps.rendering.text import font_files

    style = registry.get_style(design)
    families = {style.text_styles[n].font.split("-")[0] for n in style.text_styles if n in among}
    faces = [f for f in font_files() if f.split("-")[0] in families]
    if default not in faces:
        faces.append(default)
    scored = []
    for f in faces:
        s, it = _face_of(f, height_mm, scan_px_mm, words, colours)
        scored.append((it != italic, abs(s - share), f != default, f))
    best = min(scored)[3]
    return None if best == default else best


def _in_colour(pixels, piece):
    """Whether words are set in colour: their ink clearly coloured, in every third of their width alike (a title with one
    word in colour stays as it is, in the colour of the rest). A soft scan pales a pink line, so a little colour counts."""
    ink = pixels[piece]
    if not len(ink):
        return False
    spread = ink.max(axis=1).astype(int) - ink.min(axis=1)
    if spread.mean() <= 15:
        return False
    cols = np.nonzero(piece.any(axis=0))[0]
    thirds = []
    for part in np.array_split(cols, 3):
        if len(part):
            here = pixels[:, part[0]:part[-1] + 1][piece[:, part[0]:part[-1] + 1]]
            if len(here):
                thirds.append(float((here.max(axis=1).astype(int) - here.min(axis=1)).mean()))
    return len(thirds) == 3 and min(thirds) >= 0.4 * max(thirds)


def _rows_apart(piece):
    """How many white rows cut across most narrow strips of a block (0 when it reads as one line of large type)."""
    strip = 10 * PX
    found = []
    for x in range(0, piece.shape[1] - strip + 1, strip):
        rows = piece[:, x:x + strip].any(axis=1)
        inked = np.nonzero(rows)[0]
        if len(inked) < 2:
            continue
        inner = rows[inked[0]:inked[-1] + 1]
        runs = np.count_nonzero(np.diff(inner.astype(int)) == -1)        # white runs between two inked runs
        found.append(runs)
    if len(found) < 2:
        return 0
    lined = [g for g in found if g >= 2]
    return int(np.median(lined)) if len(lined) >= 0.4 * len(found) else 0


def _align(dark, lines):
    lefts, rights = [], []
    for top, bottom in lines:
        cols = np.nonzero(dark[top:bottom].any(axis=0))[0]
        if len(cols):
            lefts.append(cols[0])
            rights.append(cols[-1])
    if len(lefts) < 2:
        return None
    if len(lefts) > 4:                             # the last line of a paragraph is short
        lefts, rights = lefts[:-1], rights[:-1]
    lefts, rights = np.array(lefts), np.array(rights)
    centres = (lefts + rights) / 2
    spread = {"left": lefts.std(), "right": rights.std(), "center": centres.std()}
    if np.array(lefts).std() < PX and np.array(rights).std() < PX:
        return "left"                              # justified
    return min(spread, key=spread.get)


def _groups(lines, tones):
    """Lines of one size and tone that follow each other closely: [[(top, bottom)]]. A change of size, a change from black to
    grey or a wide gap begins a group."""
    found = []
    for n, line in enumerate(lines):
        h = line[1] - line[0]
        if found:
            last = found[-1][-1]
            lh = last[1] - last[0]
            if max(h, lh) / max(min(h, lh), 1) < 1.5 and line[0] - last[1] < 1.4 * max(h, lh) \
                    and abs(tones[n] - tones[n - 1]) < 25:
                found[-1].append(line)
                continue
        found.append([line])
    return found


def _columns(pieces, small_mm=SMALL_MM):
    """Running text broken by its subheads is one column: pieces of small lines one beneath the other, of the same width."""
    pieces = sorted(pieces, key=lambda p: (p["left"], p["top"]))
    merged = []
    for p in sorted(pieces, key=lambda p: p["top"]):
        small = p["height"] < small_mm
        host = next((m for m in merged if small and m["height"] < small_mm and abs(m["left"] - p["left"]) < 5
                     and abs(m["right"] - p["right"]) < 8 and -1 <= p["top"] - m["bottom"] < 9), None)
        if host:
            host.update(bottom=p["bottom"], right=max(host["right"], p["right"]), lines=host["lines"] + p["lines"],
                        parts=host["parts"] + 1, tone=min(host["tone"], p["tone"]))
        else:
            merged.append(dict(p))
    return merged


def _side_by_side(blocks, width_mm, kind, small_mm=SMALL_MM):
    """Columns of running text one beside the other, level and a narrow gap apart, on one page: one text in that many columns."""
    small = lambda b: b["height"] < small_mm and b["lines"] >= 3
    page = lambda b: 0 if kind != "spread" or (b["left"] + b["right"]) / 2 < width_mm / 2 else 1
    out = []
    for b in sorted(blocks, key=lambda b: b["left"]):
        host = next((o for o in out if small(o) and small(b) and page(o) == page(b) and 1.5 <= b["left"] - o["right"] <= 10
                     and min(o["bottom"], b["bottom"]) - max(o["top"], b["top"]) > 0.5 * min(o["bottom"] - o["top"], b["bottom"] - b["top"])
                     and abs(o["pitch"] - b["pitch"]) < 0.8), None)
        if host:
            gaps = host.setdefault("gaps", []) + [b["left"] - host["right"]]
            host.update(right=b["right"], top=min(host["top"], b["top"]), bottom=max(host["bottom"], b["bottom"]),
                        lines=host["lines"] + b["lines"], parts=host["parts"] + b["parts"] - 1 + 1, columns=host.get("columns", 1) + 1,
                        gaps=gaps, tone=min(host["tone"], b["tone"]))
        else:
            out.append(dict(b))
    for b in out:
        if b.get("columns", 1) > 1:
            b["parts"] = max(b["parts"] - b["columns"] + 1, 1)          # the columns themselves are not subheads
    return out


def _gutters(block, ink):
    """Columns of running text the joining of words ran together: counted from the narrow upright white strips that cross the
    whole block."""
    t, b = int(block["top"] * PX), int(block["bottom"] * PX)
    l, r = int(block["left"] * PX), int(block["right"] * PX)
    profile = ink[t:b, l:r].mean(axis=0)
    if len(profile) < 20 * PX:
        return
    profile = np.convolve(profile, np.ones(3) / 3, mode="same")
    empty = profile < 0.08 * float(np.median(profile[profile > 0])) if (profile > 0).any() else profile < 1
    runs, start = [], None
    for i, e in enumerate(list(empty) + [False]):
        if e and start is None:
            start = i
        elif not e and start is not None:
            if start > 8 * PX and i < len(profile) - 8 * PX and 1.5 * PX <= i - start <= 12 * PX:
                runs.append((start, i))
            start = None
    if runs:
        block["columns"] = len(runs) + 1
        block["gaps"] = [(e - s) / PX for s, e in runs]


CONTENTS = re.compile(r"(contents|cuprins|sumar)", re.I)     # the name of an example of a contents page


def propose(path, kind="spread", design=None):
    width_mm, height_mm = (420 if kind == "spread" else 210), 297
    pixels = _picture(path, width_mm, height_mm)
    from PIL import Image
    with Image.open(path) as source:
        scan_px_mm = source.width / width_mm
    ink, plain = _ink(pixels)
    cells = _cells(ink)

    # Photographs: large regions of cells where hardly anything looks like paper, opened so that two pictures a gap apart
    # stay two and a thin dark line along the edge of a scan joins nothing.
    # A thing cut out of its photograph on the white page (a slice of cake, a pair of shoes) is not plain either: it is a
    # large patch of colour, where the coloured letters of a title are only thin strokes the opening takes away.
    chroma = pixels.max(axis=2) - pixels.min(axis=2)
    pictured = (_cells(plain) < 0.12) | (_cells(chroma > 70) > 0.7)
    solid = _shift_or(_shift_and(pictured, 2), 2, 2) & pictured
    photos, circles, taken = [], [], np.zeros_like(solid)
    upright, across = _ridges(pixels)
    gaps = (plain | upright, plain | across)
    for rows, cols in _regions(solid):
        top, bottom, left, right = rows.min(), rows.max() + 1, cols.min(), cols.max() + 1
        w, h = right - left, bottom - top
        if w < 8 or h < 8:
            continue
        fill = len(rows) / (w * h)
        if 0.62 < fill < 0.86 and abs(w - h) <= 0.15 * max(w, h) and max(w, h) < 80:
            if min(top, left) < 4 or right > width_mm - 4 or bottom > height_mm - 4:
                continue                               # the corner of a scan, not a badge
            circles.append((top, left, max(w, h)))
            taken[top:bottom, left:right] = True
            continue
        for t, l, b, r in _cut(plain, top * PX, left * PX, bottom * PX, right * PX, gaps=gaps):
            if (r - l) / PX >= MIN_PHOTO_MM and (b - t) / PX >= MIN_PHOTO_MM and not _letters(pixels[t:b, l:r]):
                photos.append([t / PX, l / PX, b / PX, r / PX])
                taken[int(t // PX):int(-(-b // PX)), int(l // PX):int(-(-r // PX))] = True
    # a badge laid over the photographs, which the photographs took in
    for top, left, side in _badges(pixels):
        cy, cx = top + side / 2, left + side / 2
        if any(p[0] - 3 <= cy <= p[2] + 3 and p[1] - 3 <= cx <= p[3] + 3 for p in photos) and not any(
                abs(cy - (t + s_ / 2)) < side / 2 and abs(cx - (l + s_ / 2)) < side / 2 for t, l, s_ in circles):
            circles.append((top, left, side))

    # Words: the remaining cells with some ink, joined along the lines and between them, then split again where the size of
    # the lines changes (a title above its names and date) and joined again down a column (running text and its subheads).
    near_photo = _shift_or(taken, 1, 1)
    texty = (cells > TEXT_MIN) & ~near_photo
    # The shadow of the fold and the dark edges of a scan run the height of the page and would join every block: no words
    # stand there in our layouts either.
    texty[:, :4] = texty[:, -4:] = False
    texty[:3, :] = texty[-3:, :] = False
    if kind == "spread":
        fold = width_mm // 2
        inky = texty.copy()
        texty[:, fold - 7:fold + 7] = False
        # a wider shadow: the columns beside the fold that are dark almost all the way down, where no column of words is
        for side in (range(fold - 7, fold - 25, -1), range(fold + 7, fold + 25)):
            for x in side:
                free = ~near_photo[:, x]
                if free.sum() < 20 or inky[free, x].mean() < 0.6:
                    break
                texty[:, x] = False
    joined = _shift_or(texty, 2, 2)
    luminance = pixels.mean(axis=2)
    pieces = []
    for rows, cols in _regions(joined):
        mask = np.zeros_like(texty)
        mask[rows, cols] = True
        mask &= texty
        rr, cc = np.nonzero(mask)
        if len(rr) < 4:
            continue
        top, left, right = rr.min(), cc.min(), cc.max() + 1
        if right - left < 6:
            continue                                   # a credit set upright beside a photograph, or a speck
        area = np.zeros(ink.shape, dtype=bool)
        area[top * PX:(rr.max() + 1) * PX, left * PX:right * PX] = np.kron(mask[top:rr.max() + 1, left:right],
                                                                           np.ones((PX, PX), dtype=bool))
        dark = ink & area
        sub = dark[top * PX:(rr.max() + 1) * PX]
        found = _lines(sub[:, left * PX:right * PX])
        shade = luminance[top * PX:(rr.max() + 1) * PX]
        tones = [float(np.percentile(shade[t:b][sub[t:b]], 30)) if sub[t:b].any() else 255 for t, b in found]
        for group in _groups(found, tones):
            g_top, g_bottom = top * PX + group[0][0], top * PX + group[-1][1]
            band = dark[g_top:g_bottom]
            used = np.nonzero(band.any(axis=0))[0]
            if not len(used):
                continue
            g_left, g_right = used[0], used[-1] + 1
            piece = band[:, g_left:g_right]
            lines = [(t - group[0][0], b - group[0][0]) for t, b in group]
            heights = [(b - t) / PX for t, b in lines]
            pitch = ((lines[-1][0] - lines[0][0]) / (len(lines) - 1) / PX) if len(lines) > 1 else heights[0] * 1.25
            tone = luminance[g_top:g_bottom, g_left:g_right][piece]
            colour = pixels[g_top:g_bottom, g_left:g_right][piece]
            saturation = _in_colour(pixels[g_top:g_bottom, g_left:g_right], piece)
            if (g_right - g_left) / PX < 6:
                continue
            mixed = False
            if min(heights) >= 7:
                # tall "lines" whose narrow strips are mostly lines and white rows between them are small type that ran
                # into a picture beside it, or that a soft scan ran together two or three lines at a time: not a title
                gaps = [_rows_apart(piece[t:b]) for t, b in lines]
                if all(gaps):
                    n = sum(gaps) + len(lines)
                    heights, pitch, lines = [sum(heights) / n * 0.75], sum(heights) / n, [(0, 0)] * n
                    mixed = True
            pieces.append({"top": g_top / PX, "left": g_left / PX, "bottom": g_bottom / PX, "right": g_right / PX,
                           "lines": len(lines), "height": float(np.median(heights)), "pitch": float(pitch),
                           "align": _align(piece, lines), "tone": float(np.percentile(tone, 30)) if len(tone) else 255,
                           "colour": saturation, "parts": 1, "mixed": mixed,
                           "face": _weight(piece, lines) if not mixed and heights[0] >= 5 else None,
                           "upper": _capitals(piece, lines) if not mixed and heights[0] >= 4 else False})
    # A lone large mark beside a title (its quotation marks) is no text of its own and takes no part in measuring it
    def mark(p):
        return p["lines"] == 1 and p["height"] >= 5 and p["right"] - p["left"] < 2.2 * p["height"] and any(
            q is not p and q["height"] >= 7 and q["lines"] * (q["right"] - q["left"]) > 3 * (p["right"] - p["left"])
            and q["left"] - 5 < p["right"] and p["left"] < q["right"] + 5 and q["top"] - 5 < p["bottom"] and p["top"] < q["bottom"] + 5
            for q in pieces)
    pieces = [p for p in pieces if not mark(p)]

    # The size of the running text, from the lines of the blocks of several lines: a soft scan makes them look larger than
    # they are, so what counts as small is measured against them.
    multi = sorted((p["height"], p["lines"]) for p in pieces if p["lines"] >= 2 and p["height"] < 7)
    body_mm = SMALL_MM / 1.2
    if multi:
        half, count = sum(n for _, n in multi) / 2, 0
        for h, n in multi:
            count += n
            if count >= half:
                body_mm = h
                break
    small_mm = max(SMALL_MM, 1.2 * body_mm)
    # two or three lines of running text the scan ran together look like one line twice or three times as tall, beside lines
    # of that column: level with them on the left, or on the right where the column runs around a photograph
    for p in sorted(pieces, key=lambda p: p["top"]):
        if p["lines"] == 1 and 1.7 * body_mm <= p["height"] <= 5 * body_mm and p["right"] - p["left"] > 35 and any(
                q is not p and q["height"] < small_mm and (abs(q["left"] - p["left"]) < 4 or abs(q["right"] - p["right"]) < 2)
                and (0 <= p["top"] - q["bottom"] < 3 or 0 <= q["top"] - p["bottom"] < 3) for q in pieces):
            n = min(3, max(2, 1 + round((p["height"] - body_mm) / (1.6 * body_mm))))     # lines about 1.6 letters apart
            p.update(lines=n, height=p["height"] / n, pitch=p["height"] / n * 1.2)
    blocks = _side_by_side(_columns(pieces, small_mm), width_mm, kind, small_mm)
    for b in blocks:
        b["small_mm"] = small_mm
        if b["height"] < small_mm and b["lines"] >= 5 and not b.get("mixed"):
            _gutters(b, ink)
    darkest = min((b["tone"] for b in blocks), default=0)
    for b in blocks:
        b["grey"] = b["tone"] > darkest + 45

    boxes = _boxes(photos, circles, blocks, width_mm, height_mm, kind, _gap(design))
    for b in boxes:
        if b["kind"] == "tip":
            y, x = b.pop("seen_at", (b["y"], b["x"]))        # its words are read where the example has it
            b.update(_badge_words(pixels, y, x, b["w"]) or {"wordless": True})
    boxes = [b for b in boxes if not b.pop("wordless", False)]       # nothing reads in it: no badge
    for n, b in enumerate(b for b in boxes if b["kind"] == "tip"):
        b["id"] = "badge" if n == 0 else f"badge_{n + 1}"
    if design:
        _faces(boxes, design, scan_px_mm)
    for b in boxes:
        for face in ("face", "title_face", "text_face"):
            b.pop(face, None)
    if CONTENTS.search(Path(path).name):
        boxes = _contents_boxes(boxes)
    return boxes


TITLE_MM = 5    # letters at least this tall (mm) are a title's

def _contents_boxes(boxes):
    """A contents page: its chapters, their page numbers and the lines beneath them come from the magazine itself, so
    no box is drawn for them. Its title (the largest words) stays, as the page's own."""
    texts = [b for b in boxes if b["kind"] == "text"]
    display = [b for b in texts if (b.get("type_mm") or 0) >= TITLE_MM] or texts
    title = min(display, key=lambda b: b["y"], default=None)                # the highest of the large words
    if title:
        title.update(id="contents_title", slot="contents_title", max_lines=title.get("lines_seen") or 1)
    return [b for b in boxes if b["kind"] != "text" or b is title]


def _faces(boxes, design, scan_px_mm):
    """The titles in the face of ours nearest the example's: a thin title stays thin, an italic one italic."""
    from apps.layouts import registry

    style = registry.get_style(design)
    for b in boxes:
        seen = b.pop("face", None)
        if b.get("kind") == "text" and seen and b.get("style") in ("feature_headline", "chapter_title"):
            font = closest_font(design, seen[0], seen[1], b.get("type_mm", 10), scan_px_mm, style.text_styles[b["style"]].font)
            if font:
                b["font"] = font
        if b.get("kind") == "tip":           # a Top tip: its title and its words in the faces nearest the example's
            for face, field, own in (("title_face", "title_font", "label"), ("text_face", "text_font", "caption")):
                seen = b.pop(face, None)
                if seen and seen[2] >= 1:
                    words = ("GOOD TO KNOW" if b.get("title_upper") else "Good to know") if face == "title_face" else "a dress to try on"
                    font = closest_font(design, seen[0], seen[1], seen[2], scan_px_mm, style.text_styles[own].font, WORDS, words,
                                        seen[3])
                    if font:
                        b[field] = font


def _style(block, height_mm, first_title, under_title=None):
    """What a block of words is, from the size and number of its lines and where it stands. `under_title`: the bottom of the
    headline, when there is one; a few lines of middle size soon beneath it are its standfirst."""
    size, lines = block["height"], block["lines"]
    if under_title is not None and 0 <= block["top"] - under_title < 45 and lines <= 5 and size >= 2.8 and block["grey"]:
        return "standfirst", "standfirst"
    if block["top"] > height_mm - 20 and lines == 1 and size < 5.5:
        # one line at the foot of the page is the example's folio or its running foot, never ours: a soft scan makes it
        # look larger than it is, and the shadow beneath a photograph runs into it
        return "folio", "folio"
    if size >= 7:
        return ("headline", "feature_headline") if first_title else ("title", "chapter_title")
    if lines == 1 and size < 5.5 and block["right"] - block["left"] < 45 and block["top"] < 40:
        return "kicker", "kicker"
    small = block.get("small_mm", SMALL_MM)
    if lines >= 6 and size < small:
        return "body", "body"
    if size >= max(3.6, 0.9 * small) and lines <= 5 and not block.get("columns"):
        return "standfirst", "standfirst"
    if lines >= 5 or block["parts"] > 1 or block.get("columns", 1) > 1:
        return "body", "body"
    return "caption", "caption"


CAPTION_GAP_MM = 10     # a caption at most this far from a photograph is its caption


def _captions(boxes, unique):
    """A small text beside a photograph, as the example has it, is that photograph's caption: it gets the place that
    carries the photograph's own caption (caption_<photo>), filled with the customer's words or with ours for that photo.
    The closest pairs first, and one caption a photograph; a caption far from every photograph stays a text of its own."""
    def gap(a, b):
        dx = max(a["x"] - (b["x"] + b["w"]), b["x"] - (a["x"] + a["w"]), 0)
        dy = max(a["y"] - (b["y"] + b["h"]), b["y"] - (a["y"] + a["h"]), 0)
        return (dx * dx + dy * dy) ** 0.5
    photos = [b for b in boxes if b["kind"] == "image"]
    pairs = sorted((gap(c, p), n, m) for n, c in enumerate(boxes) if c["kind"] == "text" and c["style"] == "caption"
                   for m, p in enumerate(photos) if gap(c, p) <= CAPTION_GAP_MM)
    taken, linked = set(), set()
    for _, n, m in pairs:
        if n in linked or m in taken:
            continue
        linked.add(n), taken.add(m)
        boxes[n]["id"] = boxes[n]["slot"] = unique(f"caption_{photos[m]['slot']}")


SAFE, GUTTER, PAGE = 12, 12, 210
LARGER = {"feature_headline": 5, "chapter_title": 4, "body": 3, "standfirst": 2, "caption": 1, "kicker": 1, "folio": 0}


def _overlap(a, b):
    """How far two boxes overlap across and down, in millimetres (both positive when they do)."""
    return (min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"]), min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"]))


def _inside(b, width_mm, height_mm, kind):
    """A text pulled inside the safe margin and off the fold, on the page where most of it stands; None when little is left."""
    left, top, right, bottom = b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"]
    low, high = SAFE, width_mm - SAFE
    if kind == "spread":
        low, high = (SAFE, PAGE - GUTTER) if (left + right) / 2 < PAGE else (PAGE + GUTTER, width_mm - SAFE)
    # small enough: moved inside whole, as a kicker or a folio set nearer the edge than we do; larger: cut to the margin
    if right - left <= high - low:
        shift = max(low - left, 0) - max(right - high, 0)
        left, right = left + shift, right + shift
    if bottom - top <= height_mm - 2 * SAFE:
        shift = max(SAFE - top, 0) - max(bottom - (height_mm - SAFE), 0)
        top, bottom = top + shift, bottom + shift
    left, right = max(left, low), min(right, high)
    top, bottom = max(top, SAFE), min(bottom, height_mm - SAFE)
    if right - left < 4 or bottom - top < 3:
        return None
    return b | {"x": round(left, 2), "y": round(top, 2), "w": round(right - left, 2), "h": round(bottom - top, 2)}


def _tidy(boxes, width_mm, height_mm, kind):
    """No proposed text where our layouts never have one, and no two texts on top of each other: those of one column become one
    block (lines of different sizes measured apart, or a paragraph and the next), others give way where they touch."""
    others = [b for b in boxes if b["kind"] != "text"]
    texts = [t for t in (_inside(b, width_mm, height_mm, kind) for b in boxes if b["kind"] == "text") if t]
    for _ in range(200):
        pair = next(((a, b) for i, a in enumerate(texts) for b in texts[i + 1:] if min(_overlap(a, b)) > 0.01), None)
        if not pair:
            break
        a, b = sorted(pair, key=lambda t: (t["y"], t["x"]))
        across, down = _overlap(a, b)
        alike = a.get("style") == b.get("style") or {a.get("style"), b.get("style")} <= {"body", "caption"}
        within = across * down > 0.5 * min(a["w"] * a["h"], b["w"] * b["h"])     # a piece lying mostly inside another text
        if within:
            # the larger text takes in the piece, unless the piece is in much larger type (a title and the bits of its letters)
            big, piece = sorted(pair, key=lambda t: t["w"] * t["h"], reverse=True)
            keep, gone = (piece, big) if piece.get("type_mm", 0) > 1.3 * big.get("type_mm", 0) else (big, piece)
            left, top = min(a["x"], b["x"]), min(a["y"], b["y"])
            right, bottom = max(a["x"] + a["w"], b["x"] + b["w"]), max(a["y"] + a["h"], b["y"] + b["h"])
            keep.update(x=round(left, 2), y=round(top, 2), w=round(right - left, 2), h=round(bottom - top, 2))
            texts.remove(gone)
        elif alike and across >= 0.5 * min(a["w"], b["w"]):
            keep, gone = (a, b) if LARGER.get(a.get("style"), 1) >= LARGER.get(b.get("style"), 1) else (b, a)
            left, top = min(a["x"], b["x"]), min(a["y"], b["y"])
            right, bottom = max(a["x"] + a["w"], b["x"] + b["w"]), max(a["y"] + a["h"], b["y"] + b["h"])
            keep.update(x=round(left, 2), y=round(top, 2), w=round(right - left, 2), h=round(bottom - top, 2),
                        lines_seen=keep.get("lines_seen", 0) + gone.get("lines_seen", 0))
            if keep.get("style") == "body":
                keep["max_lines"] = 200
                if gone.get("style") == "body":
                    keep["subheads"] = keep.get("subheads", 0) + gone.get("subheads", 0) + 1
            texts.remove(gone)
        elif down <= across:                               # one above the other: the upper one ends where the lower begins
            a["h"] = round(max(b["y"] - a["y"] - 0.5, 3), 2)
            if min(_overlap(a, b)) > 0.01:
                b["y"], b["h"] = round(a["y"] + a["h"] + 0.5, 2), round(max(b["h"] - (a["y"] + a["h"] + 0.5 - b["y"]), 3), 2)
        else:                                              # side by side: the left one ends where the right one begins
            first, second = sorted(pair, key=lambda t: t["x"])
            first["w"] = round(max(second["x"] - first["x"] - 0.5, 4), 2)
            if min(_overlap(first, second)) > 0.01:
                second["x"] = round(first["x"] + first["w"] + 0.5, 2)
    texts = [t for t in (_inside(t, width_mm, height_mm, kind) for t in texts) if t]       # what gave way stays inside too
    # the title of the page is the one in the largest type, wherever it stands
    titles = [t for t in texts if t.get("style") in ("feature_headline", "chapter_title")]
    if titles:
        main = max(titles, key=lambda t: (t.get("type_mm", 0), t["w"]))
        for t in titles:
            if t.get("style") == "feature_headline" and t is not main:
                t.update(style="chapter_title")
        if main.get("style") != "feature_headline":
            old_id = main["id"]
            main.update(style="feature_headline", slot="headline", id="headline")
            for t in texts:
                if t is not main and t["id"] == "headline":
                    t["id"] = t["slot"] = old_id
                below = t.get("extra", {}).get("below")
                if below and below["id"] in (old_id, "headline"):
                    below["id"] = "headline"
    return others + sorted(texts, key=lambda t: (t["y"], t["x"]))


def _gap(design):
    """(the gap between photographs, the grid's margin, its columns) of a design: the lines the lab draws."""
    if not design:
        return 4, 14, 12
    from apps.layouts import registry

    grid = registry.designs()[design].grid
    return grid.gap_mm, grid.margin_mm, grid.columns


def _lines_of(width_mm, height_mm, kind, grid):
    """The working lines of the lab (static/lab/lab.js targets()): the trim, the safe margin, the fold and the room kept free
    beside it, and the edges of the grid's columns on every page. (across, down)"""
    gap, margin, columns = grid
    xs, ys = [0, width_mm, SAFE, width_mm - SAFE], [0, height_mm, SAFE, height_mm - SAFE]
    if kind == "spread":
        xs += [PAGE, PAGE - GUTTER, PAGE + GUTTER, PAGE + SAFE, PAGE - SAFE]
    col = (PAGE - 2 * margin - (columns - 1) * gap) / columns
    for start in ((0, PAGE) if kind == "spread" else (0,)):
        for i in range(columns):
            x = start + margin + i * (col + gap)
            xs += [x, x + col]
    return sorted(set(round(x, 2) for x in xs)), sorted(set(ys))


PHOTO_TEXT_MM = 5        # between a photograph and the words beneath or above it
NEAR_FOLD, NEAR_TRIM, NEAR_LINE, ALIGNED = 14, 3, 4, 2.5


def _regular(boxes, width_mm, height_mm, kind, grid):
    """Spaces and alignment are ours, not the example's: a photograph that reaches towards the fold stops at it, one near the
    trim runs to it, one near the margin stands on it; edges nearly in line are in line; two photographs side by side or one
    above the other are the design's gap apart; words beneath or above a photograph stand PHOTO_TEXT_MM from it and on its
    edge. Badges stay where they are, over the photographs."""
    gap = grid[0]
    fold = width_mm / 2 if kind == "spread" else None
    across, down = _lines_of(width_mm, height_mm, kind, grid)
    images = [b for b in boxes if b["kind"] == "image"]
    texts = [b for b in boxes if b["kind"] == "text"]

    def edges(b):
        return {"left": b["x"], "right": b["x"] + b["w"], "top": b["y"], "bottom": b["y"] + b["h"]}

    def put(b, e):
        b.update(x=round(e["left"], 2), y=round(e["top"], 2), w=round(e["right"] - e["left"], 2), h=round(e["bottom"] - e["top"], 2))

    def nearest(value, lines, within):
        best = min(lines, key=lambda v: abs(v - value))
        return best if abs(best - value) < within else None

    found = [edges(b) for b in images]
    fixed = [set() for _ in images]
    for img, e, f in zip(images, found, fixed):
        centre, seen = (e["left"] + e["right"]) / 2, dict(e)
        for side, lines, trims in (("left", across, (0, width_mm)), ("right", across, (0, width_mm)),
                                   ("top", down, (0, height_mm)), ("bottom", down, (0, height_mm))):
            trim = nearest(e[side], trims, NEAR_TRIM)                       # to the trim, where it bleeds
            line = trim if trim is not None else nearest(e[side], lines, NEAR_LINE)
            if trim is None and min(abs(e[side] - t) for t in trims) < SAFE:  # paper between it and the trim: no bleed,
                line = trims[0] + SAFE if e[side] < trims[1] / 2 else trims[1] - SAFE     # on the safe margin
            if trim is None and line is None and _open_to_margin(img, e, side, trims, boxes, width_mm, kind):
                line = trims[0] + SAFE if e[side] < trims[1] / 2 else trims[1] - SAFE     # nothing before the margin: on it
            if line is not None:
                e[side] = line
                f.add(side)
        if fold:                                       # as far as the example had it, not as a line moved it
            if centre < fold and abs(seen["right"] - fold) < NEAR_FOLD:
                e["right"] = fold
                f.add("right")
            if centre > fold and abs(seen["left"] - fold) < NEAR_FOLD:
                e["left"] = fold
                f.add("left")
    # edges nearly in line: in line, on a fixed edge when one of them is; such edges move together from then on
    together = {}
    for axis in (("left",), ("right",), ("top",), ("bottom",)):       # a left edge in line with left edges, and so on
        values = sorted((e[side], i, side) for i, e in enumerate(found) for side in axis)
        group = []
        for item in values + [(1e9, -1, "")]:
            if group and item[0] - group[-1][0] > ALIGNED:
                anchored = [v for v, i, side in group if side in fixed[i]]
                target = anchored[0] if anchored else float(np.median([v for v, _, _ in group]))
                members = [(i, side) for _, i, side in group]
                for i, side in members:
                    found[i][side] = target
                    together[(i, side)] = members
                    if anchored:
                        fixed[i].add(side)
                group = []
            group.append(item)

    def move(i, side, value):
        for j, other in together.get((i, side), [(i, side)]):
            found[j][other] = value

    def pages(e):                                  # the pages a photograph stands on: both when it crosses the fold
        if not fold:
            return {0}
        return {p for p, (low, high) in enumerate(((0, fold), (fold, width_mm))) if e["left"] < high - 1 and e["right"] > low + 1}
    # the design's gap between neighbours on one page, around the middle of the gap they had (from a fixed edge when there
    # is one)
    for i, j in [(i, j) for i in range(len(found)) for j in range(len(found)) if i != j] * 3:    # until the gaps settle
        e1, e2 = found[i], found[j]
        if not pages(e1) & pages(e2):
            continue
        for near, far, along in (("right", "left", ("top", "bottom")), ("bottom", "top", ("left", "right"))):
            space = e2[far] - e1[near]
            shared = min(e1[along[1]], e2[along[1]]) - max(e1[along[0]], e2[along[0]])
            if not (-3 < space < 12 and abs(space - gap) > 0.01
                    and shared > 0.3 * min(e1[along[1]] - e1[along[0]], e2[along[1]] - e2[along[0]])):
                continue
            if near in fixed[i] and far not in fixed[j]:
                move(j, far, e1[near] + gap)
            elif far in fixed[j] and near not in fixed[i]:
                move(i, near, e2[far] - gap)
            else:
                middle = (e1[near] + e2[far]) / 2
                move(i, near, middle - gap / 2)
                move(j, far, middle + gap / 2)
    for b, e in zip(images, found):
        put(b, e)
    # words beneath or above a photograph: a fixed space from it, and on its edge when nearly so
    for t in texts:
        te = edges(t)
        for e in found:
            shared = min(te["right"], e["right"]) - max(te["left"], e["left"])
            if shared < 0.3 * (te["right"] - te["left"]):
                continue
            # beneath it, or above it: also when the example's box runs a little into the photograph
            if -4 < te["top"] - e["bottom"] < 12 or te["top"] < e["bottom"] < te["bottom"] and te["top"] > e["top"]:
                te["top"] = e["bottom"] + PHOTO_TEXT_MM
                t.setdefault("lines_up", "top")            # its capitals the space beneath the photograph, not more
            elif -4 < e["top"] - te["bottom"] < 12 or te["top"] < e["top"] < te["bottom"] and te["bottom"] < e["bottom"]:
                te["bottom"] = e["top"] - PHOTO_TEXT_MM
                t.setdefault("lines_up", "bottom")         # its last line the space above it
            else:
                continue
            for side in ("left", "right"):
                if abs(te[side] - e[side]) < 8:
                    te[side] = e[side]
        # a small photograph the example's column runs around, standing inside the words at one side: ours cannot run
        # around it, so the words keep to the other side of it, a fixed space away
        for e in found:
            wide = min(te["right"], e["right"]) - max(te["left"], e["left"])
            tall = min(te["bottom"], e["bottom"]) - max(te["top"], e["top"])
            photo_w, photo_h = e["right"] - e["left"], e["bottom"] - e["top"]
            if wide <= 0 or tall <= 0 or wide * tall < 0.5 * photo_w * photo_h or photo_w > 0.5 * (te["right"] - te["left"]):
                continue
            if e["left"] - te["left"] <= te["right"] - e["right"]:
                te["left"] = e["right"] + PHOTO_TEXT_MM
            else:
                te["right"] = e["left"] - PHOTO_TEXT_MM
        # beside a photograph, its top or its bottom nearly in line with the photograph's: in line, by its letters
        for e in found:
            beside = min(abs(te["left"] - e["right"]), abs(e["left"] - te["right"])) < 12
            tall = min(te["bottom"], e["bottom"]) - max(te["top"], e["top"])
            if not beside or tall <= 0 or "lines_up" in t:
                continue
            if abs(te["top"] - e["top"]) < NEAR_LINE:
                te["top"] = e["top"]
                t["lines_up"] = "top"
            elif abs(te["bottom"] - e["bottom"]) < NEAR_LINE:
                te["bottom"] = e["bottom"]
                t["lines_up"] = "bottom"
        for side in ("left", "right"):                 # and on the working lines, when nearly so
            line = nearest(te[side], across, NEAR_LINE)
            if line is not None:
                te[side] = line
        if te["bottom"] - te["top"] >= 3 and te["right"] - te["left"] >= 4:
            put(t, te)
    # a badge never covers words: it rises (or drops, when that is the shorter way) clear of them, still over its photographs
    for tip in (b for b in boxes if b["kind"] == "tip"):
        for _ in range(len(texts)):
            hit = next((t for t in texts if min(_overlap(tip, t)) > 0.5), None)
            if hit is None:
                break
            tip.setdefault("seen_at", (tip["y"], tip["x"]))
            up = tip["y"] + tip["h"] - (hit["y"] - PHOTO_TEXT_MM)
            down = hit["y"] + hit["h"] + PHOTO_TEXT_MM - tip["y"]
            tip["y"] = round(tip["y"] - up if up <= down or tip["y"] + down + tip["h"] > height_mm - SAFE else tip["y"] + down, 2)
    return boxes


def align(boxes, kind="spread", design=None):
    """The boxes drawn or moved by hand, set by the same rules as a proposal (_regular): edges nearly in line in line, on the
    working lines and the trim when near them, the design's gap between neighbouring photographs, words a fixed space from
    the photograph above or beneath them. A new list; boxes the rules do not touch keep where they are."""
    import copy
    width_mm = 420 if kind == "spread" else 210
    done = _regular(copy.deepcopy(boxes), width_mm, 297, kind, _gap(design))
    for b in done:
        b.pop("seen_at", None)
    return done


OPEN_MARGIN = SAFE + GUTTER     # a photograph's edge this near the trim, with nothing before the margin, stands on it


def _open_to_margin(img, e, side, trims, boxes, width_mm, kind):
    """Whether the edge of a photograph faces the page's margin within OPEN_MARGIN with no other box between: then the
    example's paper there was its own spacing (or a line of its own we do not keep), and ours is the margin."""
    near = trims[0] if e[side] < trims[1] / 2 else trims[1]
    if not SAFE < abs(e[side] - near) < OPEN_MARGIN:
        return False
    if kind == "spread" and side in ("left", "right") and abs(near - width_mm / 2) < 1:
        return False
    low, high = sorted((near, e[side]))
    for b in boxes:
        if b is img or b["kind"] == "tip":
            continue
        be = {"left": b["x"], "right": b["x"] + b["w"], "top": b["y"], "bottom": b["y"] + b["h"]}
        a0, a1 = ("left", "right") if side in ("top", "bottom") else ("top", "bottom")
        lo, hi = ("top", "bottom") if side in ("top", "bottom") else ("left", "right")
        if min(be[a1], e[a1]) - max(be[a0], e[a0]) > 0.5 and be[hi] > low + 0.5 and be[lo] < high - 0.5:
            return False
    return True


def _boxes(photos, circles, blocks, width_mm, height_mm, kind, grid=(4, 14, 12)):
    boxes, slots = [], set()

    def unique(slot):
        n, found = 1, slot
        while found in slots:
            n += 1
            found = f"{slot}_{n}"
        slots.add(found)
        return found

    photos.sort(key=lambda p: (round(p[1] / 30), p[0]))           # reading order: by column, then down
    largest = max(range(len(photos)), key=lambda i: (photos[i][2] - photos[i][0]) * (photos[i][3] - photos[i][1]), default=None)
    letters = iter("abcdefghijklmnopqrstuvwxyz")
    for i, (top, left, bottom, right) in enumerate(photos):
        slot = "hero" if i == largest else next(letters)
        boxes.append({"id": unique(slot), "kind": "image", "slot": slot, "weight": 3 if i == largest else 1,
                      "x": round(left, 2), "y": round(top, 2), "w": round(right - left, 2), "h": round(bottom - top, 2)})

    blocks.sort(key=lambda b: (b["top"], b["left"]))
    titled, under = False, None
    for block in blocks:
        slot, style = _style(block, height_mm, not titled, under)
        if style == "feature_headline" and not titled:
            titled, under = True, block["bottom"]
        if slot == "folio":
            slot = "folio_left" if block["left"] < width_mm / 2 or kind != "spread" else "folio_right"
            if kind != "spread":
                slot = "folio"
        box = {"id": unique(slot), "kind": "text", "slot": slot, "style": style,
               "x": round(block["left"], 2), "y": round(max(block["top"] - 1, 0), 2),
               "w": round(block["right"] - block["left"], 2), "h": round(block["bottom"] - block["top"] + 2, 2),
               "max_lines": max(block["lines"], 1) if style != "body" else 200, "lines_seen": block["lines"],
               "line_mm": round(block["pitch"], 2), "type_mm": round(block["height"], 2), "face": block.get("face")}
        if style == "body" and block["parts"] > 1:
            box["subheads"] = min(block["parts"] - 1, 6)
        if style == "body" and block.get("columns", 1) > 1:
            box["columns"] = min(block["columns"], 4)
            box["extra"] = {"column_gap_mm": round(float(np.mean(block["gaps"])), 1)}
        if style in ("feature_headline", "chapter_title", "standfirst", "kicker") and block.get("upper"):
            box["uppercase"] = True                    # in capitals, as the example sets it
        if style in ("feature_headline", "chapter_title", "standfirst", "kicker"):
            # the size of the example's type, from the distance between its lines (one line: from its height)
            pitch = block["pitch"] if block["lines"] > 1 else block["height"] * 1.3
            size = min(max(pitch / 0.3528 / 1.1, 6), 160)
            if block["lines"] == 1 and block.get("upper"):
                size = min(max(block["height"] / 0.7 / 0.3528, 6), 160)    # capitals stand about 0.7 of the size, as on the badge
            box["size_pt"] = [round(size * 0.88, 1), round(size, 1)]       # about the size of the example's
            if block["lines"] == 1 and style in ("feature_headline", "chapter_title"):
                # a title on one line spans the example's width: guessed from its height alone, and set in our face, wider
                # or narrower than theirs, it may need to be smaller to keep to that width and to its one line
                box["size_pt"][0] = round(size * 0.75, 1)
        if block["align"]:
            box["align"] = block["align"]
        if block["colour"] and style != "body":        # running text is never set in colour (on a coloured panel it looks so)
            box["color"] = "accent"
        elif block["grey"]:
            box["color"] = "muted"
        box["id"] = box["slot"] = box["id"]
        boxes.append(box)
    _captions(boxes, unique)

    for n, (top, left, side) in enumerate(circles):
        boxes.append({"id": unique("badge"), "kind": "tip", "x": float(left), "y": float(top), "w": float(side), "h": float(side)})
    # the title of the magazine and the page numbers are ours, the same on every page: none is taken from the example
    boxes = [b for b in boxes if not (b.get("kind") == "text" and (b.get("style") == "folio"
                                                                     or b.get("style") == "kicker" and b["y"] < 30))]
    boxes = _tidy(boxes, width_mm, height_mm, kind)
    boxes = _tidy(_regular(boxes, width_mm, height_mm, kind, grid), width_mm, height_mm, kind)
    # what stands soon beneath the title, once the title is known, follows it when it takes more or fewer lines
    head = next((b for b in boxes if b.get("style") == "feature_headline"), None)
    if head:
        for b in boxes:
            if b is not head and b["kind"] == "text" and 0 <= b["y"] - (head["y"] + head["h"]) < 12 \
                    and min(b["x"] + b["w"], head["x"] + head["w"]) - max(b["x"], head["x"]) > 0.5 * b["w"]:
                b.setdefault("extra", {})["below"] = {"id": head["id"], "gap_mm": round(max(b["y"] - head["y"] - head["h"], 2), 1)}
                # two or three lines tell little of how they are set: beneath a centred title, about its middle, centred too
                if head.get("align") == "center" and b.get("lines_seen", 0) <= 3 \
                        and abs(b["x"] + b["w"] / 2 - head["x"] - head["w"] / 2) < 15:
                    b["align"] = "center"
    return _centred(boxes, width_mm, kind, grid[0])


def _centred(boxes, width_mm, kind, gap):
    """Words set centred stand in the middle of their page, not of the box the example suggested: the box spans the page's
    working lines (the safe margin to the room kept free beside the fold), less what stands beside it, the design's gap
    away."""
    for b in boxes:
        if b["kind"] != "text" or b.get("align") != "center":
            continue
        middle = b["x"] + b["w"] / 2
        low, high = SAFE, width_mm - SAFE
        if kind == "spread":
            low, high = (SAFE, PAGE - GUTTER) if middle < PAGE else (PAGE + GUTTER, width_mm - SAFE)
        for o in boxes:
            if o is b or o["kind"] == "tip" or min(o["y"] + o["h"], b["y"] + b["h"]) - max(o["y"], b["y"]) <= 0:
                continue                                   # a badge lies over things; what is above or below leaves it be
            if o["x"] + o["w"] <= b["x"] + 0.5:
                low = max(low, o["x"] + o["w"] + gap)
            elif o["x"] >= b["x"] + b["w"] - 0.5:
                high = min(high, o["x"] - gap)
        if high - low >= min(b["w"], 30):
            b["x"], b["w"] = round(low, 2), round(high - low, 2)
    return boxes
