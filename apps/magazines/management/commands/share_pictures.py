"""The pictures shown with a link on WhatsApp or Facebook, static/share/*.jpg. Run again after a cover or a name changes."""
from django.conf import settings
from django.core.management.base import BaseCommand
from PIL import Image, ImageDraw

from apps.magazines.collections import collections
from apps.magazines.seo import SLOGAN
from apps.magazines.sharing import CARD, PAPER, card, words


def save(picture, name):
    folder = settings.BASE_DIR / "static" / "share"
    folder.mkdir(exist_ok=True)
    picture.save(folder / f"{name}.jpg", quality=84, optimize=True, progressive=True)


class Command(BaseCommand):
    help = __doc__

    def handle(self, **options):
        fan = Image.open(settings.BASE_DIR / "static" / "step-1.webp").convert("RGBA")
        fan = fan.resize((620, round(620 * fan.height / fan.width)), Image.Resampling.LANCZOS)
        picture = Image.new("RGB", CARD, PAPER)
        picture.paste(fan, (CARD[0] - fan.width - 24, (CARD[1] - fan.height) // 2), fan)
        words(ImageDraw.Draw(picture), 64, 480, "Your life.\nYour cover story.", SLOGAN.replace(". ", ".\n"), most=2)
        save(picture, "home")

        for page in (page for group in collections() for page in group["pages"]):
            cover = Image.open(settings.BASE_DIR / "static" / "covers" / page["design"] / f"{page['slug']}.webp").convert("RGB")
            save(card(cover, f"{page['name']} Magazine", "Made from your own photos"), page["slug"])
        self.stdout.write("static/share is up to date.")
