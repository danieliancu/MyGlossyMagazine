"""Magazines > Styles in the admin: every text style, as the pages are drawn with it, only to be seen."""
import json
import shutil

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.layouts import registry, rules
from apps.layouts.schema import RUNNING
from apps.magazines import looks, type_styles
from apps.rendering.text import font_files

ADMIN = {"HTTP_HOST": "admin.localhost"}
LOOKS = [p["slug"] for p in type_styles.collections()]
rows_of = lambda sheet: [r for g in sheet["groups"] for r in g["rows"]]


def test_the_collections_with_a_type_of_their_own_are_listed():
    assert {"wedding", "birthday"} <= set(LOOKS) and all(rules.typography(s) for s in LOOKS)


@pytest.mark.parametrize("look", LOOKS)
def test_every_style_stands_once_and_says_where_it_is_set(look):
    rows = rows_of(type_styles.sheet(look))
    assert len({r["name"] for r in rows}) == len(rows)
    for r in rows:
        assert r["font"] in font_files() and r["low"] <= r["high"]
        assert all(r["from"].get(c) or r["unset"].get(c) for c in type_styles.FIELDS) and (r["colours"] or r["unset"]["colours"]), r["name"]
    names = {r["name"].split(",")[0] for r in rows}
    assert {"Title", "Subtitle", "Text", "Crosshead", "Caption", "Drop cap", "Light text", "Box title", "Name on the cover"} <= names


@pytest.mark.parametrize("look", LOOKS)
def test_the_table_says_what_the_pages_are_drawn_with(look):
    from tests.test_rules import _filled
    rows = rows_of(type_styles.sheet(look))
    of = lambda name: [r for r in rows if r["name"].split(",")[0] == name]
    role = {"title_serif": "Title", "subtitle": "Subtitle", "text_serif": "Text", "caption": "Caption"}
    seen = set()
    for t in type_styles._templates(looks.looks()[look]["design"]):
        if t.kind == "cover":
            continue
        planned = {e.id: e for e in t.texts}
        for e in _filled(t.id, 4, look=look)[1].elements:
            if e.type != "text" or e.slot in RUNNING or e.id not in planned or planned[e.id].custom:
                continue
            name = role.get(rules.role_of(planned[e.id]))
            if not name or name == "Text" and e.font != of("Text")[0]["font"]:      # the second text of a page is a light one
                continue
            size = planned[e.id].size
            row = next(r for r in of(name) if not size or r["name"].endswith(f", {size}"))
            assert e.font == row["font"] and row["low"] - 0.01 <= e.size_pt <= row["high"] + 0.01, (t.id, e.id, e.font, e.size_pt)
            if name == "Text" and e.head:
                head = of("Crosshead")[0]
                assert e.head.font == head["font"] and e.head.color.upper() == head["colours"][0]["hex"]
            seen.add(name)
    assert seen == set(role.values())


def test_every_value_is_where_the_table_says_it_comes_from():
    """The file is opened at the key it names, and the same value stands there."""
    from django.conf import settings

    def value(at):
        path = settings.TEMPLATE_LIBRARY / at["file"]
        if at["file"].endswith(".py") or not at["file"]:
            return None
        if at["who"] == "Layout":
            assert at["file"].split(".json")[0] in registry.templates()
            return None
        found = json.loads(path.read_text("utf-8"))
        for key in at["key"].split("."):
            found = found[int(key)] if isinstance(found, list) else found[key]
        return found
    checked = 0
    for sheet in [type_styles.general(), *map(type_styles.sheet, LOOKS)]:
        for r in rows_of(sheet):
            shown = {"font": r["font"], "size": [r["low"], r["high"]], "tracking": r["tracking"], "upper": r["upper"], "leading": r["leading"]}
            for column, places in r["from"].items():
                found = [value(at) for at in places]
                if column in r["unset"] or len(places) != 1 or found[0] is None or (r["name"], column) == ("Crosshead", "leading"):     # several: reckoned from them
                    continue
                said = found[0] if not isinstance(found[0], float) else round(found[0], 2) if column == "leading" else found[0]
                said = [said, said] if column == "size" and not isinstance(said, list) else said
                if column == "font" and said not in font_files():
                    said = next(f for f in font_files() if f.startswith(said))
                assert said == shown[column], (r["name"], column, places, said, shown[column])
                checked += 1
            for c in r["colours"]:
                if (said := value(c["at"])) is not None:
                    assert said.upper() == c["hex"] or c["at"]["file"].endswith("custom_styles.json"), (r["name"], c)
                    checked += 1
    assert checked > 200


def test_what_every_page_has_is_as_drawn_too():
    from tests.test_rules import _filled
    page = {e.slot: e for e in _filled("wedding_aisle", 9)[1].elements if e.type == "text"}
    rows = {r["name"]: r for r in rows_of(type_styles.general())}
    for slot, name in (("running_head", "Page head"), ("folio_left", "Page number")):
        assert (page[slot].font, page[slot].size_pt) == (rows[name]["font"], rows[name]["high"])
    assert rows["Text"]["font"] == rules.rules().faces.text_serif and rows["Edition line"]["font"] == registry.EDITION["font"]


def test_the_rules_are_drawn_beside_their_table():
    """Every line of the table has its number in the drawing, and the drawing's measures are those of rules.json."""
    sheet, r = type_styles.general(), rules.rules()
    assert sorted(s["n"] for s in sheet["scheme"] if s["kind"] == "mark") == list(range(1, len(sheet["facts"]) + 1))
    said = [s["words"] for s in sheet["scheme"] if s["cls"] == "said"]
    assert said.count(f"{r.column_width:.1f} mm") == r.columns.count and {f"{r.trim_mm.width:g} mm", f"{r.trim_mm.height:g} mm", f"{r.type_area.top_mm:g} mm"} <= set(said)


def test_a_value_changed_in_its_file_shows_at_once(settings, tmp_path):
    library = tmp_path / "library"
    shutil.copytree(settings.TEMPLATE_LIBRARY, library, ignore=shutil.ignore_patterns("examples", "drafts"))
    path = library / "looks/birthday/typography.json"
    raw = json.loads(path.read_text("utf-8"))
    raw["subtitle"] |= {"font": "Spectral-Italic", "tracking": 0.03}
    path.write_text(json.dumps(raw), "utf-8")
    settings.TEMPLATE_LIBRARY = library
    registry._cache.clear(), rules._cache.clear()
    try:
        row = next(r for r in rows_of(type_styles.sheet("birthday")) if r["name"] == "Subtitle")
        assert (row["family"], row["weight"], row["tracking"]) == ("Spectral", "Italic", 0.03)
    finally:
        registry._cache.clear(), rules._cache.clear()


def test_every_font_of_the_application_is_in_the_list():
    found = type_styles.families()
    assert {f["id"] for row in found if row["print"] for f in row["faces"]} == set(font_files())
    assert [row["name"] for row in found if not row["print"]] == ["Cormorant Garamond"]
    assert all(row["kind"] != "Other" for row in found)


@pytest.mark.django_db
def test_the_page_is_only_shown_and_only_to_the_staff(client):
    address = "/magazines/issue/styles/"
    assert client.get(address, **ADMIN).status_code == 302
    client.force_login(User.objects.create_user("helper", password="x", is_staff=True))
    assert client.get(address, **ADMIN).status_code == 403
    boss = Client()
    boss.force_login(User.objects.create_superuser("owner", password="x"))
    for query in ("", *(f"?of={look}" for look in LOOKS)):
        page = boss.get(address + query, **ADMIN)
        words = page.content.decode()
        assert page.status_code == 200 and "<form" not in words.split('class="mgd ts"')[1].split("ts-families")[0]
    assert words.count('class="ts-folds shut"') == words.count('class="ts-fold"') == words.count('class="ts-row"') > 0      # every table is shut at first
    assert boss.post(address, **ADMIN).status_code == 405 and boss.get(address + "?of=travel", **ADMIN).status_code == 302
    picture = boss.get(f"{address}wedding/page.png", **ADMIN)
    assert picture["Content-Type"] == "image/png" and boss.get(f"{address}travel/page.png", **ADMIN).status_code == 404
