"""The Photo Editor: a page with a subject of its own gets the photographs that show it, read from what we already know
about them; no AI is asked."""
import random
from dataclasses import replace

import pytest

from apps.layouts import registry
from apps.magazines import photo_editor
from apps.magazines.composer import Order, Pic, compose

SWEET = "editorial_classic_wedding_frame"


def photos(n, seed=3):
    rng = random.Random(seed)
    return [Pic(f"{i:032x}", 4000, 3000 if i % 3 else 5000, f"p{i:03}.jpg", sha=str(i), taken=i * 9000.0,
                dhash=f"{rng.getrandbits(64):016x}", description="Guests talking on a lawn") for i in range(n)]


def test_a_photograph_shows_a_subject_by_what_is_said_of_it():
    cake = replace(photos(1)[0], description="A three-tier wedding cake with fresh berries")
    words = photo_editor.themes("wedding")[SWEET]
    assert photo_editor.shows(cake, words) and not photo_editor.shows(photos(1)[0], words)
    assert photo_editor.themes("wedding")[f"{SWEET}_v"] == words                 # its version without words: the same subject
    assert photo_editor.shows(photos(1)[0], words, {photos(1)[0].id: "Our cake, baked by Ana"})     # the owner's words count
    assert not photo_editor.shows(cake, ("cakewalk",)) and photo_editor.themes("travel") == {}


@pytest.mark.django_db
def test_the_cake_goes_to_sweet_things_wherever_it_was_taken():
    pages = [36]
    for title in ("Clara & Tom", "Ana & Mihai", "Maria & Dan", "Ioana & Radu", "Elena & Vlad", "Irina & Paul"):
        pics = photos(60)
        pics[2] = replace(pics[2], description="The wedding cake on the dessert table")      # early in the day, far from it
        made = compose(registry.get_design("editorial_classic"), pics, Order(title, "May 2027", pages, look="wedding"))[0]
        sweet = [p for p in made if p.content.template_id in (SWEET, f"{SWEET}_v")]
        if sweet:
            break
    assert sweet, "no magazine was dealt Sweet things"
    assert pics[2].id in {ph.asset_id for p in sweet for ph in p.content.photos.values()}


def test_photos_without_a_time_follow_the_day_and_those_with_one_keep_it():
    from types import SimpleNamespace as N
    from apps.magazines import grouping, photo_editor
    said = {"a": "the first dance under lanterns", "b": "putting on the veil by the mirror", "c": "a quiet corner",
            "d": "the ring exchange at the altar", "e": "the cake is cut"}
    pics = [N(id=k, name=k, taken=None, setting="", description=v, caption="", details=(), tags=()) for k, v in said.items()]
    when = lambda p: photo_editor.moment(p, "wedding")
    assert [p.id for p in grouping.reading_order(pics, when)] == ["b", "c", "d", "e", "a"]      # c stays with the one it came after
    timed = [N(**{**p.__dict__, "taken": t}) for p, t in zip(pics[:2], (200.0, 100.0))]
    assert [p.id for p in grouping.reading_order(timed + pics[3:4], when)] == ["b", "d", "a"]   # the ceremony between, by its moment
    assert [p.id for p in grouping.reading_order(pics)] == list(said)                            # no look, no moments: as before


def test_every_look_says_how_it_is_read_and_a_magazine_without_chronology_starts_with_its_best():
    from types import SimpleNamespace as N
    from apps.magazines import grouping, looks
    assert {looks.reading(s) for s in looks.looks()} <= {"day", "time", "subject"} and all("reading" in p for p in looks.looks().values())
    assert (looks.reading("wedding"), looks.reading("travel"), looks.reading("pets"), looks.reading("")) == ("day", "time", "subject", "time")
    assert all(looks.looks()[s].get("moments") for s in looks.looks() if looks.reading(s) == "day")      # a day has its moments
    pic = lambda k, t, setting, rel: N(id=k, name=k, taken=t, setting=setting, relevance=rel, sharpness=50, width=3000, height=2000)
    pics = [pic("a", 1.0, "park", 4), pic("b", 2.0, "sofa", 9), pic("c", 3.0, "park", 8), pic("d", 4.0, "sofa", 5)]
    assert [p.id for p in grouping.reading_order(pics, reading="subject")] == ["b", "d", "c", "a"]   # the best place first, whenever
    assert [p.id for p in grouping.reading_order(pics, reading="time")] == ["a", "b", "c", "d"]
