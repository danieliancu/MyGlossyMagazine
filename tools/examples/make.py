"""Draws the example magazine of a look that has pages of its own, from a plan: which layout on every page, which photo in
every place and the words, all written by hand. Nothing is composed, analysed or written by the AI, and no database is used.

    .venv\\Scripts\\python tools\\examples\\make.py wedding            # into data\\working\\examples\\wedding, to look at
    .venv\\Scripts\\python tools\\examples\\make.py wedding --publish  # into editorial_templates\\looks\\wedding\\examples

    .venv\\Scripts\\python tools\\examples\\make.py wedding --in fr [--publish]     # with its words in French, into examples\\fr
    --check: only says which words do not fit, without drawing

The words of another language are tools/examples/<look>.<language>.json: "contents" and "pages" in the order of the plan, each page
with its texts only. The plan is tools/examples/<look>.json; its photos are in tools/examples/<look>/ (only photos one may show in public).
"""
import datetime
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from PIL import Image, ImageOps  # noqa: E402

from apps.layouts import registry  # noqa: E402
from apps.layouts.resolver import Facts, Setting, inside_photos, resolve  # noqa: E402
from apps.layouts.schema import Content, PhotoPlacement  # noqa: E402
from apps.magazines import looks  # noqa: E402
from apps.magazines.languages import dated, get_language  # noqa: E402
from apps.rendering.images import Asset  # noqa: E402
from apps.rendering.pdf import rasterise, render_bytes  # noqa: E402

SIZE = (909, 1286)           # as the pages of the other examples


class Photos:
    def __init__(self, folder):
        self.folder, self.cache = folder, {}

    def open(self, asset):
        if asset.id not in self.cache:
            with Image.open(self.folder / asset.id) as image:
                self.cache[asset.id] = ImageOps.exif_transpose(image).convert("RGB")
        return self.cache[asset.id]


def main(look, publish, language="en", check=False):
    plan = json.loads((HERE / f"{look}.json").read_text("utf-8"))
    if language != "en":                    # the same pages and photographs, other words: every place of the plan has its own
        words = json.loads((HERE / f"{look}.{language}.json").read_text("utf-8"))
        if len(words["pages"]) != len(plan["pages"]) or len(words["contents"]) != len(plan["contents"]):
            sys.exit("The pages or the contents are not as many as in the plan.")
        plan["contents"] = [[title, row[1], line] for row, (title, line) in zip(plan["contents"], words["contents"])]
        for n, (page, texts) in enumerate(zip(plan["pages"], words["pages"]), 1):
            if set(texts) != set(page.get("texts", {})):
                sys.exit(f"Page {n} of the plan ({page['template']}): {sorted(set(texts) ^ set(page.get('texts', {})))} in one of the two only.")
            page["texts"] = texts
    design, photos = plan["design"], Photos(HERE / look)
    names = {name for page in plan["pages"] for name in page.get("photos", {}).values()}
    missing = sorted(n for n in names if not (photos.folder / n).exists())
    if missing:
        sys.exit(f"These photos are not in {photos.folder}: {', '.join(missing)}")
    assets = {n: Asset(n, *photos.open(Asset(n, 1, 1, n)).size, n) for n in names}
    setting = Setting(design, title=plan["title"], contents=[tuple(row) for row in plan["contents"]], masthead=looks.masthead(look),
                      accent=looks.accent(look),   # its colour (Wedding pink)
                      facts={n: Facts(a.width, a.height, tuple(plan.get("focus", {}).get(n, (0.5, 0.45)))) for n, a in assets.items()},
                      barcode=False, look=look)      # its own type and the rules, as in a magazine
    today = get_language(language).month(datetime.date.today())
    contents, number = [], 1
    for page in plan["pages"]:              # the photographs the contents page repeats, from the pages they stand on
        template = registry.get_template(page["template"])
        contents.append((number, Content(template_id=template.id, role=page.get("role", ""),
                                         photos={slot: PhotoPlacement(asset_id=name, mirror=slot in page.get("mirror", ())) for slot, name in page.get("photos", {}).items()})))
        number += template.span
    setting.inside = inside_photos(contents)
    setting.tone = lambda asset, box: looks.patches(looks.thumb(str(photos.folder / asset)), box)    # numbers that read on the photo
    out = ROOT / "data" / "working" / "examples" / (look if language == "en" else f"{look}-{language}")
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    number, problems = 1, []
    for page in plan["pages"]:
        template = registry.get_template(page["template"])
        texts = {slot: dated(words, today) for slot, words in page.get("texts", {}).items()}     # {date}: this month
        if language != "en":                    # the layout's own words (Thank you!), as a magazine in that language has them
            label = get_language(language).label
            texts |= {e.slot: label(e.default_text) for e in template.texts if e.default_text and e.slot not in texts}
        content = Content(template_id=template.id, texts=texts, role=page.get("role", ""), art=page.get("art", {}),
                          photos={slot: PhotoPlacement(asset_id=name, mirror=slot in page.get("mirror", ())) for slot, name in page.get("photos", {}).items()})
        instance = resolve(content, setting, number)
        problems += [f"page {number} ({template.id}): {e.id} does not fit" for e in instance.elements if getattr(e, "overflow", False)]
        if check:
            number += template.span
            continue
        pdf = render_bytes([instance], photos, assets)
        for side in range(template.span):
            picture = rasterise(pdf, side, 130).convert("RGB").resize(SIZE, Image.Resampling.LANCZOS)
            picture.save(out / f"{number:02d}.jpg", quality=88, optimize=True)
            number += 1
    print(f"{number - 1} pages in {out}")
    for problem in problems:
        print("  ", problem)
    if publish:
        target = ROOT / "editorial_templates" / "looks" / look / "examples"     # each look's own folder
        target = target if language == "en" else target / language
        target.mkdir(parents=True, exist_ok=True)
        for old in target.glob("*.jpg"):
            old.unlink()
        for page in out.glob("*.jpg"):
            shutil.copy2(page, target)
        print(f"published in {target}")


if __name__ == "__main__":
    main(sys.argv[1], "--publish" in sys.argv[2:], sys.argv[sys.argv.index("--in") + 1] if "--in" in sys.argv else "en", "--check" in sys.argv)
