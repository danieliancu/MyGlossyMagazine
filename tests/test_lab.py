"""The layout lab: staff only, on the admin's host; a layout opened and saved again is the same layout; the preview is drawn
by the renderer; a draft is in no magazine; the boxes proposed for an example are where its photographs are."""
import base64
import io
import json
import shutil

import pytest
from django.contrib.auth import get_user_model
from PIL import Image, ImageDraw, ImageFont

from apps.lab import detect, drafting
from apps.layouts import registry

ADMIN = {"HTTP_HOST": "admin.localhost"}


@pytest.fixture
def staff(client, db):
    user = get_user_model().objects.create_user("lab", "lab@example.com", "x-long-password", is_staff=True)
    client.force_login(user)
    return client


@pytest.fixture
def library(settings, tmp_path):
    """A copy of the designs, so that drafts and examples are written beside the test and nowhere else."""
    copy = tmp_path / "library"
    shutil.copytree(settings.TEMPLATE_LIBRARY, copy, ignore=shutil.ignore_patterns("examples", "drafts"))
    settings.TEMPLATE_LIBRARY = copy
    registry._cache.clear()
    drafting.EXAMPLES = tmp_path / "exemple"
    yield copy
    registry._cache.clear()
    drafting.EXAMPLES = settings.BASE_DIR / "docs" / "exemple"


def spec_of(template_id, name="lab_test"):
    raw = json.loads(drafting.layout_file(template_id).read_text("utf-8"))
    return raw, {"design": "editorial_classic", "kind": raw["kind"], "name": name, "look": "wedding", "boxes": drafting.boxes_from(raw)}


def test_only_staff_on_the_admins_host_open_the_lab(client, db):
    assert client.get("/lab/").status_code == 404                                  # the site itself has no lab
    assert client.get("/lab/", **ADMIN).status_code == 302                         # to the admin's sign-in
    user = get_user_model().objects.create_user("someone", "s@example.com", "x-long-password")
    client.force_login(user)
    assert client.get("/lab/", **ADMIN).status_code == 302
    assert client.post("/lab/save/", "{}", content_type="application/json", **ADMIN).status_code == 302


def test_the_lab_page_and_what_it_chooses_from(staff):
    assert "Laboratorul de layout" in staff.get("/lab/", **ADMIN).content.decode()
    data = staff.get("/lab/designs.json", **ADMIN).json()
    wedding = next(c for c in data["collections"] if c["slug"] == "wedding")
    assert wedding["design"] == "editorial_classic"
    design = data["designs"]["editorial_classic"]
    assert "feature_headline" in design["styles"] and "accent" in design["colours"]
    assert any("editorial_classic_wedding_passion" in p["layouts"] for p in design["positions"])


@pytest.mark.parametrize("template_id", sorted(registry.templates()))
def test_every_layout_opened_and_saved_again_is_the_same(template_id):
    raw, spec = spec_of(template_id)
    spec["design"] = next(d for d in registry.designs() if template_id.startswith(d + "_"))
    spec["name"] = template_id.removeprefix(spec["design"] + "_")
    built = drafting.template_from(spec)
    assert [e["id"] for e in built["elements"]] == [e["id"] for e in raw["elements"]]
    for old, new in zip(raw["elements"], built["elements"]):
        assert {k: v for k, v in new.items() if k != "overlaps"} == {k: v for k, v in old.items() if k != "overlaps"}, old["id"]
    drafting.parsed(built)


def test_photographs_near_an_edge_run_into_the_bleed_and_badges_are_round():
    spec = {"design": "editorial_classic", "kind": "spread", "name": "edges", "boxes": [
        {"id": "hero", "kind": "image", "slot": "hero", "x": 2, "y": 1.5, "w": 100, "h": 150},
        {"id": "badge", "kind": "tip", "x": 80, "y": 120, "w": 40, "h": 36}]}
    built = drafting.template_from(spec)
    hero, badge, title, tip = built["elements"]
    assert hero["frame_mm"] == {"x": 0, "y": 0, "w": 102, "h": 151.5} and hero["bleed_edges"] == ["left", "top"]
    assert badge["frame_mm"]["w"] == badge["frame_mm"]["h"] == 38
    assert (title["slot"], tip["slot"], tip["shown_with"]) == ("tip_title", "tip", "tip")
    assert badge["overlaps"] == ["hero"]                       # it stands above the photograph, as drawn


def test_the_preview_is_drawn_by_the_renderer_and_reports_what_does_not_fit():
    _, spec = spec_of("editorial_classic_wedding_passion")
    result = drafting.preview(spec, "wedding")
    page = Image.open(io.BytesIO(base64.b64decode(result["image"])))
    assert page.width > page.height * 1.3                       # a spread
    assert result["findings"] == []
    body = next(b for b in spec["boxes"] if b["id"] == "body")
    body["capacity"] = 9000                                     # more than the column holds: shown in red on that box
    findings = drafting.preview(spec, "wedding")["findings"]
    assert any(f["code"] == "overflow" and f["box"] == "body" for f in findings)



def test_the_lab_names_a_text_box_where_not_even_one_word_fits():
    """We write only where words fit: a box too small for one word would go to print empty, so the lab says so."""
    _, spec = spec_of("editorial_classic_wedding_passion")
    head = next(b for b in spec["boxes"] if b.get("slot") == "body")   # a title is measured by its words, and named when long
    head["w"], head["h"] = 4, 3
    head.pop("capacity", None)
    findings = drafting.preview(spec, "wedding")["findings"]
    assert any(f["code"] == "no_room" and f["box"] == head["id"] for f in findings)


def test_text_in_the_fold_is_refused_with_the_reason():
    spec = {"design": "editorial_classic", "kind": "spread", "name": "fold", "boxes": [
        {"id": "body", "kind": "text", "slot": "body", "style": "body", "x": 190, "y": 40, "w": 40, "h": 100}]}
    with pytest.raises(drafting.LabError, match="gutter"):
        drafting.preview(spec)


def test_a_draft_is_saved_beside_the_layouts_and_in_no_magazine(staff, library):
    _, spec = spec_of("editorial_classic_wedding_passion", "passion_again")
    spec["note"] = "the badge above the photographs"
    answer = staff.post("/lab/save/", json.dumps(spec), content_type="application/json", **ADMIN)
    assert answer.status_code == 200, answer.content
    folder = library / "looks" / "wedding" / "drafts"        # in the look's own folder: it touches no other look
    assert json.loads((folder / "passion_again.json").read_text("utf-8"))["id"] == "editorial_classic_passion_again"
    assert "editorial_classic_passion_again" not in registry.templates()
    again = staff.get("/lab/draft/editorial_classic/passion_again.json", **ADMIN).json()
    assert again["note"] == "the badge above the photographs" and len(again["boxes"]) == len(spec["boxes"])
    listed = next(d for d in drafting.drafts() if d["name"] == "passion_again")          # its example is ticked in the lab
    assert (listed["collection"], listed["made"], listed["design"]) == ("wedding", True, "editorial_classic")
    assert staff.post("/lab/save/", json.dumps(spec | {"name": "../evil"}), content_type="application/json", **ADMIN).status_code == 400


def page_with_photos(path):
    """A spread on paper with three photographs, a title and some lines of words."""
    image = Image.new("RGB", (1680, 1188), (250, 248, 244))
    d = ImageDraw.Draw(image)
    for x0, y0, x1, y1, colour in ((80, 320, 540, 1120, (90, 60, 40)), (560, 320, 780, 620, (30, 90, 140)),
                                   (900, 80, 1360, 420, (150, 40, 50))):
        d.rectangle([x0, y0, x1, y1], fill=colour)
        for i in range(x0, x1, 7):                            # some detail, as in a photograph
            d.line([i, y0, i + 30, y1], fill=tuple(min(255, c + 40) for c in colour))
    d.text((200, 90), "True passion", fill=(20, 20, 20), font=ImageFont.load_default(size=64))   # a title
    for row in range(12):                                                   # running text
        d.rectangle([1400, 500 + row * 14, 1600, 505 + row * 14], fill=(40, 40, 40))
    for row in range(3):                                                    # a caption right beneath it, and one in the fold
        d.rectangle([1400, 676 + row * 12, 1560, 680 + row * 12], fill=(90, 90, 90))
        d.rectangle([800, 900 + row * 12, 900, 904 + row * 12], fill=(40, 40, 40))
    d.rectangle([20, 1160, 140, 1168], fill=(40, 40, 40))                   # a folio nearer the edge than ours
    image.save(path)
    return path


def test_the_proposed_boxes_are_where_the_photographs_are(staff, library, tmp_path):
    folder = drafting.EXAMPLES / "wedding"
    folder.mkdir(parents=True)
    page_with_photos(folder / "1_test.png")
    boxes = detect.propose(folder / "1_test.png", "spread")
    photos = sorted((round(b["x"]), round(b["y"]), round(b["w"]), round(b["h"])) for b in boxes if b["kind"] == "image")
    assert len(photos) == 3
    # where they are in the example, give or take the working line or the gap an edge was moved to; an edge with only
    # paper before the margin stands on it (the first photograph's left, the third's top)
    for found, (x, y, w, h) in zip(photos, sorted([(12, 80, 123, 200), (140, 80, 55, 75), (225, 12, 115, 93)])):
        assert all(abs(a - b) <= 5 for a, b in zip(found, (x, y, w, h))), (found, (x, y, w, h))
    texts = [b for b in boxes if b["kind"] == "text"]
    assert any(b["style"] == "body" and abs(b["x"] - 350) <= 2 for b in texts)
    # what reaches the owner is clean already: no two texts on top of each other, none in the margins or the fold
    assert not [(a["id"], b["id"]) for i, a in enumerate(texts) for b in texts[i + 1:] if min(detect._overlap(a, b)) > 0.01]
    for b in texts:
        assert b["x"] >= 12 and b["y"] >= 12 and b["x"] + b["w"] <= 408 and b["y"] + b["h"] <= 285, b
        assert b["x"] + b["w"] <= 198 or b["x"] >= 222, b
    answer = staff.post("/lab/propose/wedding/1_test.png?kind=spread", **ADMIN)
    assert answer.status_code == 200 and len(answer.json()["boxes"]) == len(boxes)
    assert staff.get("/lab/example/wedding/1_test.png", **ADMIN).status_code == 200
    assert staff.get("/lab/example/wedding/..secret.png", **ADMIN).status_code == 404


def test_centred_words_stand_in_the_middle_of_their_page():
    """A centred title is centred on the working lines of its page (the safe margin, the room beside the fold), not on the box
    the example suggested; what stands beside it narrows its room."""
    boxes = [{"id": "t", "kind": "text", "style": "feature_headline", "align": "center", "x": 40, "y": 200, "w": 120, "h": 40},
             {"id": "s", "kind": "text", "style": "standfirst", "align": "center", "x": 260, "y": 30, "w": 60, "h": 20},
             {"id": "p", "kind": "image", "x": 340, "y": 20, "w": 80, "h": 60}]
    t, s, p = detect._centred(boxes, 420, "spread", 4)
    assert (t["x"], t["x"] + t["w"]) == (detect.SAFE, 210 - detect.GUTTER)
    assert (s["x"], s["x"] + s["w"]) == (210 + detect.GUTTER, 340 - 4)


def test_spaces_and_alignment_are_ours_not_the_examples():
    """A photograph reaching towards the fold stops at it, one near the trim runs to it, neighbours are the design's gap apart
    with their edges in line, an edge near a working line of the lab stands on it, and words beneath a photograph stand a
    fixed space from it."""
    gap = registry.designs()["editorial_classic"].grid.gap_mm
    boxes = [{"id": "hero", "kind": "image", "x": 15.5, "y": 30, "w": 186, "h": 150},          # 8.5 mm short of the fold
             {"id": "a", "kind": "image", "x": 226, "y": 31.5, "w": 84, "h": 60},       # 2 mm from a column
             {"id": "b", "kind": "image", "x": 312, "y": 30, "w": 106, "h": 60},             # 1.5 mm after a, 2 from the trim
             {"id": "body", "kind": "text", "style": "body", "x": 26, "y": 182, "w": 160, "h": 80}]
    lines, _ = detect._lines_of(420, 297, "spread", detect._gap("editorial_classic"))
    hero, a, b, body = detect._regular(boxes, 420, 297, "spread", detect._gap("editorial_classic"))
    assert hero["x"] + hero["w"] == 210 and b["x"] + b["w"] == 420
    assert round(b["x"] - (a["x"] + a["w"]), 2) == gap and a["y"] == b["y"] and a["y"] + a["h"] == b["y"] + b["h"]
    assert hero["x"] in lines and a["x"] in lines
    assert round(body["y"] - (hero["y"] + hero["h"]), 2) == detect.PHOTO_TEXT_MM


def test_a_contents_page_keeps_its_photographs_and_title_and_its_list_is_ours(library, tmp_path):
    """The chapters and their numbers come from the magazine: no boxes for them, and the list stands in the page's
    largest free room."""
    boxes = [{"id": "a", "kind": "image", "x": 0, "y": 0, "w": 80, "h": 90},
             {"id": "title", "kind": "text", "style": "chapter_title", "x": 90, "y": 15, "w": 100, "h": 14, "type_mm": 12},
             {"id": "title_2", "kind": "text", "style": "chapter_title", "x": 12, "y": 100, "w": 60, "h": 8, "type_mm": 4},
             {"id": "standfirst", "kind": "text", "style": "standfirst", "x": 12, "y": 110, "w": 60, "h": 20, "type_mm": 3}]
    kept = detect._contents_boxes(boxes)
    assert [b["id"] for b in kept] == ["a", "contents_title"]
    spec = {"design": "editorial_classic", "kind": "single_page", "name": "lab_test", "example": "6_contents.png", "boxes": kept}
    lists = [e for e in drafting.template_from(spec)["elements"] if e["type"] == "contents"]
    assert len(lists) == 1 and lists[0]["frame_mm"]["w"] >= drafting.CONTENTS_MIN_W and lists[0]["frame_mm"]["y"] >= 90
    assert not [e for e in drafting.template_from(spec | {"example": "1_aisle.png"})["elements"] if e["type"] == "contents"]


def test_a_badge_never_covers_words():
    tip = {"id": "badge", "kind": "tip", "x": 57.0, "y": 212.0, "w": 30.0, "h": 30.0}
    words = {"id": "body_3", "kind": "text", "style": "body", "x": 64.5, "y": 231.0, "w": 73.5, "h": 25.0}
    detect._regular([tip, words], 210, 297, "single_page", (4, 14, 12))
    assert min(detect._overlap(tip, words)) <= 0 and tip["seen_at"] == (212.0, 57.0)


def test_a_caption_beside_a_photograph_is_its_caption():
    """Read from the example, a small text by a photograph becomes that photograph's caption: the customer's words for
    it or ours, in the place the design gave it, and the photograph gets no caption of its own over it."""
    boxes = [{"id": "hero", "kind": "image", "slot": "hero", "x": 12, "y": 20, "w": 120, "h": 160},
             {"id": "a", "kind": "image", "slot": "a", "x": 230, "y": 20, "w": 150, "h": 100},
             {"id": "caption", "kind": "text", "slot": "caption", "style": "caption", "x": 12, "y": 184, "w": 80, "h": 8},
             {"id": "caption_2", "kind": "text", "slot": "caption_2", "style": "caption", "x": 240, "y": 250, "w": 60, "h": 8}]
    detect._captions(boxes, lambda slot: slot)
    assert [b["slot"] for b in boxes[2:]] == ["caption_hero", "caption_2"]       # the far one stays a text of its own
    built = drafting.parsed(drafting.template_from({"design": "editorial_classic", "kind": "spread", "name": "captions", "boxes": boxes}))
    own = {e.slot: e.own_only for e in built.texts if e.slot.startswith("caption_")}
    assert (own["caption_hero"], own["caption_a"]) == (False, False)     # hero has the designed one, a the library's: both show words
    assert not any(e.id == "shade_hero" for e in built.elements) and any(e.id == "shade_a" for e in built.elements)


def test_boxes_drawn_by_hand_are_aligned_as_a_proposal_is():
    """Two photographs nearly in line and a little too far apart, drawn by hand: in line, the design's gap apart, and
    aligned again they stay where they are."""
    boxes = [{"id": "hero", "kind": "image", "slot": "hero", "x": 230, "y": 30, "w": 80, "h": 100},
             {"id": "a", "kind": "image", "slot": "a", "x": 317, "y": 31.5, "w": 70, "h": 97.2}]
    gap = registry.designs()["editorial_classic"].grid.gap_mm
    done = detect.align(boxes, "spread", "editorial_classic")
    hero, a = done
    assert (hero["y"], hero["y"] + hero["h"]) == (a["y"], a["y"] + a["h"])
    assert round(a["x"] - (hero["x"] + hero["w"]), 2) == gap
    assert detect.align(done, "spread", "editorial_classic") == done and boxes[1]["x"] == 317      # the boxes sent stay as they were


def test_the_lab_aligns_what_it_is_sent(staff):
    spec = {"design": "editorial_classic", "kind": "spread", "look": "wedding", "boxes": [
        {"id": "hero", "kind": "image", "slot": "hero", "x": 230, "y": 30, "w": 80, "h": 100}]}
    answer = staff.post("/lab/align/", json.dumps(spec), content_type="application/json", **ADMIN)
    assert answer.status_code == 200 and len(answer.json()["boxes"]) == 1


def test_words_by_a_photograph_line_up_with_it_by_their_letters():
    """Words beneath a photograph get the space under it to the tops of their capitals; words beside it, their bottom nearly
    on its bottom, stand on it with their last line; chosen not to in the lab, they are left so."""
    boxes = [{"id": "hero", "kind": "image", "slot": "hero", "x": 230, "y": 30, "w": 100, "h": 120},
             {"id": "standfirst", "kind": "text", "slot": "standfirst", "style": "standfirst", "x": 230, "y": 157, "w": 100, "h": 20},
             {"id": "kicker", "kind": "text", "slot": "kicker", "style": "kicker", "x": 336, "y": 131, "w": 60, "h": 17.5},
             {"id": "body", "kind": "text", "slot": "body", "style": "body", "x": 230, "y": 200, "w": 100, "h": 60, "lines_up": "none"}]
    done = {b["id"]: b for b in detect.align(boxes, "spread", "editorial_classic")}
    assert done["standfirst"]["lines_up"] == "top" and done["standfirst"]["y"] == 30 + 120 + detect.PHOTO_TEXT_MM
    assert done["kicker"]["lines_up"] == "bottom" and done["kicker"]["y"] + done["kicker"]["h"] == 150
    assert done["body"]["lines_up"] == "none"
    built = drafting.parsed(drafting.template_from({"design": "editorial_classic", "kind": "spread", "name": "lined", "boxes": list(done.values())}))
    lined = {e.id: e.lines_up for e in built.texts}
    assert lined["standfirst"] == "top" and lined["kicker"] == "bottom" and lined["body"] is None


def test_the_capitals_of_a_lined_up_text_rise_to_its_edge():
    from apps.layouts.resolver import Setting, resolve
    from apps.layouts.schema import Content
    from apps.rendering.text import cap_height
    raw = {"schema_version": 1, "id": "editorial_classic_lined", "name": "Lined", "kind": "single_page", "elements": [
        {"id": "standfirst", "type": "text", "slot": "standfirst", "style": "standfirst", "frame_mm": {"x": 20, "y": 40, "w": 120, "h": 30}}]}
    plain = drafting.parsed(raw)
    lined = drafting.parsed(raw | {"elements": [raw["elements"][0] | {"lines_up": "top"}]})
    setting = Setting("editorial_classic")
    drawn = [next(d for d in resolve(Content(template_id=t.id, texts={"standfirst": "In line with the photograph"}), setting, 2,
                                     template=t).elements if d.type == "text" and d.slot == "standfirst") for t in (plain, lined)]
    font = drawn[1].font
    assert drawn[1].ascent == cap_height(font) < drawn[0].ascent


def test_a_page_without_words_leaves_no_white_hole_where_its_running_text_was():
    """A layout "_v" (a page without its running text, for magazines with few words) made by taking the text out fills its
    room: the photographs beside it grow into it. Never a white rectangle where words stood, with everything else where it
    was (a page arranged again on purpose, its air kept, moved its other boxes)."""
    from django.conf import settings
    holes = []
    for path in sorted(p for pattern in registry.LAYOUTS for p in settings.TEMPLATE_LIBRARY.glob(pattern) if p.name.endswith("_v.json")):
        base = path.with_name(path.name.removesuffix("_v.json") + ".json")
        if not base.exists():
            continue
        plain = json.loads(path.read_text("utf-8"))["elements"]
        ids = {e["id"] for e in plain}
        full = json.loads(base.read_text("utf-8"))["elements"]
        was = {e["id"]: e["frame_mm"] for e in full}
        if any(e["frame_mm"] != was[e["id"]] for e in plain if e["id"] in was and e["type"] == "text"):
            continue                    # arranged again: its words moved where the page wants them
        for e in full:
            if e["id"] in ids or e["type"] != "text":
                continue
            f, free, n = e["frame_mm"], 0, 20
            for i in range(n):
                for j in range(n):
                    x, y = f["x"] + f["w"] * (i + .5) / n, f["y"] + f["h"] * (j + .5) / n
                    free += not any(o["frame_mm"]["x"] <= x <= o["frame_mm"]["x"] + o["frame_mm"]["w"]
                                    and o["frame_mm"]["y"] <= y <= o["frame_mm"]["y"] + o["frame_mm"]["h"] for o in plain)
            if free / n / n > 0.25 and f["w"] * f["h"] > 1500:
                holes.append((path.stem, e["id"], round(100 * free / n / n)))
    assert not holes, holes


def test_the_photographs_beside_a_room_grow_into_it_never_over_another():
    """grow_into: those above take the room; with photographs on both sides each takes half, the gutter kept between them;
    a way that would cover another photograph is left for the next (here: the photograph beside it)."""
    def image(i, x, y, w, h):
        return {"id": i, "type": "image", "slot": i, "frame_mm": {"x": x, "y": y, "w": w, "h": h}}

    page = [image("a", 10, 10, 100, 50), image("b", 10, 140, 100, 50)]
    assert drafting.grow_into(page, {"x": 10, "y": 64, "w": 100, "h": 72})
    assert page[0]["frame_mm"]["y"] + page[0]["frame_mm"]["h"] == pytest.approx(98)
    assert page[1]["frame_mm"]["y"] == pytest.approx(102)

    page = [image("wide", 10, 10, 120, 50), image("small", 10, 64, 56, 30)]
    assert drafting.grow_into(page, {"x": 70, "y": 64, "w": 60, "h": 30})        # below "wide" sits "small": it grows sideways
    assert page[0]["frame_mm"]["h"] == 50 and page[1]["frame_mm"]["w"] == pytest.approx(120)
    assert page[1]["aspect_range"] == [2.2, 5]       # 4:1, never past 5

    assert not drafting.grow_into([image("far", 10, 10, 50, 50)], {"x": 100, "y": 100, "w": 50, "h": 50})


def test_a_collection_is_previewed_with_the_lab_s_own_photographs_first(settings, tmp_path, monkeypatch):
    """docs/exemple/<look>/photos (out of the repository) comes before the example magazine's photographs, then Wedding's."""
    from apps.lab import drafting
    examples, samples = tmp_path / "exemple", tmp_path / "examples"
    for folder in (examples / "birthday" / "photos", samples / "birthday", samples / "wedding", samples / "travel"):
        folder.mkdir(parents=True)
        (folder / "x.jpg").write_bytes(b"")
    monkeypatch.setattr(drafting, "EXAMPLES", examples)
    monkeypatch.setattr(drafting, "SAMPLE_PHOTOS", samples)
    assert drafting.sample_folder("birthday") == examples / "birthday" / "photos"
    assert drafting.sample_folder("travel") == samples / "travel"
    assert drafting.sample_folder("pets") == samples / "wedding"
