"""The covers the first page turns through, static/covers/<design>/more/: for each of a look's three photographs (config/
samples/) the cover whole, the photograph alone and the name alone (on nothing), the words of the first cover alone (they
stay over every photograph) and <look>.json, where each letter of each name ends, for the typing, and the colour of the
caret that types it. Wedding is drawn on its own cover; Birthday and New Baby on covers made for the first page alone,
tools/cover_turns/<look>.json, that no magazine uses. Drawn by the same resolver and renderer as every magazine. Run
inside Docker, LOOK=wedding (the default), birthday or new-baby:
    MSYS_NO_PATHCONV=1 docker compose exec -T -w /app -e PYTHONPATH=/app -e LOOK=birthday web python - < tools/cover_turns.py
"""
import django, os, json
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings"); django.setup()
from django.conf import settings
from PIL import Image, ImageChops
import numpy as np
from apps.layouts import registry
from apps.layouts.registry import parse_template
from apps.layouts.resolver import Facts, Setting, resolve
from apps.layouts.schema import Content, PhotoPlacement
from apps.magazines import looks
from apps.magazines.management.commands.sample_covers import File, SIZE
from apps.rendering.images import Asset
from apps.rendering.pdf import rasterise, render_bytes
# the words of one real day, as long as the sample cover's, so that every line keeps its place
WEDDING = {"issue_label": "", "number": "90", "headline": "Loved ones", "subtitle": "who danced",
           "subtitle_more": "until sunrise", "teaser_three": "The proposal by the lake", "teaser_three_note": "She said yes in the rain",
           "teaser_four": "Our\nvows", "teaser_four_note": "Written at midnight,\nread at noon",
           "teaser_one": "Our barn\nin Devon", "teaser_one_note": "Fairy lights and\none long table",
           "teaser_two": "Her dress,\nGran's veil", "teaser_two_note": "Three fittings and\na last-minute stitch",
           "teaser_five": "First\ndance", "teaser_five_note": "Two left feet,\nsix lessons\nand a waltz"}
BIRTHDAY = {"issue_label": "", "headline": "The night\nwe turned\nthirty", "subtitle": "and danced until",
            "subtitle_more": "the candles ran out", "teaser_three": "The wobbly\ncake", "teaser_three_note": "Three layers,\none brave pair of hands",
            "teaser_four": "Who\ncame", "teaser_four_note": "Old friends,\nnew faces",
            "teaser_one": "Surprise!", "teaser_one_note": "How we kept\nthe secret for weeks",
            "teaser_two": "The\ntoast", "teaser_two_note": "Dad's speech,\nmercifully short",
            "teaser_five": "Last\nsong", "teaser_five_note": "At two in the\nmorning, everyone\nsang"}
NEW_BABY = {"issue_label": "", "headline": "Welcome\nhome", "subtitle": "Our first week",
            "subtitle_more": "as a family of three", "teaser_three": "Grandma's first cuddle", "teaser_three_note": "She cried,\nthen so did we",
            "teaser_four": "First\nbath", "teaser_four_note": "Tears, bubbles\nand a rubber duck",
            "teaser_one": "Tiny\nfingers", "teaser_one_note": "Ten of them,\nwe counted twice",
            "teaser_five": "Sleep?", "teaser_five_note": "What sleep?\nNotes from\nthree in the morning"}
LOOKS = {   # the photographs (stem, the name on the cover, file in config/samples), the words, the colour of the name
    "wedding": ([("wedding-1", "Wedding", "wedding.jpg"), ("wedding-2", "Forever", "more/wedding-2.jpg"), ("wedding-3", "Ana&Dan", "more/wedding-3.jpg")], WEDDING, ""),
    "birthday": ([("birthday-1", "Birthday", "more/birthday-1.jpg"), ("birthday-2", "Wish Big", "more/birthday-2.jpg"), ("birthday-3", "Cheers!", "more/birthday-3.jpg")], BIRTHDAY, "#FFD166"),
    "new-baby": ([("new-baby-1", "New Baby", "more/new-baby-1.jpg"), ("new-baby-2", "Little Ava", "more/new-baby-2.jpg"), ("new-baby-3", "Hello Leo", "more/new-baby-3.jpg")], NEW_BABY, "#3D6B99"),
}
slug = os.environ.get("LOOK", "wedding"); page = looks.looks()[slug]
photos, WORDS, colour = LOOKS[slug]
own = settings.BASE_DIR / "tools" / "cover_turns" / f"{slug}.json"
template = parse_template(own.read_text("utf-8")) if own.exists() else registry.get_template(looks.own_cover(slug))
masthead = looks.masthead(slug) | ({"color": colour} if colour else {})
# the name drawn in another face on the first page alone (its magazines keep the look's): Birthday in capitals of a Didone,
# a high-contrast serif in the manner of the great fashion mastheads (Bodoni Moda, OFL)
FACE = {"birthday": ("BodoniModa", 0.0)}
if slug in FACE:
    face, tracking = FACE[slug]
    ascent, descent = looks.metrics(face, True)
    masthead |= {"font": face, "uppercase": True, "tracking": tracking, "ascent": ascent, "descent": descent, "even": True}
# letters set closer by eye, pair by pair (em, after the font's own kerning), for one name on the first page alone: the
# renderer is told through its advances, only while this tool draws
# every name of the look: letters a hollow keeps apart (D A, A Y, R T, L T...) much closer, all the others a little
OPEN = {a + b for a in "ADLRTVWYFPKO" for b in "AVWYTJO" if (a in "TVWYF") != (b in "TVWY") or a + b in {"DA", "OA", "RT", "AT", "TA"}}
PAIRS = {name.upper(): ({p: -0.10 for p in OPEN}, -0.03) for _, name, _ in photos} if slug == "birthday" else {}
from apps.rendering import text as rendering_text
_placed = rendering_text.placed


def closer(text, font, tracking=0, even=False):
    found = _placed(text, font, tracking, even)
    whole = next((n for n in PAIRS if n.startswith(text.upper())), None) if text.strip() else None
    if whole is None or font != masthead.get("font"):
        return found
    pairs, rest = PAIRS[whole]
    text = whole[:len(text)]
    return tuple(a + (pairs.get(whole[i:i + 2], rest) if i < len(text) - 1 else 0) for i, a in enumerate(found))


rendering_text.placed = closer
caret = colour or masthead.get("color") or "#C20255"
BARCODE = {"new-baby": "edge_left"}
BARE = {"new-baby": {"headline"}}      # lines drawn without the soft shadow the resolver gives where they read less
# Birthday and New Baby set their titles closer than the design does: for these covers alone, in this run alone
TIGHT = {"birthday": -0.04, "new-baby": -0.04}
if slug in TIGHT:
    style = registry.get_style(page["design"])
    for key in ("cover_caps", "cover_display"):
        style.text_styles[key] = style.text_styles[key].model_copy(update={"tracking": TIGHT[slug]})      # where the bar code stands, when not where the resolver would choose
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
    """The cover with only so much of its name, set as the resolver sets the whole of it (in capitals where it is)."""
    text = text.upper() if masthead.get("uppercase") else text
    return inst.model_copy(update={"elements": [e.model_copy(update={"text": text}) if getattr(e, "slot", "") == "masthead" else e for e in inst.elements]})

out = []
for stem, name, src in photos:
    image = Image.open(settings.BASE_DIR / "config" / "samples" / src).convert("RGB")
    texts = {"masthead": name} | {k: v for k, v in WORDS.items() if k in template.text_slots}
    content = Content(template_id=template.id, photos={e.slot: PhotoPlacement(asset_id="sample") for e in template.images}, texts=texts, role="cover")
    setting = Setting(page["design"], title=page["name"], masthead=masthead, accent=looks.accent(slug) or colour, facts={"sample": Facts(*image.size)}, colours="" if slug == "wedding" else "accent", barcode_at=BARCODE.get(slug, ""),
                      tone=lambda asset, box: looks.patches(image, box))
    inst = resolve(content, setting, 1, template=template)
    # the name without the light shadow round its letters: over hair it reads as a white haze, and the photographs change under it
    # so too the lines named in BARE: New Baby's headline reads on its grey without the white behind it
    inst = inst.model_copy(update={"elements": [e.model_copy(update={"shadow": None, "shadow_strength": 0}) if getattr(e, "slot", "") in {"masthead", *BARE.get(slug, ())} else e for e in inst.elements]})
    full, bare = picture(inst, image), picture(with_name(inst, ""), image)
    full.save(folder / f"{stem}.webp", "WEBP", quality=86)
    shots = [e.slot for e in template.images]
    only = lambda keep: inst.model_copy(update={"elements": [e for e in inst.elements if keep(e)]})
    picture(only(lambda e: getattr(e, "slot", "") in shots), image).save(folder / f"{stem}-photo.webp", "WEBP", quality=86)   # the photograph alone
    matte(only(lambda e: getattr(e, "slot", "") in shots + ["masthead"]), image).save(folder / f"{stem}-name.webp", "WEBP", lossless=True)
    if stem == photos[0][0]:                     # the words of the first cover stay, whatever photograph is under them
        matte(with_name(inst, ""), image).save(folder / f"{slug}-words.webp", "WEBP", lossless=True)
    mask = lambda pic: ImageChops.difference(pic, bare).convert("L").point(lambda v: 255 if v > 40 else 0).getbbox()
    box = mask(full)
    edges = []
    for k in range(1, len(name) + 1):        # where each letter typed so far ends, as a share of the cover's width
        part = mask(picture(with_name(inst, name[:k]), image)) if name[:k].strip() else None
        edges.append(round((part[2] + 2) / SIZE[0] * 100, 2) if part else (edges[-1] if edges else round(box[0] / SIZE[0] * 100, 2)))
    out.append({"image": f"{stem}.webp", "photo": f"{stem}-photo.webp", "words": f"{slug}-words.webp", "named": f"{stem}-name.webp", "name": name, "band": [round((box[1] - 6) / SIZE[1] * 100, 2), round((box[3] + 6) / SIZE[1] * 100, 2)],
                "start": round((box[0] - 4) / SIZE[0] * 100, 2), "edges": edges, "caret": caret})
    print(stem, box, edges)
(folder / f"{slug}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
