import copy
import re
import io
import json
import shutil
import unicodedata

import numpy as np
import pytest
from django.conf import settings
from PIL import Image
from pypdf import PdfReader

from apps.layouts import registry
from apps.layouts.constraints import check, check_sequence
from apps.layouts.resolver import Facts, Setting, resolve
from apps.rendering.text import fit
from apps.layouts.schema import RUNNING, Content, Frame, PhotoPlacement
from apps.rendering import text as type_
from apps.rendering.images import Asset, best_anchor, crop_box, cut_away, effective_ppi
from apps.rendering.pdf import rasterise, render_bytes
from apps.rendering.units import PageSpace, pt


class Source:
    """One picture with a smooth horizontal and vertical ramp, so position can be read from colour."""

    def open(self, asset):
        x = np.linspace(0, 255, 840)[None, :] * np.ones((594, 1))
        y = np.linspace(0, 255, 594)[:, None] * np.ones((1, 840))
        return Image.fromarray(np.dstack([x, y, np.full_like(x, 90)]).astype(np.uint8))


ASSET = {"a": Asset("a", 8400, 5940, "a.jpg")}
TEMPLATES = sorted(registry.templates())


def test_design_is_complete():
    for design in registry.designs().values():
        used = {i for p in design.front + sum(design.modules, []) + design.back for i in p.layouts}
        assert used == {t for t in TEMPLATES if t.startswith(design.id + "_")}


PROSE = ("The morning light comes slowly over the roofs and settles on the water, where every small wave takes a little of "
         "its colour. Nothing hurries here. The path follows the edge of the field and then turns towards the hills. ") * 60


def filled(template, page=4):
    """The layout with a photograph in every place and every text as long as its declared capacity."""
    t = registry.get_template(template)
    design = next(d for d in registry.designs() if template.startswith(d + "_"))
    texts = {e.slot: PROSE[:e.capacity].strip() for e in t.texts if e.capacity}
    content = Content(template_id=t.id, photos={e.slot: PhotoPlacement(asset_id="a") for e in t.images}, texts=texts)
    return t, resolve(content, Setting(design, title="Țărm", contents=[("First", 4), ("Second", 8)]), page)


@pytest.mark.parametrize("template", TEMPLATES)
def test_every_layout_is_clean_when_filled_to_capacity(template):
    """No overlaps, nothing in the trim or the fold, and the declared capacity is real for the actual font."""
    for page in (4, 5):
        t, instance = filled(template, page)
        assert [f.message for f in check(instance, ASSET, page)] == []
    assert all(e.capacity for e in t.texts if e.slot not in (*RUNNING, "running_title"))


@pytest.mark.parametrize("template", TEMPLATES)
def test_photographs_on_the_edge_run_into_the_bleed(template):
    t, instance = filled(template, 5)
    assert instance.bleed_mm == 3 and (t.trim_mm.width, t.trim_mm.height) == (210, 297)
    width = t.canvas_width
    for e in instance.elements:
        if e.type == "image":
            f = e.frame_mm
            assert f.x >= 3 or f.x == -3
            assert f.y >= 3 or f.y == -3
            assert f.right <= width - 3 or f.right == pytest.approx(width + 3)
            assert f.bottom <= 294 or f.bottom == pytest.approx(300)


@pytest.mark.parametrize("design", sorted(registry.designs()))
def test_words_stand_on_the_grid_margins(design):
    d = registry.get_design(design)
    for t in (t for i, t in registry.templates().items() if i.startswith(design + "_")):
        for e in t.texts:
            assert e.frame_mm.x >= min(d.grid.margin_mm, 12) and e.frame_mm.right <= t.canvas_width - 12


def test_a_new_template_needs_only_a_folder(settings, tmp_path):
    """Copy a design under another name: it is loaded, validated and can compose, without any change in the code."""
    library = tmp_path / "library"
    shutil.copytree(settings.TEMPLATE_LIBRARY, library)
    shutil.copytree(library / "modern_visual", library / "third")
    # the pages a look keeps for itself (Birthday's) stay with that look: the copy is the design alone
    own = {i for look in (library / "looks").glob("*/look.json") for page in [json.loads(look.read_text("utf-8"))]
           for i in [*page.get("layouts", []), *page.get("cover", "").split()]}
    design = json.loads((library / "third" / "design.json").read_text("utf-8"))
    for position in design["front"] + design["back"] + sum(design["modules"], []):
        position["layouts"] = [i for i in position["layouts"] if i not in own]
    (library / "third" / "design.json").write_text(json.dumps(design), "utf-8")
    for path in (library / "third").rglob("*.json"):
        path.write_text(path.read_text("utf-8").replace("modern_visual", "third"), "utf-8")
    settings.TEMPLATE_LIBRARY = library
    registry._cache.clear()
    try:
        assert set(registry.designs()) == {"editorial_classic", "modern_visual", "third"}
    finally:
        registry._cache.clear()


def test_crops_keep_faces_inside():
    face = ("face", 0.8, 0.1, 0.95, 0.3)
    anchor = best_anchor(3000, 2000, 0.7, (0.3, 0.5), (face,))
    assert cut_away(3000, 2000, 0.7, anchor, (face,)) == pytest.approx(0)
    assert cut_away(3000, 2000, 0.7, (0.3, 0.5), (face,)) == pytest.approx(1)
    both = (face, ("object", 0.0, 0.4, 0.1, 0.6))                    # impossible together: the face wins
    assert cut_away(3000, 2000, 0.7, best_anchor(3000, 2000, 0.7, (0.5, 0.5), both), (face,)) == pytest.approx(0)


def test_units_and_flipped_axis():
    assert pt(25.4) == pytest.approx(72)
    left, right = PageSpace(210, 297, 3), PageSpace(210, 297, 3, 1)
    assert left.y(-3) == pytest.approx(left.height) and left.y(300) == pytest.approx(0)
    assert left.x(0) == pytest.approx(pt(3)) and right.x(210) == pytest.approx(pt(3))
    assert left.rect(Frame(x=0, y=0, w=10, h=20)) == pytest.approx((pt(3), left.height - pt(23), pt(10), pt(20)))


BASE = json.loads((settings.TEMPLATE_LIBRARY / "editorial_classic/layouts/quote.json").read_text("utf-8"))


@pytest.mark.parametrize("change", [
    lambda t: t["elements"][0].update(type="script"),
    lambda t: t["elements"][0].update(onclick="alert(1)"),
    lambda t: t["elements"][0]["frame_mm"].update(w=-5),
    lambda t: t["elements"][0]["frame_mm"].update(x=190),
    lambda t: t["elements"][1]["frame_mm"].update(x=4),
    lambda t: t["elements"][1].update(style="nope"),
    lambda t: t["elements"][0].update(overlaps=["ghost"]),
    lambda t: t.update(background="url(file:///c:/x)"),
    lambda t: t.update(id="../evil"),
    lambda t: t.update(schema_version=2),
    lambda t: t["elements"][0]["frame_mm"].update(h=float("nan")),
])
def test_unsafe_templates_are_rejected(change):
    data = copy.deepcopy(BASE)
    change(data)
    with pytest.raises(registry.TemplateError):
        registry.parse_template(json.dumps(data))


def test_crop_arithmetic():
    assert crop_box(3000, 2000, 1.0) == (500, 0, 2500, 2000)
    assert crop_box(3000, 2000, 1.0, anchor_x=0) == (0, 0, 2000, 2000)       # clamped at the edge
    assert crop_box(3000, 2000, 1.0, 1, 1, zoom=2) == (2000, 1000, 3000, 2000)
    left, top, right, bottom = crop_box(1234, 987, 0.71, 0.2, 0.9, 1.7)
    assert (right - left) / (bottom - top) == pytest.approx(0.71)


def test_effective_ppi_after_crop():
    frame = Frame(x=0, y=0, w=254, h=254)
    assert effective_ppi(3000, 3000, frame) == pytest.approx(300)
    assert effective_ppi(6000, 3000, frame) == pytest.approx(300)            # the cropped width does not count
    assert effective_ppi(3000, 3000, frame, zoom=2) == pytest.approx(150)


def place(template="editorial_classic_plate", **content):
    slots = {e.slot: PhotoPlacement(asset_id="a") for e in registry.get_template(template).images}
    return resolve(Content(template_id=template, photos=slots, **content), Setting(style_id="editorial_classic"), 5)


@pytest.mark.parametrize("width,severity", [(2600, None), (1500, "warning"), (1200, "serious")])
def test_ppi_findings(width, severity):
    found = [f.severity for f in check(place(), {"a": Asset("a", width, round(width * 303 / 216), "a.jpg")}, 5)]
    assert found == ([severity] if severity else [])


def test_headline_shrinks_then_reports_overflow():
    short = place("editorial_classic_opener_split", texts={"headline": "Vara"})
    long = place("editorial_classic_opener_split", texts={"headline": "O vară lungă la marginea satului"})
    sizes = [next(e.size_pt for e in i.elements if e.id == "headline") for i in (short, long)]
    assert sizes[0] >= sizes[1] and not check(long, ASSET, 5)
    flood = place("editorial_classic_opener_split", texts={"headline": "Nesfârșit " * 60})
    assert "overflow" in [f.code for f in check(flood, ASSET, 5)]
    word = place("editorial_classic_opener_split", texts={"headline": "Supercalifragilistic" * 5})
    assert "overflow" in [f.code for f in check(word, ASSET, 5)]


def test_body_flows_through_columns_without_losing_words():
    words = " ".join(f"cuvânt{i}" for i in range(240))
    font, size = "Spectral-Regular", 10
    layout = type_.lay_out(words, font, size, 14, 0, 182, 126, columns=2, gap_mm=8, max_lines=200)
    assert layout.fits and " ".join(line.text for line in layout.lines) == words
    assert {line.x_mm for line in layout.lines} == {0, 95}
    assert all(type_.width_pt(line.text, font, size) <= pt(87) + 0.1 for line in layout.lines)
    part, rest = type_.split_to_fit(words, lambda t: len(t) < 500)
    assert f"{part} {rest}" == words


def test_missing_glyph_is_reported():
    assert "missing_glyph" in [f.code for f in check(place("editorial_classic_opener_split", texts={"headline": "山"}), ASSET, 5)]
    for font in type_.font_files():
        assert type_.missing_glyphs("ăâîșțĂÂÎȘȚ„”–—’", font) == []


def test_text_closes_up_when_optional_parts_are_absent():
    with_standfirst = place("editorial_classic_story_1", texts={"headline": "Vara", "standfirst": "Un capitol", "body": "Text"})
    without = place("editorial_classic_story_1", texts={"headline": "Vara", "body": "Text"})
    y = [next(e.frame_mm.y for e in i.elements if e.id == "body") for i in (with_standfirst, without)]
    assert y[1] < y[0]


def test_overlap_and_bounds_are_detected():
    instance = place("editorial_classic_closing_2")
    a, b = [e for e in instance.elements if e.type == "image"]
    b.frame_mm = a.frame_mm.model_copy(update={"y": 20})
    assert "overlap" in [f.code for f in check(instance, ASSET, 5)]
    a.frame_mm = Frame(x=-20, y=0, w=100, h=100)
    assert "out_of_bounds" in [f.code for f in check(instance, ASSET, 5)]


def test_sequence_rules():
    good = [(1, 1, "cover"), (2, 1, "single_page"), (3, 1, "single_page"), (4, 2, "spread"),
            (6, 1, "single_page"), (7, 1, "single_page"), (8, 1, "single_page")]
    assert check_sequence(good, 8) == []
    codes = lambda units: {f.code for f in check_sequence(units, 8)}
    assert "spread_parity" in codes(good[:2] + [(3, 2, "spread")] + good[4:])
    assert "sequence" in codes(good[:1] + good[2:])
    assert "page_count" in codes(good[:-1])


def test_pdf_pages_boxes_fonts_and_text():
    data = render_bytes([place("editorial_classic_opener_split", texts={"headline": "Țărm și înălțime"}), place("editorial_classic_opener_ink")], Source(), ASSET)
    pages = PdfReader(io.BytesIO(data)).pages
    assert len(pages) == 4
    for page in pages:
        assert [float(v) for v in page.trimbox] == pytest.approx([pt(3), pt(3), pt(213), pt(300)], abs=0.01)
        assert [float(v) for v in page.bleedbox] == pytest.approx([0, 0, pt(216), pt(303)], abs=0.01)
    assert "Țărm și înălțime" in " ".join(pages[0].extract_text().split())


def test_spread_is_continuous_across_the_fold():
    data = render_bytes([place("editorial_classic_opener_ink")], Source(), ASSET)
    left, right = (np.asarray(rasterise(data, i, 72), dtype=int) for i in (0, 1))
    assert left.shape == right.shape
    assert abs(left[:, -2] - right[:, 1]).max() <= 8             # the same picture on both sides of the fold
    ramp = np.concatenate([left[400, ::40, 0], right[400, ::40, 0]])
    assert (np.diff(ramp) > 0).all()                              # nothing repeated or missing


def test_masthead_stands_on_its_capitals_unless_one_has_an_accent():
    tops = {t: next(e.ascent for e in place("editorial_classic_cover_red", texts={"masthead": t}).elements if e.id == "masthead")
            for t in ("Nord", "Țara", "Înalt")}
    assert tops["Nord"] == tops["Țara"] < tops["Înalt"]


@pytest.mark.parametrize("template", TEMPLATES)
def test_a_longer_text_grows_into_free_room_and_is_only_reported_when_there_is_none(template):
    """Overflow is reported only when the page has no room left; a text that grows never covers anything."""
    t = registry.get_template(template)
    design = next(d for d in registry.designs() if template.startswith(d + "_"))
    for page in (4, 5):
        texts = {e.slot: PROSE[:round(e.capacity * (1.35 if e.max_lines > 1 else 1))].strip() for e in t.texts if e.capacity}
        content = Content(template_id=t.id, photos={e.slot: PhotoPlacement(asset_id="a") for e in t.images}, texts=texts)
        instance = resolve(content, Setting(design, title="Țărm", contents=[("First", 4), ("Second", 8)]), page)
        found = [f for f in check(instance, ASSET, page) if f.code != "overflow"]
        assert [f.message for f in found] == []
        for e in instance.elements:
            if e.type == "text" and e.overflow and e.max_lines > 1:     # reported: even all the free room was too little
                spec = registry.get_style(design).text_styles[next(x for x in t.texts if x.id == e.id).style]
                smallest = (e.size_pt, e.size_pt)
                assert not fit(e.text, e.font, smallest, spec.leading, e.tracking, e.frame_mm.w, e.room_mm,
                               ascent=e.ascent, descent=e.descent, columns=e.columns, gap_mm=e.column_gap_mm,
                               max_lines=e.max_lines)[1].fits


def test_some_texts_really_grow():
    grew = 0
    for template in TEMPLATES:
        t = registry.get_template(template)
        design = next(d for d in registry.designs() if template.startswith(d + "_"))
        texts = {e.slot: PROSE[:round(e.capacity * 1.2)].strip() for e in t.texts if e.capacity and e.max_lines > 1}
        content = Content(template_id=t.id, photos={e.slot: PhotoPlacement(asset_id="a") for e in t.images}, texts=texts)
        instance = resolve(content, Setting(design, title="Țărm"), 5)
        for e in instance.elements:
            original = next((x for x in t.texts if x.id == e.id), None)
            grew += bool(original and e.type == "text" and not e.overflow and e.frame_mm.h > original.frame_mm.h + 1)
    assert grew > 0


NAMED = [t for t in TEMPLATES if any(e.slot == "masthead" for e in registry.get_template(t).texts)]


@pytest.mark.parametrize("template", [t for t in NAMED if not registry.get_template(t).colours])
def test_a_name_on_a_busy_photo_is_shaded_only_where_it_stands(template):
    """On a page whose words keep their colours, a shade behind an unreadable name stays close to it."""
    t = registry.get_template(template)
    busy = lambda asset, box: [(0, 0, 0), (255, 255, 255)] * 24
    design = next(d for d in registry.designs() if template.startswith(d + "_"))
    content = Content(template_id=t.id, photos={e.slot: PhotoPlacement(asset_id="a") for e in t.images},
                      texts={"masthead": "Adam"})
    instance = resolve(content, Setting(design, title="Adam", facts={"a": Facts(8400, 5940, (0.5, 0.5))}, tone=busy), 1)
    name = next(e for e in instance.elements if e.id == "masthead")
    shades = [e for e in instance.elements if e.id.startswith("masthead_shade")]
    if shades:                                                              # else a scrim of the template made it readable
        assert name.color == "#FFFFFF"
    for shade in shades:
        f = shade.frame_mm
        assert f.h <= name.frame_mm.h + 2 * 14 + t.trim_mm.height / 3      # near the name, or out to the nearer edge
        assert f.y <= name.frame_mm.bottom and f.bottom >= name.frame_mm.y  # and behind it
        assert f.w <= t.trim_mm.width + 2 * 3 + 0.01                        # on its own page only


@pytest.mark.parametrize("template", [t for t in NAMED if registry.get_template(t).colours])
def test_a_name_on_a_busy_photo_gets_a_shadow_on_its_letters_never_a_box(template):
    """On a cover whose words adapt, where the name's colour does not read its letters get a soft shadow of their own;
    nothing is laid over the photograph."""
    from apps.magazines.looks import READABLE, legible

    t = registry.get_template(template)
    busy = lambda asset, box: [(0, 0, 0), (255, 255, 255)] * 24             # black and white patches: no colour reads
    design = next(d for d in registry.designs() if template.startswith(d + "_"))
    content = Content(template_id=t.id, photos={e.slot: PhotoPlacement(asset_id="a") for e in t.images},
                      texts={"masthead": "Adam"})
    instance = resolve(content, Setting(design, title="Adam", facts={"a": Facts(8400, 5940, (0.5, 0.5))}, tone=busy), 1)
    name = next(e for e in instance.elements if e.id == "masthead")
    designed = {e.id for e in t.elements}
    assert not [e.id for e in instance.elements if e.type in ("rect", "gradient") and e.id not in designed]
    if legible(name.color, busy(None, None)) < READABLE:
        assert name.shadow and 0 < name.shadow_strength <= 1
    else:
        assert not name.shadow


@pytest.mark.parametrize("light", [160, 235])
def test_the_shadow_of_a_name_is_as_weak_as_it_can_be(light):
    from apps.layouts.resolver import SHADOWS, _name_box, _veiled
    from apps.layouts.schema import DrawnRect
    from apps.magazines.looks import READABLE, legible

    warm = lambda asset, box: [(70, 45, 30), (light, light - 10, light - 30)] * 24       # dark hair on a light wall
    content = Content(template_id="editorial_classic_cover_red", photos={"hero": PhotoPlacement(asset_id="a")},
                      texts={"masthead": "Adam", "issue_label": "Personal edition", "date_label": "May 2026"})
    setting = Setting("editorial_classic", title="Adam", facts={"a": Facts(8400, 5940, (0.5, 0.5))}, tone=warm)
    elements = resolve(content, setting, 1).elements
    name = next(e for e in elements if e.id == "masthead")
    assert name.shadow and name.shadow_strength in SHADOWS
    weaker = SHADOWS[SHADOWS.index(name.shadow_strength) - 1] if name.shadow_strength > SHADOWS[0] else 0
    seen = warm(None, None)
    box = _name_box(name)
    glow = DrawnRect(type="rect", id="glow", color=name.shadow, opacity=weaker, frame_mm=box)
    assert weaker == 0 or legible(name.color, _veiled(seen, box, [glow])) < READABLE      # one step less would not read


def test_subheads_stay_as_written_unless_the_layout_asks_for_capitals():
    words = PROSE[:300].strip() + "\n## The first dance\n" + PROSE[300:600].strip()
    content = Content(template_id="editorial_classic_letter_0", texts={"body": words, "headline": "Hello"})
    body = lambda: next(e for e in resolve(content, Setting("editorial_classic", title="x"), 3).elements if e.type == "text" and e.slot == "body")
    assert body().head and body().head.uppercase is False
    template = registry.get_template("editorial_classic_letter_0")
    upper = template.model_copy(update={"elements": [e.model_copy(update={"subheads_upper": True}) if getattr(e, "slot", "") == "body" else e
                                                     for e in template.elements]})
    e = next(e for e in resolve(content, Setting("editorial_classic", title="x"), 3, upper).elements if e.type == "text" and e.slot == "body")
    assert e.head.uppercase is True


def test_a_subhead_never_ends_a_column_without_its_words():
    """Where the columns share the lines, a subhead at the foot of one goes over with its words, and the empty line
    before it takes no room at the top of the next."""
    lines = [("a", 0, False)] * 5 + [("", 0, False), ("Music", 0, True)] + [("b", 0, False)] * 7
    placed = type_._columns(lines, 2)
    assert placed[6] == (1, 0) and placed[7] == (1, 1)          # the subhead heads the second column, its words beneath
    assert placed[5][0] == 0 and all(c == 0 for c, _ in placed[:5])
    two = [("a", 0, False)] * 4 + [("b", 0, False)] * 4
    assert type_._columns(two, 2) == [(0, r) for r in range(4)] + [(1, r) for r in range(4)]


def test_the_accent_is_the_looks_whatever_the_design_had():
    """A look with a colour of its own (Wedding: its pink) sets in it all that the design sets in its accent: the large letter
    and the subheadings of the main text; other looks keep the design's."""
    from apps.magazines import looks

    pink = looks.accent("wedding")
    assert pink and looks.looks()["wedding"]["accents"][0] == pink and len(looks.looks()["wedding"]["accents"]) <= 3
    words = PROSE[:300].strip() + "\n## The day\n" + PROSE[300:600].strip()
    content = Content(template_id="editorial_classic_letter_0", texts={"body": words, "headline": "Hello"})
    for accent, colour in ((pink, pink), ("", registry.get_style("editorial_classic").colour("accent"))):
        e = next(e for e in resolve(content, Setting("editorial_classic", title="x", accent=accent), 3).elements
                 if e.type == "text" and e.slot == "body")
        assert e.head and e.head.color.lower() == e.drop.color.lower() == colour.lower()


def test_one_large_letter_a_page_and_the_other_running_text_without_serifs():
    """A page has one running text in the design's running face, with its large letter: the main one. Any other running
    text of that page is set in the face of the captions, without one."""
    style, long = registry.get_style("editorial_classic"), PROSE[:900].strip()
    from apps.lab import drafting
    page = drafting.parsed({"schema_version": 1, "id": "editorial_classic_two_texts", "name": "Two texts", "kind": "single_page", "elements": [
        {"id": "body", "type": "text", "slot": "body", "style": "body", "max_lines": 200, "frame_mm": {"x": 14, "y": 20, "w": 85, "h": 120}},
        {"id": "body_2", "type": "text", "slot": "body_2", "style": "body", "max_lines": 200, "frame_mm": {"x": 111, "y": 20, "w": 85, "h": 120}}]})
    content = Content(template_id=page.id, texts={"body": long, "body_2": long})
    drawn = {e.slot: e for e in resolve(content, Setting("editorial_classic", title="x"), 3, template=page).elements if e.type == "text"}
    assert drawn["body"].drop and drawn["body"].font == style.text_styles["body"].font
    assert drawn["body_2"].drop is None and drawn["body_2"].font == style.text_styles["caption"].font


def test_one_large_letter_a_spread_even_with_running_text_on_both_pages():
    """On a spread the rule holds for both pages together: the running text of the other page has neither the large letter
    nor the serif face."""
    style, long = registry.get_style("editorial_classic"), PROSE[:900].strip()
    for template_id in ("editorial_classic_wedding_ceremony", "editorial_classic_wedding_charm"):
        content = Content(template_id=template_id, texts={"body": long, "body_2": long})
        drawn = {e.slot: e for e in resolve(content, Setting("editorial_classic", title="x"), 3).elements if e.type == "text"}
        assert drawn["body"].drop and drawn["body"].font == style.text_styles["body"].font
        assert drawn["body_2"].drop is None and drawn["body_2"].font == style.text_styles["caption"].font


def test_on_a_dark_page_the_large_letter_and_the_running_head_are_light():
    """White words on a dark page (Birthday's night collage): the large letter takes their colour instead of the design's
    dark one, and the magazine's name at the top is white where no photograph is beneath it."""
    long = PROSE[:400].strip()
    from apps.lab import drafting
    page = drafting.parsed({"schema_version": 1, "id": "modern_visual_dark", "name": "Dark", "kind": "single_page", "background": "dark",
                            "elements": [{"id": "body", "type": "text", "slot": "body", "style": "body", "max_lines": 200, "color": "on_dark",
                                          "frame_mm": {"x": 14, "y": 40, "w": 120, "h": 120}}]})
    content = Content(template_id=page.id, texts={"body": long})
    drawn = [e for e in resolve(content, Setting("modern_visual", title="Birthday"), 3, template=page).elements if e.type == "text"]
    body = next(e for e in drawn if e.slot == "body")
    assert body.drop and body.drop.color.upper() == "#FFFFFF"
    assert all(e.color.upper() == "#FFFFFF" for e in drawn if e.slot in RUNNING)


def test_a_top_tip_has_a_large_title_in_capitals_and_words_as_heavy_as_the_subheads():
    style = registry.get_style("editorial_classic")
    content = Content(template_id="editorial_classic_wedding_aisle", texts={"tip_title": "Good to know", "tip": "Book early."})
    drawn = {e.slot: e for e in resolve(content, Setting("editorial_classic", title="x"), 3).elements if e.type == "text"}
    title, words = drawn["tip_title"], drawn["tip"]
    assert title.text == "GOOD TO KNOW" and title.size_pt > style.text_styles["label"].size_pt[1]
    assert words.font == style.text_styles["label"].font
    assert words.size_pt == pytest.approx(style.text_styles["body"].size_pt[1] * 1.15, abs=0.1)


def test_a_long_text_begins_with_a_large_letter():
    from apps.rendering.text import lay_out

    def body(design, words, **more):
        name = f"{design}_letter_0"
        content = Content(template_id=name, texts={"body": words, "headline": "Hello"}, **more)
        return next(e for e in resolve(content, Setting(design, title="x"), 3).elements if e.type == "text" and e.slot == "body")

    long = PROSE[:900].strip()
    for design in registry.designs():
        style, e = registry.get_style(design), body(design, long)
        assert e.drop and e.drop.font == style.drop_cap.font and e.drop.color.startswith("#") and not e.overflow and e.text == long
        # the main text of a page always begins with one, even short; never before a quotation mark or a figure
        assert body(design, long[:200]).drop and body(design, "“" + long).drop is None and body(design, "7 " + long).drop is None
        for first in "TQÎÀJWI":
            options = dict(columns=e.columns, gap_mm=e.column_gap_mm, max_lines=e.max_lines, ascent=e.ascent, descent=e.descent)
            words = first + long[1:]
            plain = lay_out(words, e.font, e.size_pt, e.leading_pt, 0, e.frame_mm.w, 250, **options)
            laid = lay_out(words, e.font, e.size_pt, e.leading_pt, 0, e.frame_mm.w, 250, drop=e.drop, **options)
            cap, n = laid.cap, e.drop.lines
            assert cap.text == first and cap.baseline_mm <= laid.lines[n - 1].baseline_mm + 0.01                     # nothing hangs into the line under it
            assert cap.text + " ".join(line.text for line in laid.lines) == " ".join(line.text for line in plain.lines)
            assert len({round(line.x_mm, 3) for line in laid.lines[:n]}) == 1 and laid.lines[0].x_mm > 2 and laid.lines[n].x_mm == 0
        full = next(PROSE[:n] for n in range(len(PROSE), 400, -20) if not body(design, PROSE[:n]).overflow)
        assert body(design, full).text == type_.clean(full).strip()                                                       # the letter never costs words


def _bridal(colours="", shade=None):
    """The Wedding cover with its own words, on a photograph of one colour (`shade`) or of unknown colours."""
    from apps.magazines import looks
    from apps.magazines.placeholder import COVER
    t = registry.get_template("editorial_classic_cover_bridal")
    texts = {"masthead": "Wedding"} | {s: v for s, v in (COVER | looks.cover_words("wedding")).items() if s in t.text_slots}
    content = Content(template_id=t.id, photos={"hero": PhotoPlacement(asset_id="a")}, texts=texts, role="cover")
    tone = (lambda asset, box: [shade] * 48) if shade else None
    facts = {"a": Facts(2000, 2828)} if shade else {}
    return resolve(content, Setting("editorial_classic", title="Wedding", masthead=looks.masthead("wedding"), colours=colours,
                                    tone=tone, facts=facts), 1)


def test_the_cover_colours_chosen_hold_for_every_word():
    words = lambda i: {e.color for e in i.elements if e.type in ("text", "rule")}
    assert words(_bridal("light")) == {"#FFFFFF"}
    assert words(_bridal("dark")) == {"#12212B"}
    designed = _bridal("accent")
    assert "#C20255" in words(designed) and not any(e.type == "rect" for e in designed.elements)


def test_by_themselves_the_cover_words_read_on_the_photograph():
    from apps.magazines.looks import READABLE, legible
    light, dark = _bridal("", (250, 250, 250)), _bridal("", (20, 20, 25))
    assert {e.color for e in light.elements if e.type == "text" and e.slot != "masthead"} >= {"#C20255", "#12212B"}   # as designed
    assert all(legible(e.color, [(20, 20, 25)]) >= READABLE for e in dark.elements if e.type == "text")
    assert not any(e.type == "rect" for e in light.elements + dark.elements)     # one colour reads: no veil


def test_letters_set_tight_never_too_far_to_measure():
    """A title set as tight as Wedding's: a pair whose shapes never come near enough still gets its spacing (was a ValueError)."""
    from apps.rendering import optical
    assert len(optical.spacing("Rock Star", name="VidaRo-Regular", tracking=-0.06)) == 9
    assert len(optical.spacing("Star", name="VidaRo-Regular", tracking=-0.06)) == 4


def test_words_set_bold_italic_or_underlined_keep_only_those_marks():
    """The editor's B, I and U: only <b>, <i> and <u> are kept, each closed; the words are measured and broken in their
    face, every line standing by itself, and a family without an italic or a bold has its own face made so."""
    assert type_.tidy('a <strong>b</strong> <I>c <span onclick="x">d</span> e') == "a <b>b</b> <i>c d e</i>"
    assert type_.tidy("<b></b>x<u>y") == "x<u>y</u>" and type_.plain("<b>x</b> <i>y</i>") == "x y"
    lines, ok = type_.break_lines("The little <i>things we kept</i> all year", "PlayfairDisplay-Regular", 40, 0, 200)
    assert ok and [line for line, _, _ in lines][1:3] == ["<i>things we</i>", "<i>kept</i> all"]
    assert type_.width_pt("<i>things</i>", "PlayfairDisplay-Regular", 40) == type_.width_pt("things", "PlayfairDisplay-Italic", 40)
    assert type_.variant("PlayfairDisplay-Regular", False, True) == ("PlayfairDisplay-Italic", False, False)
    assert type_.variant("Barlow-Regular", False, True) == ("Barlow-Regular", False, True)          # no italic: it leans
    assert type_.variant("VidaRo-Regular", True, False) == ("VidaRo-Regular", True, False)          # no bold: drawn bolder
    instance = resolve(Content(template_id="editorial_classic_letter_0", texts={"headline": "Hello <u>dear</u> <b>you</b>"}),
                       Setting("editorial_classic", title="x"), 3)
    pdf = render_bytes([instance], Source(), ASSET)
    assert "Hello dear you" in " ".join(PdfReader(io.BytesIO(pdf)).pages[0].extract_text().split())


def test_a_title_on_two_lines_has_its_second_in_italic():
    """The little things: the title on two lines as even as can be, the second italic, unless the owner styled it."""
    content = Content(template_id="editorial_classic_wedding_ceremony", texts={"headline": "The little things"})
    found = next(e for e in resolve(content, Setting("editorial_classic"), 10).elements if e.type == "text" and e.slot == "headline")
    assert found.text == "The little\n<i>things</i>" and not found.overflow
    own = content.model_copy(update={"texts": {"headline": "<b>The</b> little things"}})
    assert next(e for e in resolve(own, Setting("editorial_classic"), 10).elements if e.type == "text" and e.slot == "headline").text \
        == "<b>The</b> little things"


def test_the_contents_repeats_photos_of_the_magazine_with_their_page():
    """On the Wedding contents the photographs under the big numbers are those chapters' own, so each number is the page
    it stands on; a photograph of each column comes from another page inside, with that page's number on it: the chapters
    the page does not number yet first, never one already on the page, and left out where the list leaves no room."""
    from apps.layouts.resolver import inside_photos

    pages = [(4, Content(template_id="editorial_classic_wedding_aisle", photos={"hero": PhotoPlacement(asset_id="p4")}, role="aisle")),
             (6, Content(template_id="editorial_classic_wedding_charm", photos={"hero": PhotoPlacement(asset_id="p6")}, role="charm")),
             (8, Content(template_id="editorial_classic_wedding_passion", photos={"hero": PhotoPlacement(asset_id="p8")}, role="passion")),
             (10, Content(template_id="editorial_classic_wedding_ceremony", photos={"a": PhotoPlacement(asset_id="p10")}, role="ceremony")),
             (12, Content(template_id="editorial_classic_wedding_aisle", photos={"hero": PhotoPlacement(asset_id="p12")}, role="aisle"))]
    inside = inside_photos(pages)
    assert {page for page, *_ in inside} >= {4, 10}
    rows = [("Aisle", 4, ""), ("Table", 6, ""), ("Golden", 8, ""), ("Little", 10, "")]
    setting = Setting("editorial_classic", contents=rows, inside=inside)
    here = {s: PhotoPlacement(asset_id=f"own_{s}") for s in "abc"}
    drawn = resolve(Content(template_id="editorial_classic_wedding_contents", photos=here, role="letter"), setting, 3).elements
    shown = {e.slot: e.asset_id for e in drawn if e.type == "image" and e.slot in "abc"}
    assert shown == {"b": "p4", "a": "p6", "c": "p8"}                # number_b is the first chapter, number_a the second...
    repeated = [e for e in drawn if e.type == "image" and e.slot.startswith("repeat_")]
    numbers = [e for e in drawn if e.type == "contents" and e.id.startswith("repeat_")]
    assert [e.slot for e in repeated] == ["repeat_one", "repeat_two"] and len(numbers) == 2
    assert numbers[0].rows[0].page == 10                            # the chapter not numbered on the page yet
    under = {e.slot: e.frame_mm for e in drawn if e.type == "image"}
    for number in (e for e in drawn if e.type == "contents" and e.numbers == "only"):       # at the foot of its photograph, whole on it
        photo = under[number.overlaps[0]]
        assert photo.x <= number.frame_mm.x and photo.y + photo.h * 0.6 < number.frame_mm.y and number.frame_mm.bottom < photo.bottom, number.id
    assert len({e.asset_id for e in repeated}) == 2 and not {e.asset_id for e in repeated} & set(shown.values())
    # the caption of a photograph under a big number is that photograph's, never the one of the photograph it replaced
    said = Setting("editorial_classic", contents=rows, inside=inside, everywhere=True,
                   suggested={**{f"own_{s}": f"Words of own {s}" for s in "abc"}, "p4": "Words of p4", "p6": "Words of p6", "p8": "Words of p8"})
    ours = Content(template_id="editorial_classic_wedding_contents", photos=here, role="letter", texts={"caption_b": "Written for own b"})
    captions = {e.id: e.text for e in resolve(ours, said, 3).elements if e.type == "text" and e.id.startswith("caption_")}
    assert captions == {"caption_a": "Words of p6", "caption_b": "Words of p4", "caption_c": "Words of p8"}
    left = next(e for e in drawn if e.id == "repeat_one")
    assert left.frame_mm.y >= 108 + 4 * 26                          # beneath the four rows of the list
    long = Setting("editorial_classic", contents=rows * 3, inside=inside)
    full = resolve(Content(template_id="editorial_classic_wedding_contents", photos=here, role="letter"), long, 3).elements
    assert not any(e.id == "repeat_two" for e in full)               # its four rows leave no room


def test_a_standfirst_ends_on_the_line_of_the_story_beside_it():
    """Down the aisle: the title and its standfirst stand low, the standfirst's last line on the story's last line."""
    content = Content(template_id="editorial_classic_wedding_aisle", texts={
        "headline": "Down the aisle", "standfirst": "No organ and no quartet.", "body": PROSE[:900]},
        photos={e.slot: PhotoPlacement(asset_id="x") for e in registry.get_template("editorial_classic_wedding_aisle").images})
    drawn = {e.slot: e for e in resolve(content, Setting("editorial_classic"), 4).elements if e.type == "text"}
    body, stand, head = drawn["body"], drawn["standfirst"], drawn["headline"]
    sink = body.descent * body.size_pt * 25.4 / 72
    assert abs(stand.frame_mm.bottom - (body.frame_mm.bottom - sink)) < 0.1 and head.frame_mm.bottom < stand.frame_mm.y


def test_a_text_with_date_in_it_carries_the_magazines_month():
    """{date} in a design's or a look's words is the month and year the magazine was made, as its language writes them:
    the Wedding contents says "December 2026" where it said "Issue 01"."""
    import datetime

    from apps.magazines.languages import dated, get_language

    when = get_language("en").month(datetime.date(2026, 12, 25))
    assert when == "December 2026" and dated("{date}", when) == "December 2026" and dated("Issue {date}", "") == "Issue {date}"
    letter = next(p for p in registry.get_design("editorial_classic").front if "editorial_classic_wedding_contents" in p.layouts)
    assert letter.texts["issue_line"] == "{date}"


def test_the_top_of_every_page_inside_carries_the_name_on_the_cover():
    """The magazine's name as its owner last wrote it on the cover, on every page inside: renamed, it changes everywhere."""
    t = registry.get_template("editorial_classic_wedding_clean")
    content = Content(template_id=t.id, photos={e.slot: PhotoPlacement(asset_id="a") for e in t.images})
    for title in ("Clara & Tom", "Ana și Dan"):
        heads = [e.text for e in resolve(content, Setting("editorial_classic", title=title), 4).elements
                 if e.type == "text" and e.slot in ("running_head", "running_head_right")]
        assert heads and set(heads) == {title}


def test_an_empty_line_typed_between_paragraphs_is_printed():
    """Every Enter is kept as it was typed: an empty line in print, but none before the first words or after the last."""
    from apps.rendering.text import paragraphs

    assert paragraphs("\nOne\n\nTwo\n\n\nThree\n") == [("One", False), ("", False), ("Two", False), ("", False), ("", False), ("Three", False)]


@pytest.mark.parametrize("design", registry.designs())
def test_every_layout_gives_each_of_its_text_places_blind_text_and_so_a_story(design):
    """Every layout, also one drawn tomorrow in the lab: each place that takes words gets blind text, which is where the
    story is written. A place without it would stay empty in print and nobody would know."""
    from apps.layouts.resolver import Setting
    from apps.magazines import composer
    from apps.magazines.placeholder import Filler

    for name, template in registry.templates().items():
        if not name.startswith(design) or template.kind == "cover":
            continue
        content = Content(template_id=name, photos={e.slot: PhotoPlacement(asset_id="a") for e in template.images}, role="story")
        filler = Filler({})
        setting = Setting(style_id=design)
        composer.fill(template, content, setting, 5, filler)
        assert composer.bare_places(template, content, setting, filler) == [], name


def test_the_date_of_a_page_is_a_title_we_write_when_the_cameras_do_not_tell_the_day():
    """Wedding: the date. When the cameras do not tell the day, its place takes blind text, so the story writes a title
    there (the page was left without one). When the day is known, it stands there and nothing is written over it."""
    from apps.layouts.resolver import Setting
    from apps.magazines import composer
    from apps.magazines.placeholder import Filler

    template = registry.get_template("editorial_classic_wedding_date")
    content = Content(template_id=template.id, photos={e.slot: PhotoPlacement(asset_id="a") for e in template.images}, role="closing")
    filler = Filler({})
    composer.fill(template, content, Setting(style_id="editorial_classic"), 10, filler)
    assert content.placeholder["headline"]
    dated = Content(template_id=template.id, photos=content.photos, role="closing")
    composer.fill(template, dated, Setting(style_id="editorial_classic", day="14 June"), 10, Filler({}))
    assert "headline" not in dated.placeholder


def test_a_place_too_small_for_any_of_its_blind_words_still_gets_some(monkeypatch):
    """Blind text is where the story is written: when not even one of its words fits, shorter ones stand there."""
    from apps.magazines import composer
    from apps.magazines.placeholder import Filler

    template = registry.get_template("editorial_classic_wedding_date")
    content = Content(template_id=template.id, photos={e.slot: PhotoPlacement(asset_id="a") for e in template.images}, role="closing")
    real = composer.resolve

    def narrow(trial, *rest):           # the title overflows unless it is one of the shortest blind words
        drawn = real(trial, *rest)
        for d in drawn.elements:
            if getattr(d, "slot", "") == "headline" and d.text not in composer.SHORTEST_BLIND:
                d.overflow = True
        return drawn

    monkeypatch.setattr(composer, "resolve", narrow)
    composer.fill(template, content, Setting(style_id="editorial_classic"), 10, Filler({}))
    assert content.placeholder["headline"] in composer.SHORTEST_BLIND


ACCENTED = ("Înainte de seară, Ștefan își așază mâna pe umărul Ilincăi. Încă râd, Țuca aduce flori. ") * 80


def _bare(text):
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


@pytest.mark.parametrize("template", TEMPLATES)
def test_a_title_with_accented_capitals_fits_where_the_same_without_accents_does(template):
    """Â, Ș or Î rise above the capitals: the place grows upwards by as much, never a "text doesn't fit" of its own."""
    t = registry.get_template(template)
    design = next(d for d in registry.designs() if template.startswith(d + "_"))
    usual = {e.slot: ACCENTED[:e.capacity].strip() for e in t.texts if e.capacity}

    def problems(texts):
        content = Content(template_id=t.id, photos={e.slot: PhotoPlacement(asset_id="a") for e in t.images}, texts=texts)
        return {f.message for f in check(resolve(content, Setting(design, title="Țărm", contents=[("First", 4)]), 4), ASSET, 4)}

    for e in t.texts:
        if e.capacity and e.style != "body":
            title = ACCENTED[:e.capacity].strip().upper()
            assert problems(usual | {e.slot: title}) <= problems(usual | {e.slot: _bare(title)}), e.slot


def test_accents_rise_into_the_room_above_and_the_capitals_stay_where_they_were():
    def headline(words):
        content = Content(template_id="editorial_classic_wedding_text", photos={"hero": PhotoPlacement(asset_id="a")},
                          texts={"headline": words, "standfirst": "Seara începe."})
        drawn = {e.slot: e for e in resolve(content, Setting("editorial_classic", title="x"), 8).elements if e.type == "text"}
        return drawn["headline"], drawn["standfirst"]
    accented, under = headline("Când se pornește")
    bare, under_bare = headline("Cand se porneste")
    assert not accented.overflow and not bare.overflow
    assert accented.frame_mm.y < bare.frame_mm.y              # the accents above
    assert abs(under.frame_mm.y - under_bare.frame_mm.y) < 0.5   # the words beneath where they were


def test_a_look_keeps_its_own_pages_and_settings_in_its_own_folder():
    """Wedding's pages, drafts and example in editorial_templates/looks/wedding/, with their ids as ever; every look's
    settings in its look.json, and config/collections.json only what the site says about it."""
    from apps.magazines import collections, looks
    folder = settings.TEMPLATE_LIBRARY / "looks" / "wedding"
    own = {json.loads(p.read_text("utf-8"))["id"] for p in (folder / "layouts").glob("*.json")}
    assert set(looks.own_layouts("wedding")) <= own and set(looks.own_covers("wedding")) <= own
    assert own <= set(registry.templates()) and not list((settings.TEMPLATE_LIBRARY / "editorial_classic" / "layouts").glob("wedding_*"))
    assert registry.examples("editorial_classic", "wedding")[0].parent == folder / "examples"
    site = json.loads((settings.BASE_DIR / "config" / "collections.json").read_text("utf-8"))
    pages = [page for group in site for page in group["pages"]]
    assert not any(key in page for page in pages for key in collections.LOOK_KEYS)
    assert all(collections.look_file(page["slug"]).is_file() for page in pages)
    assert looks.looks()["wedding"]["design"] == "editorial_classic" and looks.reading("wedding") == "day"


def test_wedding_has_spreads_of_one_photograph_with_few_words_and_an_accessory():
    """Christmas Day: nine photographs alike, four spreads of two columns each told the same scene. These pages hold a
    title, a few lines, one short block of running text with its large first letter and one of the look's accessories
    instead."""
    from apps.magazines import looks
    light = [f"editorial_classic_wedding_{n}" for n in ("keepsake", "keepsake_left", "still", "vista")]
    assert set(light) <= set(looks.own_layouts("wedding"))
    for i in light:
        t = registry.get_template(i)
        assert t.photo_slots == 1 and not t.needs and {e.slot for e in t.texts if e.capacity and not e.slot.startswith("caption")} == {"headline", "standfirst", "body"}
        # an accessory of the look's, each once in a magazine; the wide view keeps its own necklace beside its words
        assert [e.pool for e in t.elements if e.type == "art"] == [not i.endswith("_vista")]
        assert sum(e.capacity for e in t.texts if e.slot in ("headline", "standfirst")) < 320
        body = next(e for e in t.texts if e.slot == "body")
        assert 400 < body.capacity < 1000      # a block of text on every spread, never a long story (and no text it needs:
                                               # the pages for thin material are dealt as before, the Writer fills it)
    assert looks.accessories("wedding") and all((settings.TEMPLATE_LIBRARY / "editorial_classic" / "art" / a).is_file()
                                                for a in looks.accessories("wedding"))


def test_each_accessory_comes_once_in_a_magazine_while_there_are_others(monkeypatch):
    from types import SimpleNamespace
    from apps.layouts.schema import Content
    from apps.magazines import looks
    monkeypatch.setattr(looks, "accessories", lambda slug: ["wedding_ring.png", "wedding_bouquet.png", "wedding_petals.png"])
    pages = [SimpleNamespace(content=Content(template_id=i)) for i in (
        "editorial_classic_wedding_contents", "editorial_classic_wedding_keepsake", "editorial_classic_wedding_still",
        "editorial_classic_wedding_keepsake_left")]
    looks.dress_accessories(pages, "wedding")
    chosen = [p.content.art.get("accessory") for p in pages[1:]]
    assert chosen == ["wedding_bouquet.png", "wedding_petals.png", "wedding_ring.png"]     # the contents shows the rings already
    pages[2].content.art = {}
    looks.dress_accessories(pages, "wedding")                   # made again: the others keep theirs
    assert [p.content.art.get("accessory") for p in pages[1:]] == chosen


def test_a_calmer_page_is_never_the_one_just_before_while_another_will_do(monkeypatch):
    """Christmas Day: the words of the full page would have stood on a busy photograph, and the page beside the photograph
    came on two spreads in a row."""
    from apps.magazines import composer
    get = registry.get_template
    full, text, keep = get("editorial_classic_wedding_full"), get("editorial_classic_wedding_text"), get("editorial_classic_wedding_keepsake")
    monkeypatch.setattr(composer, "too_busy", lambda template, pics: template.id == full.id)
    monkeypatch.setattr(composer, "slot_cost", lambda pic, e: 0)
    pic = object()
    assert composer.steady(full, [pic], [text.id, keep.id], used={keep.id}, before="editorial_classic_wedding_text").id == keep.id
    assert composer.steady(full, [pic], [text.id], used=set(), before="editorial_classic_wedding_text").id == text.id


def test_a_pages_title_is_called_headline_on_every_layout_so_its_words_follow_it_to_another():
    """Page layout: a title keeps its words when the spread takes another page, so no layout calls it otherwise."""
    assert not [(t.id, e.slot) for t in registry.templates().values() for e in t.texts if re.sub(r"_\d+$", "", e.slot) == "title"]


def test_an_accessory_the_photograph_cut_lies_with_that_side_on_the_page_edge(monkeypatch):
    """A bow tie whose strap runs out of its photograph is mirrored on a page whose outer edge is on the other side, never
    left with a straight cut facing the words."""
    from apps.layouts import resolver
    monkeypatch.setattr(resolver, "_cut_sides", lambda style: {"wedding_bow.png": ["left"]})
    assert resolver._mirrored_art("editorial_classic", "wedding_bow.png", ["right", "bottom"], False)
    assert not resolver._mirrored_art("editorial_classic", "wedding_bow.png", ["left", "bottom"], False)
    assert not resolver._mirrored_art("editorial_classic", "wedding_bow.png", ["right", "bottom"], True)   # a mirrored layout
    assert not resolver._mirrored_art("editorial_classic", "wedding_petals.png", ["right", "bottom"], False)
    assert (settings.TEMPLATE_LIBRARY / "editorial_classic" / "art" / "edges.json").is_file()


def test_the_music_page_with_its_violin_comes_only_when_a_photograph_shows_the_music():
    """A violin across a spread of the dinner would tell the wrong story: the page drawn for one subject is dealt only
    where the Photo Editor found it in the photographs, and never swapped in for a calmer page."""
    from apps.magazines import composer, looks
    music = "editorial_classic_wedding_music"
    assert music in looks.own_layouts("wedding") and music in looks.only_with_subject("wedding")
    t = registry.get_template(music)
    assert t.photo_slots == 3 and [e.src for e in t.elements if e.type == "art"] == ["wedding_violin.png"]
    assert {"body", "body_2"} <= {e.slot for e in t.texts}
    design = registry.get_design("editorial_classic")
    dealt = lambda standing: {i for p in composer.for_look(design, "wedding", "x", strict=True, standing=standing).modules
                              for q in p for i in q.layouts}
    assert music not in dealt({})
    assert music in dealt({music: 0})


def test_a_spread_is_offered_only_layouts_with_about_as_many_words():
    """Christmas: a spread of two photographs and a few lines was offered the ceremony, a long story the photographs do not
    hold. Another layout arranges the words anew; it never asks for many more, or far fewer."""
    from types import SimpleNamespace
    from apps.layouts.schema import Content
    from apps.magazines import services
    def offered(layout):
        unit = SimpleNamespace(content=Content(template_id=f"editorial_classic_wedding_{layout}", role="story").model_dump())
        return {c["value"].removeprefix("editorial_classic_wedding_") for c in services.layouts_for(SimpleNamespace(look="wedding", edits={}), unit)}
    assert offered("single") == set()                       # the ceremony holds thirteen times its words
    assert {"keepsake", "keepsake_left", "still", "vista"} <= offered("keepsake") and "text" not in offered("keepsake")
    assert "keepsake" not in offered("text")


def test_a_list_of_contents_is_as_deep_as_its_rows_so_the_photo_beneath_it_does_not_overlap_it():
    """Wedding's contents (My Family): the photo stands 8 mm beneath the list's rows, inside the list's designed frame;
    a second list with no chapters left for it draws nothing at all. Neither is an overlap that stops the print."""
    from apps.layouts.constraints import inked, intersect
    from apps.layouts.schema import DrawnContents, Frame
    rows = [{"title": f"Chapter {n}", "page": n * 2} for n in range(1, 5)]
    listed = DrawnContents(type="contents", id="list_one", frame_mm=Frame(x=14, y=108, w=58, h=130), rows=rows, font="x",
                           size_pt=9, row_mm=25, color="#000000", rule_color="#000000", numbers="left")
    photo = Frame(x=14, y=108 + 4 * 25 + 8, w=58, h=60)
    assert intersect(listed.frame_mm, photo) and not intersect(inked(listed), photo)
    assert inked(listed.model_copy(update={"rows": []})) is None
    numbers = listed.model_copy(update={"numbers": "only"})
    assert inked(numbers) == numbers.frame_mm                      # a big number fills its frame
