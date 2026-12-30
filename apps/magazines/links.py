"""Whether everything a collection names is there. The newsroom reads the collection's files directly (the Photo Editor its
themes, the Layout Designer its running order and its pages), and a name that leads nowhere stops nothing: the page is only
never chosen again. So each is followed here, at start (checks.py) and in the tests."""
import json

from django.conf import settings

from apps.layouts import registry

from . import looks


def _files(folder, pattern):
    return {p.name for p in folder.glob(pattern)}


def broken(look):
    """[what is wrong] in one collection, in words; [] when every link holds, or while it has no pages of its own."""
    page, folder = looks.looks()[look], settings.TEMPLATE_LIBRARY / "looks" / look
    said = []
    if page.get("design") not in registry.designs():
        return [f"{look}: its design {page.get('design')} does not exist"]
    layouts = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((folder / "layouts").glob("*.json"))}
    if not layouts:
        return [f"{look}: {key} without pages of its own" for key in ("layouts", "themes", "cover", "only_with_subject") if page.get(key)]
    design = registry.get_design(page["design"])
    if registry.home(design.id) != folder:
        said.append(f"its design {design.id} is not its own")

    def follow(where, names):
        said.extend(f"{where} names {i}, which is not one of its pages" for i in names if i not in layouts)

    own, resting = page.get("layouts", []), page.get("resting", [])
    covers = looks.own_covers(look)
    follow("layouts", own)
    follow("resting", resting)
    follow("cover", covers)
    follow("themes", page.get("themes", {}))
    follow("only_with_subject", page.get("only_with_subject", []))
    placed = {i for p in [*design.front, *sum(design.modules, []), *design.back] for i in p.layouts}
    follow("design.json", placed)
    for name in [*page.get("themes", {}), *page.get("only_with_subject", [])]:
        if name in layouts and name not in own:
            said.append(f"themes: {name} is not in its list of pages, so it is never dealt")
    for name, raw in layouts.items():
        if raw["id"] != name:
            said.append(f"{name}.json holds the page {raw['id']}")
        elif name not in placed and name not in resting:
            said.append(f"{name} has no place in the running order (design.json), so it is never chosen")
        elif name in placed and name in resting:
            said.append(f"{name} is resting, and has a place in the running order")

    styles, used = registry.custom_styles(look), {e["custom"] for raw in layouts.values() for e in raw["elements"] if e.get("custom")}
    said += [f"custom style {s} is not in its custom_styles.json" for s in sorted(used - set(styles))]
    said += [f"custom style {s} is used by no page" for s in sorted(set(styles) - used)]

    art = _files(folder / "art", "*.png")
    wanted = {e["src"] for raw in layouts.values() for e in raw["elements"] if e["type"] == "art"} | set(page.get("accessories", []))
    said += [f"{a} is not in its art folder" for a in sorted(wanted - art)]
    return [f"{look}: {s}" for s in said]
