"""Changing a photo from the tools beside it: turned a quarter clockwise, mirrored, put back as we placed it."""
import pytest
from PIL import Image

from apps.rendering.images import effective_ppi, orient, oriented, turned_point
from apps.layouts.schema import Frame

from .test_acceptance import errors, switch, unit_of


def test_a_photo_is_turned_before_it_is_cropped():
    image = Image.new("RGB", (40, 20), "white")
    image.putpixel((0, 0), (255, 0, 0))                                 # red at the top left
    assert oriented(40, 20, 90) == (20, 40) and oriented(40, 20, 180) == (40, 20)
    turned = orient(image, 90)
    assert turned.size == (20, 40) and turned.getpixel((19, 0)) == (255, 0, 0)       # a quarter clockwise: top right
    assert orient(image, 90, mirror=True).getpixel((0, 0)) == (255, 0, 0)            # then mirrored: top left again
    assert turned_point(0, 0, 90) == (1, 0) and turned_point(0, 0, 90, True) == (0, 0)
    frame = Frame(x=0, y=0, w=25.4, h=25.4)                             # one inch: the shorter side decides
    assert effective_ppi(*oriented(3000, 2000, 90), frame) == pytest.approx(2000)


def test_turn_and_mirror_are_saved_drawn_kept_and_reset(client, issue):
    unit, url = unit_of(issue, "story"), f"/magazine/{issue.pk}"
    reply = client.post(f"{url}/photo/{unit.pk}/", {"slot": "hero", "x": ".5", "y": ".5", "zoom": "1", "turn": "90", "mirror": "1"})
    assert reply.status_code == 200
    unit = unit_of(issue, "story")
    hero = next(e for e in unit.instance["elements"] if e["id"] == "hero")
    assert (hero["turn"], hero["mirror"]) == (90, True) and errors(issue) == []
    asset = unit.content["photos"]["hero"]["asset_id"]
    issue.refresh_from_db()
    assert issue.edits["photos"][asset]["turn"] == 90 and issue.edits["photos"][asset]["mirror"] is True
    page = client.get(f"{url}/").content.decode()
    assert 'data-rotation="90" data-mirror="1"' in page and 'class="tweak"' in page and "photo-words" not in page
    switch(client, issue)                                                       # it follows the photo when composed again
    placed = [p for u in issue.units.all() for p in u.content["photos"].values() if p["asset_id"] == asset]
    assert placed and placed[0]["turn"] == 90 and placed[0]["mirror"] is True

    unit = next(u for u in issue.units.all() for p in u.content["photos"].values() if p["asset_id"] == asset)
    slot = next(s for s, p in unit.content["photos"].items() if p["asset_id"] == asset)
    assert client.post(f"{url}/photo/{unit.pk}/", {"slot": slot, "reset": "1"}).status_code == 200
    unit.refresh_from_db()
    back = unit.content["photos"][slot]
    assert (back.get("crop"), back.get("zoom", 1), back.get("turn", 0), back.get("mirror", False)) == (None, 1, 0, False)
    issue.refresh_from_db()
    assert not {"crop", "turn", "mirror"} & set(issue.edits["photos"].get(asset, {}))


@pytest.mark.parametrize("turn", ["45", "-90", "x"])
def test_a_turn_that_is_not_a_quarter_is_refused(client, issue, turn):
    unit = unit_of(issue, "story")
    assert client.post(f"/magazine/{issue.pk}/photo/{unit.pk}/", {"slot": "hero", "x": ".5", "y": ".5", "zoom": "1", "turn": turn}).status_code == 422


def test_print_resolution_is_250_recommended_and_soft_below_150(settings):
    from django.conf import settings as live
    assert (live.PPI_TARGET, live.PPI_SERIOUS) == (250, 150)
