"""The covers the first page turns through, static/covers/<design>/more/: for each photograph of config/samples/<look>.jpg
and config/samples/more/<look>-2.jpg ... the cover whole, the photograph alone and the name alone (on nothing), the words
of the first cover alone (they stay over every photograph) and <look>.json, where each letter of each name ends, for
the typing. Drawn by the same resolver and renderer as every magazine. Run inside Docker:
    MSYS_NO_PATHCONV=1 docker compose exec -T -w /app -e PYTHONPATH=/app web python - < tools/cover_turns.py
"""
import django, os, json
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings"); django.setup()
from django.conf import settings
from PIL import Image, ImageChops
import numpy as np
from apps.layouts import registry
from apps.layouts.resolver import Facts, Setting, resolve
from apps.layouts.schema import Content, PhotoPlacement
from apps.magazines import looks
from apps.magazines.management.commands.sample_covers import File, SIZE
from apps.rendering.images import Asset
from apps.rendering.pdf import rasterise, render_bytes
slug = "wedding"; page = looks.looks()[slug]
template = registry.get_template(looks.own_cover(slug))
folder = settings.BASE_DIR / "static" / "covers" / page["design"] / "more"; folder.mkdir(exist_ok=True)

def picture(inst, image):
    pdf = render_bytes([inst], source=File(image), assets={"sample": Asset("sample", *image.size, "")})
    return rasterise(pdf, dpi=180).convert("RGB").resize(SIZE, Image.Resampling.LANCZOS)

def matte(inst, image):
    """What is drawn over the photograph, on nothing: drawn once over white and once over black, each pixel's
    see-through share is how far apart the two are, its colour what it adds over black."""
    on = {c: np.asarray(picture(inst, Image.new("RGB", image.size, c)), dtype=float) for c in ("white", "black")}
    alpha = np.clip(1 - (on["white"] - on["black"]).mean(axis=2) / 255, 0, 1)
    colour = np.clip(on["black"] / np.maximum(alpha, 1e-3)[..., None], 0, 255)
    return Image.fromarray(np.dstack([colour, alpha * 255]).astype("uint8"), "RGBA")

def with_name(inst, text):
    return inst.model_copy(update={"elements": [e.model_copy(update={"text": text}) if getattr(e, "slot", "") == "masthead" else e for e in inst.elements]})

out = []
# the words of one real wedding, as long as the sample cover's, so that every line keeps its place
WORDS = {"issue_label": "", "number": "90", "headline": "Loved ones", "subtitle": "who danced",
         "subtitle_more": "until sunrise", "teaser_three": "The proposal by the lake", "teaser_three_note": "She said yes in the rain",
         "teaser_four": "Our\nvows", "teaser_four_note": "Written at midnight,\nread at noon",
         "teaser_one": "Our barn\nin Devon", "teaser_one_note": "Fairy lights and\none long table",
         "teaser_two": "Her dress,\nGran's veil", "teaser_two_note": "Three fittings and\na last-minute stitch",
         "teaser_five": "First\ndance", "teaser_five_note": "Two left feet,\nsix lessons\nand a waltz"}
for stem, name, src in [("wedding-1", "Wedding", "wedding.jpg"), ("wedding-2", "Forever", "more/wedding-2.jpg"), ("wedding-3", "Ana&Dan", "more/wedding-3.jpg")]:
    image = Image.open(settings.BASE_DIR / "config" / "samples" / src).convert("RGB")
    texts = {"masthead": name} | {k: v for k, v in WORDS.items() if k in template.text_slots}
    content = Content(template_id=template.id, photos={e.slot: PhotoPlacement(asset_id="sample") for e in template.images}, texts=texts, role="cover")
    setting = Setting(page["design"], title=page["name"], masthead=looks.masthead(slug), accent=looks.accent(slug), facts={"sample": Facts(*image.size)},
                      tone=lambda asset, box: looks.patches(image, box))
    inst = resolve(content, setting, 1)
    # the name without the light shadow round its letters: over hair it reads as a white haze, and the photographs change under it
    inst = inst.model_copy(update={"elements": [e.model_copy(update={"shadow": None, "shadow_strength": 0}) if getattr(e, "slot", "") == "masthead" else e for e in inst.elements]})
    full, bare = picture(inst, image), picture(with_name(inst, ""), image)
    full.save(folder / f"{stem}.webp", "WEBP", quality=86)
    shots = [e.slot for e in template.images]
    only = lambda keep: inst.model_copy(update={"elements": [e for e in inst.elements if keep(e)]})
    picture(only(lambda e: getattr(e, "slot", "") in shots), image).save(folder / f"{stem}-photo.webp", "WEBP", quality=86)   # the photograph alone
    matte(only(lambda e: getattr(e, "slot", "") in shots + ["masthead"]), image).save(folder / f"{stem}-name.webp", "WEBP", lossless=True)
    if stem == "wedding-1":                     # the words of the first cover stay, whatever photograph is under them
        matte(with_name(inst, ""), image).save(folder / f"{slug}-words.webp", "WEBP", lossless=True)
    mask = lambda pic: ImageChops.difference(pic, bare).convert("L").point(lambda v: 255 if v > 40 else 0).getbbox()
    box = mask(full)
    edges = []
    for k in range(1, len(name) + 1):        # where each letter typed so far ends, as a share of the cover's width
        part = mask(picture(with_name(inst, name[:k]), image)) if name[:k].strip() else None
        edges.append(round((part[2] + 2) / SIZE[0] * 100, 2) if part else (edges[-1] if edges else round(box[0] / SIZE[0] * 100, 2)))
    out.append({"image": f"{stem}.webp", "photo": f"{stem}-photo.webp", "words": f"{slug}-words.webp", "named": f"{stem}-name.webp", "name": name, "band": [round((box[1] - 6) / SIZE[1] * 100, 2), round((box[3] + 6) / SIZE[1] * 100, 2)],
                "start": round((box[0] - 4) / SIZE[0] * 100, 2), "edges": edges})
    print(stem, box, edges)
(folder / f"{slug}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
