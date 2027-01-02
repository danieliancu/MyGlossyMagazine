"""Each collection stands by itself, and everything it names is there: a name that leads nowhere would stop nothing, the page
would only never be chosen again (apps/magazines/links.py)."""
import json
import re
import shutil
from dataclasses import replace

import pytest
from django.conf import settings as site

from apps.layouts import registry
from apps.magazines import composer, links, looks, photo_editor

from .test_photo_editor import photos

OWN = ("wedding", "birthday")
OLD = re.compile("editorial" + "_classic|modern" + "_visual")


@pytest.fixture
def library(settings, tmp_path):
    copy = tmp_path / "library"
    shutil.copytree(settings.TEMPLATE_LIBRARY, copy, ignore=shutil.ignore_patterns("examples", "drafts"))
    settings.TEMPLATE_LIBRARY = copy
    registry._cache.clear()
    yield copy
    registry._cache.clear()


def change(path, how):
    data = json.loads(path.read_text("utf-8"))
    how(data)
    path.write_text(json.dumps(data), "utf-8")
    registry._cache.clear()


@pytest.mark.parametrize("look", sorted(looks.looks()))
def test_every_link_of_a_collection_holds(look):
    assert links.broken(look) == []


def test_every_kind_of_broken_link_is_told(library, monkeypatch):
    page, folder = looks.looks()["birthday"], library / "looks" / "birthday"
    said = lambda: " | ".join(links.broken("birthday"))
    assert not said()
    monkeypatch.setitem(page, "themes", {"birthday_cake": ["cake"]})
    assert "themes names birthday_cake" in said()
    monkeypatch.setitem(page, "themes", {})
    monkeypatch.setitem(page, "accessories", ["wedding_bow.png"])               # another collection's
    assert "wedding_bow.png is not in its art folder" in said()
    monkeypatch.setitem(page, "accessories", [])
    change(folder / "custom_styles.json", lambda d: d["styles"].update(ribbon={"type": "rect"}))
    assert "custom style ribbon is used by no page" in said()
    alone = json.loads((folder / "layouts" / "birthday_plate.json").read_text("utf-8")) | {"id": "birthday_alone"}
    (folder / "layouts" / "birthday_alone.json").write_text(json.dumps(alone), "utf-8")
    registry._cache.clear()
    assert "birthday_alone has no place in the running order" in said()


def test_a_custom_style_is_the_collections_alone(library):
    """Both have a "cover_rule": a change of one's does not reach the other's, and a page takes only its own."""
    ink = lambda name: next(e for e in registry.get_template(name).elements if e.custom == "cover_rule").color
    before = ink("birthday_cover")
    assert before != ink("wedding_cover")
    change(library / "looks/wedding/custom_styles.json", lambda d: d["styles"]["cover_rule"].update(color="#123456"))
    assert ink("wedding_cover") == "#123456" and ink("birthday_cover") == before
    change(library / "looks/birthday/layouts/birthday_garden.json", lambda d: d["elements"][-1].update(custom="badge"))
    with pytest.raises(registry.TemplateError, match="birthday has no custom style badge"):
        registry.templates()


def test_what_a_page_sets_itself_stays_over_its_custom_style():
    raw = {"elements": [{"id": "a", "type": "circle", "custom": "badge", "color": "ink"}, {"id": "b", "type": "circle", "custom": "badge"}]}
    a, b = registry.dressed(raw, "wedding")["elements"]
    assert (a["color"], b["color"]) == ("ink", "accent")


@pytest.mark.parametrize("look", OWN)
def test_a_magazine_is_made_of_its_collections_pages_alone(look):
    own = {json.loads(p.read_text("utf-8"))["id"] for p in (site.TEMPLATE_LIBRARY / "looks" / look / "layouts").glob("*.json")}
    design = composer.for_look(registry.get_design(look), look, strict=True)
    assert {i for p in [*design.front, *sum(design.modules, []), *design.back] for i in p.layouts} <= own


@pytest.mark.django_db
@pytest.mark.parametrize("words,page", [("The wedding cake on the dessert table", "wedding_frame"), ("Exchanging rings at the altar", "wedding_clean")])
def test_the_newsroom_sends_a_photograph_to_the_page_of_its_subject(words, page):
    pics = photos(37)
    pics[5] = replace(pics[5], description=words)
    assert photo_editor.standing("wedding", pics) == {page: 0, f"{page}_v": 0}      # dealt before the others
    row = photo_editor.fits([page], pics, "wedding")[0]
    assert row[5] == 1 and sum(row) == 1


def test_the_old_families_are_named_nowhere():
    for folder, kinds in (("apps", ("*.py",)), ("editorial_templates", ("*.json",)), ("config", ("*.json", "*.py")), ("templates", ("*.html",)), ("static", ("*.js", "*.json"))):
        for kind in kinds:
            for path in (site.BASE_DIR / folder).rglob(kind):
                if "migrations" not in path.parts:
                    assert not OLD.search(path.read_text("utf-8")), path


def test_birthday_shows_every_page_inside_the_magazine(client, db):
    """Inside the magazine shows every inside page Birthday is made of, each as a picture that is there. Only Night without
    words is left out: it is the Night beside it without its story. The covers and the back are not shown there."""
    plan = json.loads((site.BASE_DIR / "tools" / "examples" / "birthday.json").read_text("utf-8"))
    look = json.loads((site.TEMPLATE_LIBRARY / "looks" / "birthday" / "look.json").read_text("utf-8"))
    assert set(look["layouts"]) - {p["template"] for p in [*plan["pages"], *plan["more"]]} == {"birthday_night_v"}
    page = client.get("/magazines/birthday/").content.decode()
    shown = re.findall(r'src="/example/birthday/(\w+)\.jpg\?look=birthday', page.split('id="inside"')[1].split("</section>")[0])
    assert shown == ["02", "03", "04", "05", "toast_card_1", "toast_card_2", "06", "07", "08", "09", "10", "11"]
    assert all(client.get(f"/example/birthday/{name}.jpg?look=birthday").status_code == 200 for name in shown)
