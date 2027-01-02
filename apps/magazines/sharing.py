"""Sharing a magazine on social media. Its owner makes a link that nobody can guess and can take it back.
Whoever has the link sees the magazine as it is now, to leaf through from its cover, as it would be printed (no blind
text), and nothing else: not the photographs by themselves, not the name of the owner."""
import hashlib
import io
import json
import secrets
import threading
import time
from collections import OrderedDict
from urllib.parse import quote, urlencode

from django.conf import settings
from django.db.models import TextField
from django.db.models.functions import Cast
from django.urls import reverse
from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageFont

from apps.layouts.schema import Instance
from apps.rendering.images import LibrarySource, load_assets
from apps.rendering.pdf import RENDERER_VERSION, drawings, rasterise, render_bytes, write_atomic

from . import services
from .models import Issue
from .seo import NAME, origin

CARD = (1200, 630)           # beside a link on Facebook, WhatsApp, X...
POST = (1080, 1350)          # a picture to post: the tallest that Instagram shows whole, and fine everywhere else
KINDS = ("card", "post")
DRAWN = "3"                  # changes when the pictures below are drawn differently
PAPER, INK, QUIET = "#eceef0", "#12212b", "#5c6168"
METAL = ((0, "#86652a"), (.25, "#ab843a"), (.5, "#8f6f35"), (.75, "#b08a42"), (1, "#86652a"))    # CHIQUE, as .brand in site.css


# --- the link ------------------------------------------------------------------------------

def open_link(issue):
    """The token of the link; the same one until sharing is stopped. This is no change to the magazine itself."""
    Issue.objects.filter(pk=issue.pk, share="").update(share=secrets.token_urlsafe(16))
    issue.refresh_from_db(fields=["share"])
    return issue.share


def close_link(issue):
    Issue.objects.filter(pk=issue.pk).update(share="")


def picture_path(issue, kind):
    return reverse("shared_picture", args=[issue.share, kind, key(issue)])


def outlets(request, issue):
    """Everything the dialog needs: the address, the picture and where each button leads."""
    base = origin(request)
    address, picture = base + reverse("shared", args=[issue.share]), picture_path(issue, "post")
    words = f"{issue.title}, a magazine made from photos"
    ask = lambda to, /, **fields: f"{to}?{urlencode(fields, quote_via=quote)}"
    return {"address": address, "picture": picture, "title": issue.title, "text": words, "to": {
        "whatsapp": ask("https://wa.me/", text=f"{words}: {address}"),
        "facebook": ask("https://www.facebook.com/sharer/sharer.php", u=address),
        "x": ask("https://x.com/intent/post", text=words, url=address),
        "pinterest": ask("https://www.pinterest.com/pin/create/button/", url=address, media=base + picture, description=words),
        "email": ask("mailto:", subject=words, body=f"{words}:\n{address}")}}


def about(request, issue):
    """What base.html tells the networks about the page behind the link. Search engines leave it out."""
    return {"title": f"{issue.title} | {NAME}", "shared": issue.title, "description": "A magazine made from photos. Leaf through it and make one from your own.",
            "address": origin(request) + reverse("shared", args=[issue.share]), "image": origin(request) + picture_path(issue, "card"),
            "listed": False, "data": ""}


# --- the pages ------------------------------------------------------------------------------

LAID = OrderedDict()         # {magazine: (stamp, when, pages)} of those looked at last: a browser asks for every page by itself
LAID_FOR, LAID_MOST = 600, 16
_laying = [threading.Lock() for _ in range(16)]


def _stamp(issue):
    """Changes with anything of the magazine that its pages are laid out from; read without opening the pages."""
    rows = issue.units.order_by("first_page").annotate(c=Cast("content", TextField()), i=Cast("instance", TextField())).values_list("pk", "first_page", "c", "i")
    own = [issue.updated_at, issue.style_id, issue.look, issue.title, issue.language, issue.product, issue.page_count, issue.bleed_mm, issue.story,
           issue.access, issue.edits, issue.copy]
    return hashlib.sha256(json.dumps([own, list(rows)], default=str).encode()).hexdigest()


def printed(issue):
    """The pages of a shared magazine as they are printed, without blind text; to be read only, nothing of this is saved.
    Laid out once for all its pages, and again when the magazine changes."""
    stamp = _stamp(issue)
    with _laying[issue.pk.int % len(_laying)]:             # the first page asked for lays them out, the others wait for it
        known = LAID.get(issue.pk)
        if known and known[0] == stamp and time.monotonic() - known[1] < LAID_FOR:
            return known[2]
        units = list(issue.units.order_by("first_page"))
        services.without_placeholders(issue, units)
        LAID[issue.pk] = (stamp, time.monotonic(), units)
        LAID.move_to_end(issue.pk)
        while len(LAID) > LAID_MOST:
            LAID.popitem(last=False)
        return units


# --- the pictures --------------------------------------------------------------------------

def _cover(issue):
    """The cover as it is printed, without blind text, and the photographs on it."""
    unit = issue.units.first()
    services.without_placeholders(issue, [unit])          # nothing of this is saved
    instance = Instance.model_validate(unit.instance)
    return instance, load_assets(e.asset_id for e in instance.elements if e.type == "image")


def key(issue, cover=None):
    """Names the exact look of the cover, so that the networks fetch a new picture after a change."""
    instance, assets = cover or _cover(issue)
    stamp = [instance.model_dump_json(), issue.title, *sorted(a.sha256 for a in assets.values()), RENDERER_VERSION, DRAWN, drawings(instance)]
    return hashlib.sha256(json.dumps(stamp).encode()).hexdigest()[:16]


def picture(issue, kind):
    """The file of one of KINDS, drawn when it is first asked for. It is cleared away with the page previews."""
    cover = _cover(issue)
    name = key(issue, cover)
    path = settings.WORKING_DIR / "previews" / name[:2] / f"share_{name}_{kind}.jpg"
    if not path.exists():
        instance, assets = cover
        page = rasterise(render_bytes([instance], LibrarySource("proxy"), assets), 0, 110)
        buffer = io.BytesIO()
        (card if kind == "card" else post)(page, issue.title).save(buffer, "JPEG", quality=88, optimize=True, progressive=True)
        write_atomic(path, buffer.getvalue())
    return path


def stand(size, cover, x, y):
    """A cover with its shadow on the site's paper."""
    shade = Image.new("L", size, 0)
    ImageDraw.Draw(shade).rectangle((x + 8, y + 14, x + cover.width + 8, y + cover.height + 14), fill=90)
    picture = Image.new("RGB", size, PAPER)
    picture.paste(INK, (0, 0), shade.filter(ImageFilter.GaussianBlur(16)))
    picture.paste(cover, (x, y))
    return picture


def _high(cover, height):
    return cover.resize((round(height * cover.width / cover.height), height), Image.Resampling.LANCZOS)


def card(cover, heading, under="A magazine made from photos"):
    cover = _high(cover, 540)
    x = CARD[0] - cover.width - 90
    picture = stand(CARD, cover, x, (CARD[1] - cover.height) // 2)
    words(ImageDraw.Draw(picture), 64, x - 64 - 60, heading, under)
    return picture


def post(cover, heading):
    cover = _high(cover, 1160)
    picture = stand(POST, cover, (POST[0] - cover.width) // 2, 64)
    draw = ImageDraw.Draw(picture)
    brand(draw, (POST[0] - brand_width(draw)) // 2, 1262)
    return picture


def font(name, size, weight, *, optical=None):
    face = ImageFont.truetype(settings.BASE_DIR / "static" / "fonts" / name, size)
    face.set_variation_by_axes([optical, weight] if face.get_variation_axes()[0]["name"] in (b"Optical Size", "Optical Size") else
                               [weight, optical] if optical else [weight])
    return face


def title(size):
    return font("bodonimoda/BodoniModa.ttf", size, 500, optical=28)


def lines(draw, text, face, width):
    """The rows of a text as wide as the width allows; a line break in the text always starts a row."""
    rows = []
    for part in text.split("\n"):
        rows.append("")
        for word in part.split():
            longer = f"{rows[-1]} {word}".strip()
            if rows[-1] and draw.textlength(longer, font=face) > width:
                rows.append(word)
            else:
                rows[-1] = longer
    return rows


GAP = 4                        # a little room between CHIQUE and MAGAZINE, as .08em on the site


def _brand():
    """The two halves of the name, joined as in the logo of the site."""
    face = font("cormorantgaramond/CormorantGaramond.woff2", 46, 600)
    return [("CHIQUE", face), ("MAGAZINE", face)]


def _metal(at):
    (a, one), (b, two) = next((p, q) for p, q in zip(METAL, METAL[1:]) if at <= q[0])
    share = (at - a) / (b - a)
    return tuple(round(m + (n - m) * share) for m, n in zip(ImageColor.getrgb(one), ImageColor.getrgb(two)))


def brand_width(draw):
    return sum(draw.textlength(half, font=face) for half, face in _brand()) + GAP


def brand(draw, x, y):
    """CHIQUE in gold, MAGAZINE in the colour of the words."""
    for nth, (half, face) in enumerate(_brand()):
        left, wide = x, draw.textlength(half, font=face)
        for i, letter in enumerate(half):
            at = x + draw.textlength(half[:i + 1], font=face) - draw.textlength(letter, font=face)       # as set in the word, closer pairs too
            draw.text((at, y), letter, font=face, fill=INK if nth else _metal((at + draw.textlength(letter, font=face) / 2 - left) / wide))
        x += draw.textlength(half, font=face) + GAP


def words(draw, x, width, heading, under, most=3):
    """The name, the heading (in at most that many rows) and a line under it, in the middle of the height."""
    big = 76
    while len(rows := lines(draw, heading, title(big), width)) > most or max(draw.textlength(r, font=title(big)) for r in rows) > width:
        big -= 4
    small = font("jost/Jost.ttf", 31, 400)
    below = [row for part in under.split("\n") for row in lines(draw, part, small, width)]
    step = round(big * 1.14)
    y = (CARD[1] - (90 + step * len(rows) + 34 + 42 * len(below))) // 2
    brand(draw, x, y)
    y += 90
    for row in rows:
        draw.text((x, y), row, font=title(big), fill=INK)
        y += step
    y += 34
    for row in below:
        draw.text((x, y), row, font=small, fill=QUIET)
        y += 42
