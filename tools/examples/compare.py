"""Puts a page of a real magazine and our page side by side, one over the other at 50%, and their outlines together, to see
how faithfully our layout follows the example's arrangement (docs/laborator-layout.md, stage 1).

    python tools/examples/compare.py docs/exemple/wedding/2_country_charm.jpg editorial_classic_wedding_charm
    python tools/examples/compare.py docs/exemple/wedding/2_country_charm.jpg left.jpg right.jpg

Our page is either a layout of the collection's example magazine (tools/examples/<collection>.json, as published by
make.py --publish), or one or two page images (two make a spread). The collection is the example's folder.
The results go to docs/exemple/<collection>/compare/, which is not in git.
"""
import json
import os
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageOps

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

EXAMPLE_OUTLINE = (220, 40, 40)      # red: the example
OUR_OUTLINE = (30, 90, 220)          # blue: our page


def our_pages_from_example_magazine(look, template_id):
    """The published pages of the example magazine on which this layout stands."""
    plan_file = HERE / f"{look}.json"
    if not plan_file.exists():
        sys.exit(f"There is no example magazine for {look}: {plan_file} is missing.")
    sys.path.insert(0, str(ROOT))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from apps.layouts import registry

    plan = json.loads(plan_file.read_text("utf-8"))
    folder = ROOT / "editorial_templates" / plan["design"] / "examples" / look
    number = 1
    for page in plan["pages"]:
        span = registry.get_template(page["template"]).span
        if page["template"] in (template_id, f"{plan['design']}_{template_id}"):
            files = [folder / f"{number + side:02d}.jpg" for side in range(span)]
            missing = [str(f) for f in files if not f.exists()]
            if missing:
                sys.exit(f"Not published yet: {', '.join(missing)}. Run make.py {look} --publish.")
            return files
        number += span
    sys.exit(f"{template_id} is not in the example magazine {plan_file.name}.")


def joined(files):
    pages = [Image.open(f).convert("RGB") for f in files]
    height = pages[0].height
    pages = [p if p.height == height else p.resize((round(p.width * height / p.height), height)) for p in pages]
    spread = Image.new("RGB", (sum(p.width for p in pages), height), "white")
    x = 0
    for page in pages:
        spread.paste(page, (x, 0))
        x += page.width
    return spread


def outline(image, colour):
    edges = ImageOps.grayscale(image).filter(ImageFilter.GaussianBlur(1.2)).filter(ImageFilter.FIND_EDGES)
    mask = edges.point(lambda v: 255 if v > 18 else 0)
    layer = Image.new("RGBA", image.size, colour + (0,))
    layer.putalpha(mask)
    return layer


def main(args):
    if len(args) < 2:
        sys.exit(__doc__)
    example_file = Path(args[0]).resolve()
    look = example_file.parent.name
    rest = [Path(a) for a in args[1:]]
    files = rest if all(p.suffix.lower() in (".jpg", ".jpeg", ".png") for p in rest) else our_pages_from_example_magazine(look, args[1])
    ours = joined(files)
    with Image.open(example_file) as raw:
        example = ImageOps.exif_transpose(raw).convert("RGB").resize(ours.size, Image.Resampling.LANCZOS)

    out = example_file.parent / "compare"
    out.mkdir(exist_ok=True)
    name = example_file.stem

    gap = 24
    side = Image.new("RGB", (ours.width * 2 + gap, ours.height), "white")
    side.paste(example, (0, 0))
    side.paste(ours, (ours.width + gap, 0))
    side.save(out / f"{name}_side.jpg", quality=88)

    Image.blend(example, ours, 0.5).save(out / f"{name}_overlay.jpg", quality=88)

    lines = Image.new("RGBA", ours.size, (255, 255, 255, 255))
    lines.alpha_composite(outline(example, EXAMPLE_OUTLINE))
    lines.alpha_composite(outline(ours, OUR_OUTLINE))
    lines.convert("RGB").save(out / f"{name}_outline.png")

    difference = ImageOps.grayscale(ImageChops.difference(example, ours))
    print(f"{name}: side by side, 50% overlay and outlines (red the example, blue ours) in {out}")
    print(f"  mean difference {sum(i * n for i, n in enumerate(difference.histogram())) / (ours.width * ours.height):.1f} of 255")


if __name__ == "__main__":
    main(sys.argv[1:])
