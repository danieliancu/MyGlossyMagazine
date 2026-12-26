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
