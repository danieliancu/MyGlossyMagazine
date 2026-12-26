"""What the user decided, kept apart from pages, templates and analyses.

edits = {
  "texts":  [{"id", "design", "role", "slot", "value", "photo", "on_ours"?}],   # photo: the main picture of that page
  "photos": {asset id: {"caption", "crop": {"x", "y"}, "zoom", "turn", "mirror"}},    # belong to the photograph wherever it goes
  "pins":   [{"design", "role", "slot", "asset"}],                  # photographs placed by hand
  "barcode": False,                                                 # taken off the cover
  "colours": "accent",                                              # the cover's words: "" by themselves, "accent", "light", "dark"
  "captions": True,                                                 # what was written for a photograph also stands on the large ones
  "order":  {"design", "roles"},                                    # the spreads in the order the user gave them
}
Nothing is dropped when a template has no place for it, so it is back when the user returns to the earlier one.
"""
import uuid


def blank(edits):
    return edits | {"texts": list(edits.get("texts", [])), "photos": dict(edits.get("photos", {})), "pins": list(edits.get("pins", []))}


def set_text(edits, design, role, slot, value, photo=None, applied=None, on_ours=False):
    """on_ours: the owner changed words we wrote, which are theirs from now on and never again freely replaced."""
    edits, entry = blank(edits), {"id": applied or uuid.uuid4().hex, "design": design, "role": role, "slot": slot,
                                  "value": value, "photo": photo, **({"on_ours": True} if on_ours else {})}
    edits["texts"] = [e for e in edits["texts"] if e["id"] != applied
                      and (e["design"], e["role"], e["slot"]) != (design, role, slot)] + [entry]
    return edits, entry["id"]


def set_photo(edits, asset, **changes):
    """None removes a setting."""
    edits = blank(edits)
    row = dict(edits["photos"].get(asset, {})) | changes
    edits["photos"][asset] = {k: v for k, v in row.items() if v is not None}
    return edits


def pin(edits, design, role, slot, asset):
    edits = blank(edits)
    edits["pins"] = [p for p in edits["pins"] if p["asset"] != asset
                     and (p["design"], p["role"], p["slot"]) != (design, role, slot)] + [
        {"design": design, "role": role, "slot": slot, "asset": asset}]
    return edits


def texts_for(edits, design, pages):
    """`pages`: [(role, text slots, [asset ids])]. Returns {(role, slot): entry}.

    Texts written in this design stay in their place. Texts from the other design follow their photograph if it
    stands on a page with such a text, otherwise they go to the page with the same role.
    """
    found = {}
    entries = edits.get("texts", [])
    slots = {role: names for role, names, _ in pages}
    for e in entries:
        if e["design"] == design and e["slot"] in slots.get(e["role"], ()):
            found[e["role"], e["slot"]] = e
    for e in reversed(entries):                     # the latest words win
        if e["design"] == design:
            continue
        options = [role for role, names, assets in pages if e["slot"] in names and e["photo"] and e["photo"] in assets]
        options += [e["role"]] if e["slot"] in slots.get(e["role"], ()) else []
        place = next(((r, e["slot"]) for r in options if (r, e["slot"]) not in found), None)
        if place:
            found[place] = e
    return found


def pins_for(edits, design, slots):
    """`slots`: [(role, slot)] in running order. Returns {(role, slot): asset}. Covers pass between designs."""
    found = {}
    for p in sorted(edits.get("pins", []), key=lambda p: p["design"] != design):
        place = (p["role"], p["slot"])
        if p["design"] != design:
            place = next((s for s in slots if s[0] == p["role"]), None)
            if place in found:
                continue
        if place in slots:
            found[place] = p["asset"]
    return found
