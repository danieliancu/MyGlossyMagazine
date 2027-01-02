"""The magazine's typographic rules (editorial_templates/rules.json) and a collection's own type (looks/<look>/typography.json):
the type area and its three columns, layouts on those columns, the baseline grid of the running text, fitting a point
smaller with the leading kept, the running head with the name on the cover in the face of its logo, and the lab on the rules."""
import json
import math
import shutil

import pytest

from apps.lab import drafting, ruled
from apps.layouts import registry, rules
from apps.layouts.constraints import check
from apps.layouts.resolver import Setting, resolve
from apps.layouts.schema import Content, PhotoPlacement, Template
from apps.magazines import looks
from apps.rendering.images import Asset
from apps.rendering.text import fit
from apps.rendering.units import mm

PROSE = ("The morning light comes slowly over the roofs and settles on the water, where every small wave takes a little of "
         "its colour. Nothing hurries here. The path follows the edge of the field and then turns towards the hills. ") * 60
WEDDING = sorted(i for i in looks.own_layouts("wedding"))
ASSET = {"a": Asset("a", 8400, 5940, "a.jpg")}
ADMIN = {"HTTP_HOST": "admin.localhost"}


def test_the_type_area_has_three_columns_a_page_five_millimetres_apart():
    r = rules.rules()
    assert (r.area_width, r.columns.count, r.columns.gutter_mm) == (186, 3, 5)
    assert r.column_width == pytest.approx(58.667, abs=0.001)
    spread = r.column_edges(2)
    assert len(spread) == 6 and spread[0][0] == 12 and spread[2][1] == pytest.approx(198) and spread[3][0] == 222
    assert rules.grid_x(r, 2, (1, 3), ("left", "right")) == (0, 210)         # out to the trim and to the fold
    assert rules.grid_x(r, 2, (3, 4)) == pytest.approx((139.333, 280.667 - 139.333), abs=0.001)
    with pytest.raises(ValueError):
        rules.grid_x(r, 1, (2, 4))


def test_a_collections_type_sets_the_running_text_a_point_smaller_at_most_and_the_drop_cap_on_three_lines():
    t = rules.typography("wedding")
    assert t.step_pt == pytest.approx(12, abs=0.01) and t.body_pt == 9
    pack = rules.styled(registry.get_style("wedding"), "wedding")
    assert pack.text_styles["body"].size_pt == (8, 9) and pack.drop_cap.lines == 3
    assert rules.styled(registry.get_style("wedding"), "travel") == registry.get_style("wedding")
    with pytest.raises(ValueError):
        rules.Typography.model_validate(t.model_dump() | {"text_serif": t.text_serif.model_dump() | {"size_pt": (8, 9)}})


def test_with_a_fixed_leading_every_size_keeps_it():
    small = fit(PROSE[:2000], "IBMPlexSerif-Regular", (8, 9), 1.5, 0, 58, 60, max_lines=200, leading_pt=12)[1]
    lines = sorted({round(line.baseline_mm, 3) for line in small.lines})
    assert all(b - a == pytest.approx(mm(12), abs=0.01) for a, b in zip(lines, lines[1:]))


@pytest.mark.parametrize("template_id", WEDDING)
def test_wedding_layouts_follow_the_rules(template_id):
    """Every photograph, title, standfirst and running text of Wedding stands on the columns (a badge and its words stay
    free); nothing of the audit is left."""
    t = registry.get_template(template_id)
    assert rules.audit(t, "wedding") == []
    if t.kind == "cover" or any(e.type == "contents" for e in t.elements):
        return
    for e in t.elements:
        if e.type == "image" or e.type == "text" and rules.role_of(e) in ("text_serif", "title_serif", "subtitle"):
            assert e.grid, e.id
            x, w = rules.grid_x(rules.rules(), t.span, e.grid.cols, e.grid.edges)
            assert (e.frame_mm.x, e.frame_mm.w) == pytest.approx((x, w), abs=0.002)


def _filled(template_id, page, look="wedding"):
    t = registry.get_template(template_id)
    texts = {e.slot: PROSE[:e.capacity].strip() for e in t.texts if e.capacity}
    content = Content(template_id=t.id, photos={e.slot: PhotoPlacement(asset_id="a") for e in t.images}, texts=texts)
    setting = Setting("wedding", title="Țărm", contents=[("First", 4, ""), ("Second", 8, "")], look=look,
                      masthead=looks.masthead(look))
    return t, resolve(content, setting, page)


@pytest.mark.parametrize("template_id", [i for i in WEDDING if registry.get_template(i).kind != "cover"])
def test_wedding_running_text_stands_on_the_baseline_grid(template_id):
    step, top = mm(rules.typography("wedding").step_pt), rules.rules().type_area.top_mm
    for page in (4, 5):
        t, instance = _filled(template_id, page)
        assert [f.message for f in check(instance, ASSET, page)] == []
        for e in instance.elements:
            if e.type == "text" and e.leading_pt == pytest.approx(rules.typography("wedding").step_pt):
                k = (e.frame_mm.y + mm(e.ascent * e.size_pt) - top) / step
                assert abs(k - round(k)) < 0.01, (e.id, k)


def test_the_running_head_is_the_logo():
    """The name on the cover, in the face of its logo, on every page: never the title of a chapter."""
    _, instance = _filled("wedding_aisle", 9)
    head = next(e for e in instance.elements if e.type == "text" and e.slot == "running_head")
    folio = next(e for e in instance.elements if e.type == "text" and e.slot == "folio_left")
    assert head.text == "Țărm" and head.font == looks.masthead("wedding")["font"] and head.size_pt == folio.size_pt == 8
    _, second = _filled("birthday_garden", 9, look="birthday")          # and all but the face the same in every collection
    one, two = ({e.slot: e for e in page.elements if e.type == "text"} for page in (instance, second))
    for slot in set(one) & set(two) & {"running_head", "running_head_right", "folio_left", "folio_right"}:
        assert two[slot].font == looks.masthead("birthday")["font"] and two[slot].text == one[slot].text
        assert [getattr(two[slot], k) for k in ("size_pt", "leading_pt", "tracking")] == [getattr(one[slot], k) for k in ("size_pt", "leading_pt", "tracking")]
    assert set(one) & set(two) >= {"running_head", "folio_left"}
    _, other = _filled("wedding_aisle", 9, look="")
    assert next(e for e in other.elements if e.type == "text" and e.slot == "running_head").text == "Țărm"       # a collection not on the rules


def test_a_layout_on_the_columns_follows_the_rules_when_they_change(settings, tmp_path):
    library = tmp_path / "library"
    shutil.copytree(settings.TEMPLATE_LIBRARY, library, ignore=shutil.ignore_patterns("examples", "drafts", "art"))
    settings.TEMPLATE_LIBRARY = library
    registry._cache.clear()
    try:
        raw = json.loads((library / "rules.json").read_text("utf-8"))
        raw["columns"]["gutter_mm"] = 4
        (library / "rules.json").write_text(json.dumps(raw), "utf-8")
        hero = registry.get_template("wedding_music").element("hero")
        assert hero.frame_mm.w == pytest.approx((186 - 8) / 3, abs=0.002)
    finally:
        registry._cache.clear()
        rules._cache.clear()


def test_the_lab_puts_boxes_on_the_columns_and_keeps_them_there_until_moved_by_hand():
    boxes = [{"id": "hero", "kind": "image", "slot": "hero", "x": 15, "y": 16, "w": 100, "h": 120},
             {"id": "body", "kind": "text", "slot": "body", "style": "body", "x": 224, "y": 150, "w": 110, "h": 80},
             {"id": "badge", "kind": "tip", "x": 100, "y": 100, "w": 40, "h": 40},
             {"id": "caption_hero", "kind": "text", "slot": "caption_hero", "style": "caption", "x": 20, "y": 120, "w": 50, "h": 10}]
    done = ruled.snap(boxes, "spread", "wedding")
    hero, body = done[0], done[1]
    assert hero["grid"] == {"cols": [1, 2]} and (hero["x"], hero["y"]) == (12, 12) and hero["h"] == 124     # its top on the type area's
    assert body["grid"] == {"cols": [4, 5]} and body["x"] == 222
    assert done[2] == boxes[2] and done[3] == boxes[3]                    # a badge and a caption stay free
    assert ruled.snap(boxes, "spread", "travel") == boxes             # a collection not on the rules
    assert ruled.grid_of(body, "spread") == {"cols": [4, 5]}
    assert ruled.grid_of(body | {"x": 230}, "spread") is None
    spec = {"design": "wedding", "kind": "spread", "name": "ruled", "look": "wedding", "boxes": done}
    raw = drafting.template_from(spec)
    assert next(e for e in raw["elements"] if e["id"] == "body")["grid"] == {"cols": [4, 5]}
    assert "grid" not in next(e for e in raw["elements"] if e["id"] == "badge")


def test_rules_that_would_put_words_in_the_margin_are_not_saved(settings, tmp_path):
    library = tmp_path / "library"
    shutil.copytree(settings.TEMPLATE_LIBRARY, library, ignore=shutil.ignore_patterns("examples", "drafts", "art"))
    settings.TEMPLATE_LIBRARY = library
    registry._cache.clear()
    try:
        before = (library / "rules.json").read_text("utf-8")
        wider = rules.rules().model_dump()
        wider["type_area"]["outer_mm"] = 6
        with pytest.raises(drafting.LabError):
            ruled.save_rules(wider)
        assert (library / "rules.json").read_text("utf-8") == before
        narrower = rules.rules().model_dump()
        narrower["columns"]["gutter_mm"] = 6
        assert "wedding" in ruled.save_rules(narrower)
        assert rules.rules().columns.gutter_mm == 6
    finally:
        registry._cache.clear()
        rules._cache.clear()


def test_a_new_collection_starts_from_its_own_type_and_wedding_shows_a_specimen():
    start = ruled.typography_now("travel")
    pack = registry.get_style("wedding")
    assert not start["own"] and start["typography"]["text_serif"]["font"] is None         # the face every collection reads in
    assert start["typography"]["title_serif"]["font"] == pack.text_styles["feature_headline"].font
    assert start["typography"]["text_serif"]["size_pt"][0] == start["typography"]["text_serif"]["size_pt"][1]
    shown = ruled.specimen("wedding")
    assert shown["image"] and shown["overflow"] == []


def test_the_lab_reads_and_saves_the_rules(client, db, settings, tmp_path):
    from django.contrib.auth import get_user_model
    library = tmp_path / "library"
    shutil.copytree(settings.TEMPLATE_LIBRARY, library, ignore=shutil.ignore_patterns("examples", "drafts", "art"))
    settings.TEMPLATE_LIBRARY = library
    registry._cache.clear()
    try:
        client.force_login(get_user_model().objects.create_user("lab", "lab@example.com", "x-long-password", is_staff=True))
        data = client.get("/lab/designs.json", **ADMIN).json()
        assert data["rules"]["rules"]["columns"]["count"] == 3 and next(c for c in data["collections"] if c["slug"] == "wedding")["rules"]
        assert client.get("/lab/audit/wedding/", **ADMIN).json()["audit"]["wedding_music"] == []
        typography = client.get("/lab/collection/travel/", **ADMIN).json()
        assert typography["own"] is False
        # the Preview: a specimen of settings not saved, nothing written, the saved ones untouched
        tried = client.post("/lab/specimen/travel/", json.dumps(typography["typography"]), content_type="application/json", **ADMIN)
        assert tried.status_code == 200 and tried.json()["image"]
        assert not (library / "looks/travel/typography.json").exists() and rules.typography("travel") is None
        assert client.post("/lab/specimen/travel/", **ADMIN).status_code == 400
        saved = client.post("/lab/collection/travel/", json.dumps(typography["typography"]), content_type="application/json", **ADMIN)
        assert saved.status_code == 200 and (library / "looks/travel/typography.json").exists()
        refused = client.post("/lab/collection/travel/", json.dumps(typography["typography"] | {"accent": "pink"}),
                              content_type="application/json", **ADMIN)
        assert refused.status_code == 400
    finally:
        registry._cache.clear()
        rules._cache.clear()


def test_every_layout_of_the_library_still_validates():
    for template_id in registry.templates():
        Template.model_validate(registry.get_template(template_id).model_dump())
    assert math.isclose(rules.rules().column_width * 3 + 10, 186)

# --- what a collection's magazine can be made of (apps/magazines/audit.py) ----------------------------------------------

ON_RULES = sorted(slug for slug in looks.looks() if rules.typography(slug))


@pytest.mark.parametrize("look", ON_RULES)
def test_a_collection_on_the_rules_takes_only_its_own_pages_and_all_of_them_follow_the_rules(look):
    from apps.magazines.audit import audit, reachable
    own = {*looks.own_layouts(look), *looks.own_covers(look), f"{look}_plate"}
    assert {i for i in reachable(look) if i not in own} == set()
    assert {name: found for name, found in audit(look).items() if found} == {}


def test_the_audit_sees_an_older_page_a_collection_would_borrow(monkeypatch):
    """Birthday, 30 December: 41 older pages off the columns stood in its magazines and nothing said so."""
    from apps.magazines import audit, checks
    page = looks.looks()["birthday"]
    monkeypatch.setitem(page, "design", "starter_modern")
    assert any(rule == "borrowed" for rows in audit.audit("birthday").values() for _, rule, _ in rows)
    assert any(w.id == "layouts.borrowed" for w in checks.layouts_follow_the_rules(None))


@pytest.mark.parametrize("count", [8, 15, 20, 30, 49])
def test_a_birthday_is_made_of_its_own_pages_with_its_own_contents_and_leaves_few_photographs_out(count):
    from types import SimpleNamespace

    from apps.magazines import composer
    pics = [composer.Pic(f"p{i}", 4000 if i % 3 else 3000, 3000 if i % 3 else 4000, f"p{i}.jpg") for i in range(count)]
    order = SimpleNamespace(look="birthday", title="Emma", captions={}, edits={}, pages=[12, 16, 20, 24, 28, 32, 36])
    design, pages = composer.look_design(registry.get_design("birthday"), order, pics)
    rows, shares = composer.plan_size(design, count, pages)
    own = {*looks.own_layouts("birthday"), "birthday_plate"}
    assert all(set(p.layouts) <= own for role, p in rows if role != "cover")
    assert [p.layouts for role, p in rows if role == "letter"] == [["birthday_contents"]]
    assert count - sum(shares) <= 1       # one photograph, four or eleven a spread


@pytest.mark.parametrize("tone, white", [((20, 30, 20), True), ((240, 238, 230), False)])
def test_a_title_over_a_photograph_follows_it(tone, white):
    """Birthday's Toast: the title and its standfirst are white on a dark photograph and stay dark on a light one, both alike."""
    from apps.layouts.resolver import Facts, Setting, resolve
    from apps.layouts.schema import Content, PhotoPlacement
    setting = Setting("birthday", look="birthday", facts={i: Facts(3000, 4000) for i in "habc"}, tone=lambda asset, box: [tone] * 48)
    content = Content(template_id="birthday_toast", role="story", texts={"headline": "Nobody told her a thing", "standfirst": "A car full of balloons."},
                      photos={slot: PhotoPlacement(asset_id=i) for slot, i in zip(("hero", "a", "b", "c"), "habc")})
    colours = {e.color for e in resolve(content, setting, 4).elements if e.type == "text" and e.slot in ("headline", "standfirst")}
    assert len(colours) == 1 and (colours == {"#FFFFFF"}) == white


def test_a_polaroid_leans_with_its_words_and_takes_the_room_of_its_card():
    from apps.layouts.constraints import check
    from apps.layouts.resolver import Facts, Setting, resolve
    from apps.layouts.schema import Content, PhotoPlacement
    slots = ("hero", "a", "b", "c", "d", "e")
    setting = Setting("birthday", look="birthday", facts={i: Facts(3000, 4000) for i in slots})
    content = Content(template_id="birthday_polaroids", role="story", texts={"headline": "What we keep", "caption_e": "Flowers"},
                      photos={slot: PhotoPlacement(asset_id=slot) for slot in slots})
    page = resolve(content, setting, 10)
    drawn = {e.id: e for e in page.elements}
    card, words = drawn["e"], drawn["caption_e"]
    assert card.polaroid and words.lean.degrees == card.tilt != 0
    assert card.reach_mm.x < card.card_mm.x < card.frame_mm.x and card.reach_mm.bottom > card.card_mm.bottom > words.frame_mm.bottom
    assert drawn["a"].reach_mm == drawn["a"].frame_mm and "caption_hero" not in drawn
    assert not [f for f in check(page, {}, 10) if f.code in ("overlap", "out_of_bounds", "safe_margin")]


def test_a_photograph_whose_face_would_be_under_a_card_costs_more():
    from apps.magazines import composer
    garden = registry.get_template("birthday_garden")
    hero = garden.images[0]
    clear = composer.Pic("a" * 32, 6000, 4000, "a.jpg", keep=(("face", 0.6, 0.3, 0.7, 0.45),))
    hidden = composer.Pic("b" * 32, 6000, 4000, "b.jpg", keep=(("face", 0.15, 0.7, 0.25, 0.85),))
    cost = lambda pic: composer.Places(3).look(pic, [garden], hero)[0]
    assert cost(hidden) >= cost(clear) + composer.HIDDEN - 0.1


BIRTHDAY = sorted(looks.own_layouts("birthday"))


@pytest.mark.parametrize("look,template_id", [("birthday", i) for i in BIRTHDAY] + [("wedding", i) for i in WEDDING])
def test_a_page_says_nothing_of_its_type_the_collection_says_it_once(look, template_id):
    t = registry.get_template(template_id)
    assert not [f for f in rules.audit(t, look) if f[1] == "exception"]
    if t.kind == "cover":
        return
    drawn = _filled(template_id, 4, look=look)[1]
    said = rules.typography(look)
    for d in drawn.elements:
        if d.type == "text" and d.slot in ("headline", "standfirst"):
            role = said.title_serif if d.slot == "headline" else said.subtitle
            assert d.font == (role.font or registry.get_style(look).text_styles["standfirst"].font) and d.text.isupper() == bool(role.uppercase)
            asked = rules.named_size(t.element(d.id), look) or role.size_pt
            assert asked[0] <= d.size_pt <= asked[1]


def test_a_type_of_its_own_in_a_strict_collection_is_told():
    t = registry.get_template("birthday_garden")
    title = next(e for e in t.elements if e.id == "headline")
    changed = lambda **new: t.model_copy(update={"elements": [title.model_copy(update=new)]})
    told = lambda template, look="birthday": [f[1] for f in rules.audit(template, look) if f[1] == "exception"]
    assert told(changed()) == []
    assert told(changed(font="FiraSans-Light", uppercase=True)) == ["exception"]
    assert told(changed(size="enormous")) == ["exception"]
    with rules.trying("birthday", rules.typography("birthday").model_copy(update={"strict": False})):
        assert told(changed(size_pt=(20, 30))) == []                # only where the collection asked for it
    with pytest.raises(ValueError):
        rules.RoleStyle.model_validate({"sizes": {"large": "big"}})


def test_every_collection_reads_in_the_same_faces_until_its_typography_names_another(monkeypatch):
    faces = rules.rules().faces
    assert (faces.text_serif, faces.text_light) == ("SourceSerif4-Regular", "SourceSans3-Regular")
    for slug in looks.looks():
        style = registry.get_style(looks.looks()[slug]["design"])
        for read in (style, rules.styled(style, slug)):
            assert (read.text_styles["body"].font, read.text_styles["caption"].font) == (faces.text_serif, faces.text_light), slug
    own = rules.typography("birthday")
    own = own.model_copy(update={"text_serif": own.text_serif.model_copy(update={"font": "IBMPlexSerif-Regular"})})
    with rules.trying("birthday", own):
        assert rules.styled(registry.get_style("birthday"), "birthday").text_styles["body"].font == "IBMPlexSerif-Regular"
