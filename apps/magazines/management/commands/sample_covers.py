"""The sample covers of the looks that have a cover of their own, static/covers/<design>/<look>.webp and its blank copy
(blank/<look>.webp, without the name, for the title typed on /new): drawn from config/samples/<look>.jpg by the same
resolver and renderer as every magazine, so the name, its colour and the shadow round its letters are what a magazine
with that photo gets. Run again after the layout, the look, the fonts or the spacing change; then share_pictures."""
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from PIL import Image

from apps.layouts import registry
from apps.layouts.resolver import Facts, Setting, resolve
from apps.layouts.schema import Content, PhotoPlacement
from apps.magazines import looks
from apps.rendering.images import Asset
from apps.rendering.pdf import rasterise, render_bytes

SIZE = (720, 1018)          # as every sample cover


class File:
    """The sample photograph, as the renderer asks for it."""

    def __init__(self, image):
        self.image = image

    def open(self, asset):
        return self.image


def drawn(template, slug, page, image, name):
    texts = {"masthead": name} | {k: v.replace("{date}", "May 2027") for k, v in looks.cover_words(slug).items() if k in template.text_slots}
    content = Content(template_id=template.id, photos={e.slot: PhotoPlacement(asset_id="sample") for e in template.images},
                      texts=texts, role="cover")
    setting = Setting(page["design"], title=page["name"], masthead=looks.masthead(slug), accent=looks.accent(slug), facts={"sample": Facts(*image.size)},
                      tone=lambda asset, box: looks.patches(image, box))
    pdf = render_bytes([resolve(content, setting, 1)], source=File(image), assets={"sample": Asset("sample", *image.size, "")})
    return rasterise(pdf, dpi=180).convert("RGB").resize(SIZE, Image.Resampling.LANCZOS)


class Command(BaseCommand):
    help = __doc__

    def handle(self, **options):
        for slug, page in looks.looks().items():
            source = settings.BASE_DIR / "config" / "samples" / f"{slug}.jpg"
            if not looks.own_cover(slug) or not source.exists():
                continue
            template, image = registry.get_template(looks.own_cover(slug)), Image.open(source).convert("RGB")
            folder = settings.BASE_DIR / "static" / "covers" / page["design"]
            drawn(template, slug, page, image, page["name"]).save(folder / f"{slug}.webp", "WEBP", quality=86)
            drawn(template, slug, page, image, "").save(folder / "blank" / f"{slug}.webp", "WEBP", quality=86)
            self.stdout.write(f"{page['design']}/{slug}.webp")
        call_command("share_pictures", stdout=self.stdout)
