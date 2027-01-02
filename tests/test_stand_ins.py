"""Versions of a page that stand in for it: its title on a card instead of on a face, a shorter article where little is known."""
from apps.layouts import registry
from apps.layouts.schema import Content
from apps.magazines import composer, looks


class Drawn:
    def __init__(self, *slots):
        self.over_face = list(slots)


def test_only_these_stand_in():
    own = [i for look in ("birthday", "wedding") for i in looks.own_layouts(look)]
    assert {i for i in own if composer.stand_in(registry.get_template(i))} == {"birthday_toast_v", "wedding_ceremony_v"}


def test_a_title_goes_on_a_card_only_when_it_would_cover_a_face(monkeypatch):
    toast, content = registry.get_template("birthday_toast"), Content(template_id="birthday_toast")
    for over, expected in ((("headline",), "birthday_toast_v"), (("caption_a",), "birthday_toast"), ((), "birthday_toast")):
        monkeypatch.setattr(composer, "resolve", lambda *a, over=over: Drawn(*over))
        assert composer.stood_in(toast, content, None, 4, 0).id == expected


def test_a_long_article_only_where_something_was_told():
    page, content = registry.get_template("wedding_ceremony"), Content(template_id="wedding_ceremony")
    assert composer.stood_in(page, content, None, 4, 0).id == "wedding_ceremony_v"
    assert composer.stood_in(page, content, None, 4, composer.LITTLE_TOLD).id == "wedding_ceremony"
    short = registry.get_template("wedding_ceremony_v")
    assert composer.wordiness(short) < composer.wordiness(page) and {e.slot for e in short.texts} == {e.slot for e in page.texts}


def test_a_page_without_a_version_stays_as_it_is():
    garden = registry.get_template("birthday_garden")
    assert composer.stood_in(garden, Content(template_id="birthday_garden"), None, 4, 0) is garden
