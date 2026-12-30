"""The Layout Designer: only the layouts there are; a page that has to come again comes as far from the last time as the
magazine allows, and looks otherwise (its title in the other colour, shorter and so larger)."""
import re

import pytest

from apps.layouts import registry
from apps.magazines.composer import FIXED, Order, compose

from .test_photo_editor import photos

pytestmark = pytest.mark.django_db


def test_a_page_that_comes_again_is_far_from_the_last_time_and_counted():
    made = compose(registry.get_design("wedding"), photos(60), Order("Clara & Tom", "May 2027", [64], look="wedding"))[0]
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


def _wedding(n, width=2048, height=1365, pages=(12, 16, 20, 24, 28, 32, 36), title="Teo & Carlos"):
    from types import SimpleNamespace

    from apps.layouts.registry import get_design
    from apps.magazines import composer
    pics = [composer.Pic(f"p{i}", width if i % 3 else height, height if i % 3 else width, f"p{i}.jpg") for i in range(n)]
    order = SimpleNamespace(look="wedding", title=title, captions={}, edits={}, pages=list(pages))
    design, sizes = composer.look_design(get_design("wedding"), order, pics)
    rows, shares = composer.plan_size(design, n, sizes)
    own = [n_ for (_, p), n_ in zip(rows, shares) if p.role not in composer.FIXED]
    return sizes, own


def test_the_layout_designer_decides_the_size_once_by_photographs_a_spread_never_squeezing_a_wedding():
    """Teo&Carlos: 37 photographs were squeezed into 12 pages, three spreads of eight: a second step had sized it again."""
    sizes, own = _wedding(37)
    assert sizes == [20] and sum(own) / len(own) >= 3.5 and max(own) <= 6
    assert _wedding(37, 1024, 683)[0] == [16]          # too small to fill a page alone: busier spreads, fewer pages
    assert _wedding(15)[0] == [12]                      # the smallest magazine still takes few photographs
    assert _wedding(38, pages=(40, 48, 64))[0] == [40]  # never thinner than the average, even to avoid a repeat


def test_generous_and_busy_spreads_take_turns():
    from apps.magazines.composer import kind_of
    varied = []
    for n in (27, 37):
        for title in ("Teo & Carlos", "Clara & Tom", "Ana & Dan", "May", "June", "Our day"):       # the title deals the pages
            _, own = _wedding(n, title=title)
            kinds = [kind_of(x) for x in own]
            assert sum(a == b for a, b in zip(kinds, kinds[1:])) <= 1, own      # where the photographs allow, never more
            assert len(set(kinds)) >= 2, own
            varied.append(len(set(kinds)) >= 3)
    assert sum(varied) > len(varied) / 2            # and mostly more than two kinds
