"""The Layout Designer: only the layouts there are; a page that has to come again comes as far from the last time as the
magazine allows, and looks otherwise (its title in the other colour, shorter and so larger)."""
import re

import pytest

from apps.layouts import registry
from apps.magazines.composer import FIXED, Order, compose

from .test_photo_editor import photos

pytestmark = pytest.mark.django_db


def test_a_page_that_comes_again_is_far_from_the_last_time_and_counted():
    made = compose(registry.get_design("editorial_classic"), photos(60), Order("Clara & Tom", "May 2027", [64], look="wedding"))[0]
    inside = [p for p in made if p.content.role not in FIXED]
    seen = {}
    for i, page in enumerate(inside):
        base = page.content.template_id.removesuffix("_v")
        assert page.content.variation == len(seen.get(base, []))         # how many times it came before
        seen.setdefault(base, []).append(i)
    twice = {b: at for b, at in seen.items() if len(at) > 1}
    assert twice, "the magazine has more pages than layouts"
    order = [re.sub(r"_v$", "", p.content.template_id) for p in inside]
    side_by_side = sum(a == b for a, b in zip(order, order[1:]))
    assert not any(a == b == c for a, b, c in zip(order, order[1:], order[2:]))      # never three times in a row
    # side by side only where the number of photographs leaves one layout: rarely
    assert side_by_side <= len(order) // 8, order
