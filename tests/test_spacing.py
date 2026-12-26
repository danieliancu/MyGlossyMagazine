"""No two texts run into each other: the one with less authority makes room by a discreet step (layouts/spacing.py)."""
from dataclasses import dataclass, field, replace
from types import SimpleNamespace

from apps.layouts import spacing
from apps.layouts.schema import Frame


@dataclass
class Text:
    id: str
    frame_mm: Frame
    type: str = "text"
    text: str = "Words"
    overlaps: list = field(default_factory=list)

    @property
    def slot(self):
        return self.id

    def model_copy(self, update):
        return replace(self, **update)


def page(*planned, height=297, margin=10):
    return SimpleNamespace(elements=[SimpleNamespace(id=i, frame_mm=f) for i, f in planned],
                           trim_mm=SimpleNamespace(height=height), safe_margin_mm=margin)


def box(y, h=20, x=20, w=100):
    return Frame(x=x, y=y, w=w, h=h)


def test_the_name_of_the_magazine_has_the_most_say_and_a_caption_little():
    assert spacing.authority("masthead") == spacing.MOST
    assert spacing.authority("masthead") > spacing.authority("headline") > spacing.authority("standfirst") > spacing.authority("body_2")
    assert spacing.authority("body") > spacing.authority("caption_hero")
    assert spacing.authority("teaser_one") > spacing.authority("teaser_one_note")
    assert spacing.authority("tip_title_2") > spacing.authority("tip_2")


def test_a_headline_that_grew_into_the_name_moves_away_and_the_name_stays():
    template = page(("masthead", box(20, 40)), ("headline", box(70, 30)))
    drawn = [Text("masthead", box(20, 40)), Text("headline", box(59, 30))]      # its words grew up into the name
    out, crowded = spacing.space(drawn, template)
    assert out[0].frame_mm == box(20, 40) and not crowded
    assert abs(out[1].frame_mm.y - (60 + spacing.NEAR_MM)) < 0.01                # just clear of it, no further


def test_texts_the_designer_set_close_together_stay_as_they_were_set():
    template = page(("headline", box(20, 20)), ("standfirst", box(40.5, 20)))
    drawn = [Text("headline", box(20, 20)), Text("standfirst", box(40.5, 20))]
    out, crowded = spacing.space(drawn, template)
    assert [d.frame_mm for d in out] == [box(20, 20), box(40.5, 20)] and not crowded


def test_side_by_side_texts_are_not_in_each_others_way():
    template = page(("headline", box(20, 20, x=10, w=60)), ("body", box(30, 20, x=80, w=60)))
    drawn = [Text("headline", box(20, 20, x=10, w=60)), Text("body", box(30, 20, x=80, w=60))]
    assert [d.frame_mm for d in spacing.space(drawn, template)[0]] == [d.frame_mm for d in drawn]


def test_where_the_weaker_one_has_no_room_the_stronger_gives_the_rest():
    template = page(("standfirst", box(240, 20)), ("caption_a", box(265, 20)))
    drawn = [Text("standfirst", box(247, 20)), Text("caption_a", box(265, 22))]    # the caption stands on the margin
    out, crowded = spacing.space(drawn, template)
    assert out[1].frame_mm.bottom <= 287 + 0.01 and not crowded
    assert spacing.gap(out[0].frame_mm, out[1].frame_mm) >= spacing.NEAR_MM - 0.01


def test_more_than_a_discreet_step_is_not_taken_and_is_named():
    template = page(("masthead", box(20, 40)), ("headline", box(70, 30)))
    drawn = [Text("masthead", box(20, 40)), Text("headline", box(40, 30))]       # deep inside the name
    out, crowded = spacing.space(drawn, template)
    assert out[1].frame_mm == box(40, 30) and crowded == ["headline"]


def test_words_meant_to_lie_over_each_other_are_left_alone():
    template = page(("masthead", box(20, 40)), ("number", box(30, 20)))
    drawn = [Text("masthead", box(20, 40)), Text("number", box(30, 20), overlaps=["masthead"])]
    out, crowded = spacing.space(drawn, template)
    assert out[1].frame_mm == box(30, 20) and not crowded


def test_a_text_on_a_photograph_stays_on_it():
    template = page(("headline", box(100, 20)), ("caption_a", box(130, 10)))
    photo = SimpleNamespace(type="image", id="hero", frame_mm=Frame(x=0, y=90, w=210, h=52), overlaps=[])
    drawn = [photo, Text("headline", box(100, 20)), Text("caption_a", box(120.5, 21))]   # it reaches the photo's lower edge
    out, crowded = spacing.space(drawn, template)
    assert out[2].frame_mm.bottom <= 142 + 0.01
