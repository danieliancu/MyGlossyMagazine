"""Finalises a draft of the layout lab into a layout of the library (docs/laborator-layout.md, "După salvare").

    python tools/finalize_draft.py <design> <draft> <layout name> "<title>" [--write] [--plain]

The draft's boxes are aligned as the lab aligns them, a box alone of its kind loses its number (standfirst_3 is
standfirst), every text's capacity is measured with the real fonts (the most characters that fit, as the renderer sets
them), and the layout is written to <design>/layouts/<layout name>.json. --plain also writes <layout name>_v.json: the same
page without its running text, for magazines with few words. Run inside the web container (the fonts and the library)."""
import json
import os
import re
import sys
from pathlib import Path

import django

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.conf import settings  # noqa: E402

from apps.lab import detect, drafting  # noqa: E402
from apps.layouts import registry  # noqa: E402
from apps.layouts.resolver import Setting, resolve  # noqa: E402
from apps.layouts.schema import Content, PhotoPlacement  # noqa: E402
from apps.magazines import looks  # noqa: E402
from apps.magazines.placeholder import BODY, HEADLINES, STANDFIRSTS, TIPS  # noqa: E402

RUNNING_TEXT = "\n".join(BODY * 4)
WORDS = " ".join(STANDFIRSTS * 8 + HEADLINES * 4 + TIPS * 4)


def plain_names(boxes):
    """A text alone of its kind loses its number: standfirst_3 is standfirst. The kinds that repeat keep theirs, from 2 on.
    A page's title is "headline" on every page, whatever the draft called it, so that its words follow it to another layout."""
    texts = [b for b in boxes if b["kind"] == "text" and not b["slot"].startswith(("caption_", "tip"))]
    kinds = {}
    for b in texts:
        kind = re.sub(r"_\d+$", "", b["slot"])
        kinds.setdefault("headline" if kind == "title" else kind, []).append(b)
    for kind, group in kinds.items():
        for n, b in enumerate(group):
            b["slot"] = kind if n == 0 else f"{kind}_{n + 1}"
            b["id"] = b["slot"]


def capacity(template, element, setting, full=None):
    """The most characters of sample words that fit in the place, cut at a word."""
    source = RUNNING_TEXT if element.style == "body" else WORDS
    if element.slot.startswith("tip_title"):
        source = "Good to know " + WORDS             # what the badge says, then as much more as it holds
    cuts = [m.start() for m in re.finditer(r" |\n", source)] + [len(source)]

    def fits(n):
        text = source[:cuts[n]].strip()
        # a badge's title and its words are drawn together, and measured so (tip with tip_title, tip_2 with tip_title_2)
        mark = re.search(r"(_\d+)?$", element.slot).group(0)
        beside = {f"tip_title{mark}": "Good to know", f"tip{mark}": (full or {}).get(f"tip{mark}", "Lorem ipsum dolor sit amet.")} \
            if element.slot.startswith("tip") else {}
        # every photograph in place, as a magazine has them: an empty place would leave the words room to grow into
        photos = {e.slot: PhotoPlacement(asset_id="x") for e in template.elements if e.type == "image"}
        drawn = resolve(Content(template_id=template.id, texts=beside | {element.slot: text}, photos=photos), setting, 10,
                        template=template)
        found = next((d for d in drawn.elements if d.type == "text" and d.slot == element.slot), None)
        return found is not None and not found.overflow

    low, high = 0, len(cuts) - 1
    while low < high:
        middle = (low + high + 1) // 2
        if fits(middle):
            low = middle
        else:
            high = middle - 1
    return len(source[:cuts[low]].strip())


def finalise(design, draft, name, title, write=False, plain=False):
    folder = registry.home(design)
    note = json.loads((folder / "drafts" / f"{draft}.lab.json").read_text("utf-8"))
    boxes = detect.align(note["boxes"], note["kind"], design)
    plain_names(boxes)
    spec = {"design": design, "kind": note["kind"], "name": name, "title": title, "look": note.get("collection", ""),
            "example": note.get("example", ""), "boxes": boxes}
    raw = drafting.template_from(spec)
    template = drafting.parsed(raw)
    look = registry.look_of(folder / "layouts" / "x.json")         # measured in the collection's own type (typography.json)
    setting = Setting(design, look=look, masthead=looks.masthead(look))
    measured = {e.slot: capacity(template, e, setting) for e in template.texts
                if not e.own_only and e.slot not in drafting.RUNNING and not e.slot.startswith("caption_")}
    # a badge's title is measured again beside its words at their longest: both are drawn in the one badge
    full = {slot: WORDS[:n].strip() for slot, n in measured.items() if re.fullmatch(r"tip(_\d+)?", slot)}
    for e in template.texts:
        if e.slot.startswith("tip_title") and e.slot in measured:
            measured[e.slot] = capacity(template, e, setting, full)
    for e in raw["elements"]:
        if e.get("slot") in measured:
            e["capacity"] = measured[e["slot"]]
        if e.get("slot") == "body":
            e["optional"] = False           # the story of the page: never left out
    drafting.parsed(raw)
    written = [(name, raw)]
    if plain:
        bare = json.loads(json.dumps(raw))
        bare["id"], bare["name"] = f"{raw['id']}_v", f"{title}, pictures"
        running = [e for e in bare["elements"] if e["type"] == "text" and re.sub(r"_\d+$", "", e["slot"]) == "body"]
        bare["elements"] = [e for e in bare["elements"] if e not in running]
        for e in running:               # no white hole where the running text was: the photographs beside it grow into it
            if not drafting.grow_into(bare["elements"], e["frame_mm"]):
                print(f"{name}_v: no photograph can grow into the room of {e['slot']}: arrange it in the lab")
        for e in bare["elements"]:
            e["overlaps"] = [i for i in e.get("overlaps", []) if any(o["id"] == i for o in bare["elements"])] or None
            if e["overlaps"] is None:
                e.pop("overlaps")
        drafting.parsed(bare)
        written.append((f"{name}_v", bare))
    for file, layout in written:
        print(file, {e["slot"]: e.get("capacity") for e in layout["elements"] if e["type"] == "text"})
        if write:
            (folder / "layouts" / f"{layout['id']}.json").write_text(json.dumps(layout, indent=2, ensure_ascii=False) + "\n", "utf-8")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    finalise(*args, write="--write" in sys.argv, plain="--plain" in sys.argv)
