"""The Art Director's fine tuning: even titles, no word alone on a last line, quotation marks in the margin, no face in the
fold or under words, captions on one line, the title in the photograph's accent, facing horizons at one height, a person
looking into the spread, and two near-identical photographs never on one spread. All of it measured, no AI."""
from dataclasses import dataclass, field, replace
from types import SimpleNamespace

import numpy as np

from apps.layouts import art
from apps.layouts.schema import Frame
from apps.magazines import composer
from apps.magazines.composer import Pic
from apps.rendering import text as type_

FONT = "Spectral-Regular"


def widths(layout, size=24):
    return [type_.width_pt(line.text, FONT, size) for line in layout.lines]


def test_a_title_has_lines_of_even_length():
    title = "The longest day of the summer by the old mill"
    even = type_.lay_out(title, FONT, 24, 28, 0, 120, 60, max_lines=3)
    greedy = type_.lay_out(title, FONT, 24, 28, 0, 120, 60, max_lines=200)     # running text: broken as it comes
    assert even.line_count == greedy.line_count >= 2
    assert max(widths(even)) - min(widths(even)) < max(widths(greedy)) - min(widths(greedy))
    assert " ".join(line.text for line in even.lines) == title


def test_no_paragraph_ends_in_one_word_alone():
    words = " ".join(["word"] * 40) + " end"
    for count in range(30, 46):
        laid = type_.lay_out(" ".join(["word"] * count), FONT, 10, 13, 0, 60, 200, max_lines=200)
        if laid.line_count > 1:
            assert " " in laid.lines[-1].text, count
    assert type_.lay_out(words, FONT, 10, 13, 0, 60, 200, max_lines=200).fits


def test_an_opening_quotation_mark_hangs_in_the_margin():
    laid = type_.lay_out("“We danced until the lights came on”", FONT, 18, 22, 0, 150, 40, max_lines=3)
    assert laid.lines[0].x_mm < 0
    assert type_.lay_out("We danced", FONT, 18, 22, 0, 150, 40, max_lines=3).lines[0].x_mm == 0


@dataclass
class Shown:
    id: str
    frame_mm: Frame
    type: str = "text"
    slot: str = ""
    text: str = "Words"
    size_pt: float = 9
    color: str = "#c75990"
    overlaps: list = field(default_factory=list)
    asset_id: str = ""
    fit: str = "cover"
    crop: SimpleNamespace = None
    zoom: float = 1
    turn: int = 0
    mirror: bool = False

    def model_copy(self, update):
        return replace(self, **update)


class Crop(SimpleNamespace):
    def model_copy(self, update):
        return Crop(**{**vars(self), **update})


def photo(slot, frame, asset="a", x=0.5, y=0.5):
    return Shown(slot, frame, type="image", slot=slot, asset_id=asset, crop=Crop(x=x, y=y))


def facts(width=6000, height=2000, keep=()):
    return SimpleNamespace(width=width, height=height, keep=keep)


def test_a_face_in_the_fold_is_moved_out_of_it_by_the_crop():
    spread = SimpleNamespace(kind="spread", trim_mm=SimpleNamespace(width=210))
    image = photo("hero", Frame(x=0, y=0, w=420, h=297))
    setting = SimpleNamespace(facts={"a": facts(8000, 2829, (("face", 0.48, 0.3, 0.52, 0.45),))})
    before = art.faces([image], setting)[0][1]
    assert before.x < 210 < before.right                                     # right in the fold
    after = art.faces(art.clear_fold([image], spread, setting), setting)[0][1]
    assert after.right <= 210 - art.FOLD_MM + 0.01 or after.x >= 210 + art.FOLD_MM - 0.01
    assert art.clear_fold([image], spread, setting, own={"hero"})[0].crop.x == 0.5        # the owner's crop stays


def test_words_over_a_face_move_off_it_and_the_name_stays():
    image = photo("hero", Frame(x=0, y=0, w=210, h=297))
    setting = SimpleNamespace(facts={"a": facts(2100, 2970, (("face", 0.4, 0.4, 0.6, 0.5),))})
    face = art.faces([image], setting)[0][1]
    line = Shown("teaser_one", Frame(x=60, y=face.bottom - 9, w=90, h=12), slot="teaser_one")
    name = Shown("masthead", Frame(x=10, y=face.y, w=190, h=30), slot="masthead")
    drawn, over = art.clear_faces([image, line, name], setting)
    assert art.clear_faces([image, line], setting, cover=True)[0][1] == line      # a cover is left as designed
    edge = Shown("caption_a", Frame(x=60, y=face.bottom - 2, w=90, h=6), slot="caption_a")      # touches the margin of its box only
    assert art.clear_faces([image, edge], setting)[0][1] == edge
    moved = drawn[1].frame_mm
    assert moved.y >= face.bottom or moved.bottom <= face.y and not over
    assert drawn[2].frame_mm == name.frame_mm
    deep = Shown("teaser_two", Frame(x=60, y=face.y - 2, w=90, h=face.h + 30), slot="teaser_two")     # no small step clears it
    assert art.clear_faces([image, deep], setting)[1] == ["teaser_two"]


def test_captions_side_by_side_stand_on_one_line():
    a = Shown("caption_a", Frame(x=10, y=200, w=80, h=6), slot="caption_a")
    b = Shown("caption_b", Frame(x=100, y=201.2, w=80, h=6), slot="caption_b")
    far = Shown("caption_c", Frame(x=190, y=230, w=10, h=6), slot="caption_c")
    out = art.baselines([a, b, far])
    assert out[0].frame_mm.y == out[1].frame_mm.y == 201.2 and out[2].frame_mm.y == 230


def test_the_title_takes_the_accent_nearest_the_photograph():
    image = photo("hero", Frame(x=0, y=0, w=210, h=200))
    title = Shown("headline", Frame(x=10, y=210, w=190, h=20), slot="headline", color="#C75990")
    blue = SimpleNamespace(facts={"a": facts()}, accent="#C75990", accents=("#C75990", "#2E5E8C"), tone=lambda a, box: [(40, 90, 160)] * 4)
    assert art.toned_titles([image, title], blue)[1].color == "#2E5E8C"
    one = SimpleNamespace(**{**vars(blue), "accents": ("#C75990",)})        # a single accent: as it was
    assert art.toned_titles([image, title], one)[1].color == "#C75990"


def test_facing_horizons_stand_at_one_height():
    spread = SimpleNamespace(kind="spread", trim_mm=SimpleNamespace(width=210))
    left, right = photo("a", Frame(x=10, y=40, w=190, h=120), "l"), photo("b", Frame(x=220, y=40, w=190, h=120), "r")
    setting = SimpleNamespace(facts={"l": facts(4000, 4000), "r": facts(4000, 4000)}, horizon={"l": 0.47, "r": 0.53}.get)

    def at(e):
        w, h, l, t, r, b = art._window(e, setting.facts[e.asset_id])
        return e.frame_mm.y + (setting.horizon(e.asset_id) * h - t) / (b - t) * e.frame_mm.h
    out = art.horizons([left, right], spread, setting)
    assert abs(at(out[0]) - at(out[1])) < 0.5 < abs(at(left) - at(right))


def pics(n):
    return [Pic(f"{i}", 4000, 3000, f"p{i}.jpg", dhash=f"{(i * 0x9E3779B97F4A7C15) % (1 << 64):016x}") for i in range(n)]


def test_two_nearly_identical_photographs_never_share_a_spread():
    p = pics(6)
    p[1] = replace(p[1], dhash=p[0].dhash)                     # the same moment, twice
    found = composer.apart(np.arange(6), p, [0, 0, 0, 1, 1, 1])
    rows = {0: [p[j].id for j in found[:3]], 1: [p[j].id for j in found[3:]]}
    assert not ({"0", "1"} <= set(rows[0]) or {"0", "1"} <= set(rows[1]))


def test_a_person_looks_into_the_spread():
    spread = SimpleNamespace(span=2, canvas_width=420, images=[], texts=[])
    left, right = SimpleNamespace(frame_mm=Frame(x=10, y=10, w=190, h=270), slot="a"), SimpleNamespace(frame_mm=Frame(x=220, y=10, w=190, h=270), slot="b")
    looking = [replace(pics(1)[0], id="L", facing="left"), replace(pics(1)[0], id="R", facing="right")]
    table = composer.Places(3)
    table.look = lambda pic, group, element: (0.0, False)
    cost, _ = table.table([([spread], left), ([spread], right)], looking)
    assert cost[0, 1] < cost[0, 0] and cost[1, 0] < cost[1, 1]       # the one looking right stands on the left, and so on


def test_words_moved_off_a_face_stay_within_the_safe_margin():
    image = photo("hero", Frame(x=0, y=0, w=210, h=297))
    setting = SimpleNamespace(facts={"a": facts(2100, 2970, (("face", 0.4, 0.04, 0.6, 0.14),))})
    face = art.faces([image], setting)[0][1]
    line = Shown("caption_a", Frame(x=60, y=face.y + 2, w=90, h=12), slot="caption_a")     # up would leave the page
    drawn, over = art.clear_faces([image, line], setting, page=(297, 10))
    assert drawn[1].frame_mm.y >= 10 and (drawn[1].frame_mm.y >= face.bottom or over == ["caption_a"])


def test_a_page_that_comes_again_has_its_title_in_the_other_colour():
    image = photo("hero", Frame(x=0, y=0, w=210, h=150))
    title = Shown("headline", Frame(x=220, y=20, w=180, h=30), slot="headline", color="#C75990")
    on = Shown("headline", Frame(x=10, y=10, w=180, h=30), slot="headline", color="#C75990")
    assert art.varied([image, title], 0, "#C75990", "#12212B")[1].color == "#C75990"          # the first time: as designed
    assert art.varied([image, title], 1, "#C75990", "#12212B")[1].color == "#12212B"          # the second: the other colour
    assert art.varied([image, replace(title, color="#12212B")], 3, "#C75990", "#12212B")[1].color == "#C75990"
    assert art.varied([image, on], 1, "#C75990", "#12212B")[1].color == "#C75990"             # on the photo: as it reads


def test_of_a_burst_the_better_photo_takes_the_larger_place():
    import numpy as np
    from types import SimpleNamespace as N
    from apps.magazines.composer import best_of_burst
    pics = [N(dhash="f0f0f0f0f0f0f0f0", aspect=1.5, relevance=5, sharpness=80),
            N(dhash="f0f0f0f0f0f0f0f1", aspect=1.5, relevance=8, sharpness=90),
            N(dhash="0f0f0f0f0f0f0f0f", aspect=0.7, relevance=9, sharpness=99)]
    found = np.array([0, 1, 2])
    assert list(best_of_burst(found, pics, [300.0, 100.0, 50.0])) == [1, 0, 2]        # the better of the two, larger
    assert list(best_of_burst(found, pics, [300.0, 100.0, 50.0], fixed={0})) == [0, 1, 2]


def test_a_caption_of_ours_that_cannot_leave_a_face_leaves_the_page_with_its_shade_but_the_owners_words_are_named(monkeypatch):
    photo = SimpleNamespace(type="image", id="a", slot="a", frame_mm=Frame(x=0, y=0, w=76, h=84))
    shade = SimpleNamespace(type="gradient", id="shade_a", slot="", frame_mm=Frame(x=0, y=0, w=76, h=40))
    caption = lambda: SimpleNamespace(type="text", id="caption_a", slot="caption_a", text="Words of ours", frame_mm=Frame(x=12, y=12, w=58, h=9))
    monkeypatch.setattr(art, "faces", lambda drawn, setting: [(0, Frame(x=10, y=5, w=60, h=30))])     # a face no small step clears
    drawn, over = art.clear_faces([photo, shade, caption()], None, (), False, (297, 10), ours={"caption_a"})
    assert [d.id for d in drawn] == ["a"] and over == []
    drawn, over = art.clear_faces([photo, shade, caption()], None, (), False, (297, 10))           # the owner's words: named
    assert [d.id for d in drawn] == ["a", "shade_a", "caption_a"] and over == ["caption_a"]
