"""The pictures shown with a link on WhatsApp or Facebook, static/share/*.jpg. Run again after a cover or a name changes."""
from django.conf import settings
from django.core.management.base import BaseCommand
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from apps.magazines.collections import collections
from apps.magazines.seo import SLOGAN

SIZE = (1200, 630)
CREAM, INK, QUIET, GOLD = "#f3ebdd", "#12212b", "#62584a", "#96672b"


def font(name, size, weight, *, optical=None):
    face = ImageFont.truetype(settings.BASE_DIR / "static" / "fonts" / name, size)
    face.set_variation_by_axes([optical, weight] if face.get_variation_axes()[0]["name"] in (b"Optical Size", "Optical Size") else
                               [weight, optical] if optical else [weight])
    return face


def title(size):
    return font("bodonimoda/BodoniModa.ttf", size, 500, optical=28)


def lines(draw, text, face, width):
    rows = [""]
    for word in text.split():
        longer = f"{rows[-1]} {word}".strip()
        if rows[-1] and draw.textlength(longer, font=face) > width:
            rows.append(word)
        else:
            rows[-1] = longer
    return rows


def brand(draw, x, y):
    face = font("bodonimoda/BodoniModa.ttf", 40, 600, optical=28)
    draw.text((x, y), "CRÈM", font=face, fill=INK)
    draw.text((x + draw.textlength("CRÈM", font=face), y), "ÉDITION", font=face, fill=GOLD)


def words(draw, x, width, heading, under):
    """The name, the heading and a line under it, in the middle of the height."""
    big = 76
    while len(rows := lines(draw, heading, title(big), width)) > 3 or max(draw.textlength(r, font=title(big)) for r in rows) > width:
        big -= 4
    small = font("jost/Jost.ttf", 31, 400)
    below = [row for part in under.split("\n") for row in lines(draw, part, small, width)]
    step = round(big * 1.14)
    y = (SIZE[1] - (90 + step * len(rows) + 34 + 42 * len(below))) // 2
    brand(draw, x, y)
    y += 90
    for row in rows:
        draw.text((x, y), row, font=title(big), fill=INK)
        y += step
    y += 34
    for row in below:
        draw.text((x, y), row, font=small, fill=QUIET)
        y += 42


def save(picture, name):
    folder = settings.BASE_DIR / "static" / "share"
    folder.mkdir(exist_ok=True)
    picture.save(folder / f"{name}.jpg", quality=84, optimize=True, progressive=True)


class Command(BaseCommand):
    help = __doc__

    def handle(self, **options):
        fan = Image.open(settings.BASE_DIR / "static" / "step-1.webp").convert("RGBA")
        fan = fan.resize((620, round(620 * fan.height / fan.width)), Image.Resampling.LANCZOS)
        picture = Image.new("RGB", SIZE, CREAM)
        picture.paste(fan, (SIZE[0] - fan.width - 24, (SIZE[1] - fan.height) // 2), fan)
        words(ImageDraw.Draw(picture), 64, 480, "Your photos, made into a magazine", SLOGAN.replace(". ", ".\n"))
        save(picture, "home")

        for page in (page for group in collections() for page in group["pages"]):
            cover = Image.open(settings.BASE_DIR / "static" / "covers" / page["design"] / f"{page['slug']}.webp").convert("RGB")
            cover = cover.resize((round(540 * cover.width / cover.height), 540), Image.Resampling.LANCZOS)
            x, y = SIZE[0] - cover.width - 90, (SIZE[1] - cover.height) // 2
            shade = Image.new("L", SIZE, 0)
            ImageDraw.Draw(shade).rectangle((x + 8, y + 14, x + cover.width + 8, y + cover.height + 14), fill=90)
            picture = Image.new("RGB", SIZE, CREAM)
            picture.paste(INK, (0, 0), shade.filter(ImageFilter.GaussianBlur(16)))
            picture.paste(cover, (x, y))
            words(ImageDraw.Draw(picture), 64, x - 64 - 60, f"{page['name']} Magazine", "Made from your own photos")
            save(picture, page["slug"])
        self.stdout.write("static/share is up to date.")
