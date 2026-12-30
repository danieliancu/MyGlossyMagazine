"""A magazine that is paid keeps its look, an older one still opens after its layouts got other names, and a version with a
broken collection does not start."""
import json
import shutil
from pathlib import Path

import pytest

from apps.layouts import registry
from apps.magazines import checks, services
from apps.magazines.models import Issue

RELEASED = [n for n in (Path(__file__).parent / "released_layouts.txt").read_text("utf-8").splitlines() if n and not n.startswith("#")]


# --- after payment ---------------------------------------------------------------

@pytest.fixture
def redrawn(monkeypatch):
    """The drawing code is changed after the magazine was made: every page would come out a little different."""
    real = services.resolve

    def other(*args, **kwargs):
        made = real(*args, **kwargs)
        for e in made.elements:
            e.frame_mm = e.frame_mm.model_copy(update={"y": e.frame_mm.y + 0.5})
        return made
    return lambda: monkeypatch.setattr(services, "resolve", other)


def looks_of(issue):
    return {u.first_page: u.instance for u in issue.units.all()}


def changed(before, issue):
    return {page for page, instance in looks_of(issue).items() if instance != before[page]}


def paid(issue):
    Issue.objects.filter(pk=issue.pk).update(access=Issue.UNLOCKED)
    issue.refresh_from_db()
    return issue


def words_only(issue):
    """A page whose words no other page repeats (the contents may show a standfirst)."""
    return next(u for u in issue.units.all() if "body" in registry.get_template(u.content["template_id"]).text_slots and u.first_page > 3)


@pytest.mark.django_db
def test_once_paid_a_change_reaches_only_its_own_page(client, issue, redrawn):
    paid(issue)
    before, unit = looks_of(issue), words_only(issue)
    redrawn()
    assert client.get(f"/magazine/{issue.pk}/").status_code == 200
    assert changed(before, issue) == set()                     # opening it changes nothing
    services.set_text(issue, unit, "body", "Only here")
    assert changed(before, issue) == {unit.first_page}
    services.set_text(issue, unit, "body", "Only here, twice")
    assert changed(before, issue) == {unit.first_page}
    services.undo(issue)
    services.undo(issue)
    assert changed(before, issue) == set()


@pytest.mark.django_db
def test_once_paid_a_new_title_still_reaches_every_page_that_shows_it(issue, redrawn):
    paid(issue)
    redrawn()
    before = looks_of(issue)
    cover = issue.units.get(first_page=1)
    services.set_text(issue, cover, "masthead", "Another name")
    shows = {u.first_page for u in issue.units.all() if "another name" in json.dumps(u.instance).lower()}
    assert 1 in shows and changed(before, issue) >= shows


@pytest.mark.django_db
def test_once_paid_printing_leaves_the_pages_without_blind_text_as_they_are(issue, redrawn):
    paid(issue)
    before = looks_of(issue)
    redrawn()
    units = list(issue.units.all())
    blind = {u.first_page for u in units if any(not u.content["texts"].get(s) and s not in u.content["edited"] for s in u.content["placeholder"])}
    services.without_placeholders(issue, units)
    now = {u.first_page for u in units if u.instance != before[u.first_page]}
    assert blind and now <= blind | {u.first_page for u in units if "contents" in u.content["template_id"]} and len(now) < len(units)


@pytest.mark.django_db
def test_before_paying_a_magazine_follows_the_drawing_code(issue, redrawn):
    before = looks_of(issue)
    redrawn()
    services.set_text(issue, words_only(issue), "body", "Here")
    assert changed(before, issue) == set(before)


# --- names -----------------------------------------------------------------------

def test_no_layout_that_magazines_are_made_with_is_lost():
    lost = [n for n in RELEASED if registry.renamed().get(n, n) not in registry.templates()]
    assert not lost, "name what takes their place in editorial_templates/renamed.json"
    new = {p.stem for p in (registry.home("wedding") / "layouts").glob("*.json")} - set(RELEASED)
    assert not new, "add them to tests/released_layouts.txt"


@pytest.fixture
def library(settings, tmp_path):
    copy = tmp_path / "library"
    shutil.copytree(settings.TEMPLATE_LIBRARY, copy, ignore=shutil.ignore_patterns("examples", "drafts"))
    settings.TEMPLATE_LIBRARY = copy
    registry._cache.clear()
    yield copy
    registry._cache.clear()


def test_a_former_name_leads_to_the_layout_that_took_its_place(library):
    with pytest.raises(registry.TemplateError):
        registry.get_template("wedding_walk")
    (library / "renamed.json").write_text(json.dumps({"wedding_walk": "wedding_aisle"}), "utf-8")
    assert registry.get_template("wedding_walk").id == "wedding_aisle"
    assert not errors()
    (library / "renamed.json").write_text(json.dumps({"wedding_walk": "wedding_nowhere"}), "utf-8")
    assert any("wedding_nowhere" in e.msg for e in errors())


# --- at start -------------------------------------------------------------------

def errors():
    registry._cache.clear()
    return [e for e in checks.layouts_follow_the_rules(None) if e.is_serious()]


def test_a_broken_collection_does_not_start(library):
    wedding = library / "looks" / "wedding"
    assert not errors()
    for name, words in (("custom_styles.json", "{"), ("custom_styles.json", '{"styles": {}}'), ("design.json", "[]"), ("typography.json", "{"),
                        ("layouts/wedding_aisle.json", "{"), ("layouts/wedding_aisle.json", None), ("custom_styles.json", None), ("look.json", "{")):
        kept = (wedding / name).read_bytes()
        (wedding / name).unlink() if words is None else (wedding / name).write_text(words, "utf-8")
        assert errors(), (name, words)
        (wedding / name).write_bytes(kept)
    assert not errors()
