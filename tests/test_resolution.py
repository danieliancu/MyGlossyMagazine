"""Photographs are arranged so that they print at PPI_SERIOUS or above, as far as the photographs allow."""
import random
import uuid

import numpy as np
import pytest
from django.conf import settings as django_settings

from apps.layouts import registry
from apps.layouts.resolver import Setting, resolve
from apps.layouts.schema import Anchor
from apps.magazines import composer, state
from apps.magazines.composer import Order, Pic, compose, settle, share_again, too_soft
from apps.magazines.products import catalogue
from apps.rendering.images import crop_box, cropped_jpeg, effective_ppi

pytestmark = pytest.mark.django_db
DESIGNS = ["editorial_classic", "modern_visual"]
# Sizes chosen for a serious limit of 200 pixels per inch, scaled with the limit, so that each stays on its side of it
_SCALE = django_settings.PPI_SERIOUS / 200
LARGE, UPRIGHT, SMALL, TINY = [tuple(round(v * _SCALE) for v in size) for size in ((4000, 3000), (3000, 4000), (1300, 1000), (450, 420))]


def name_of(i):
    return str(uuid.UUID(int=i))


def pics(*sizes):
    rng = random.Random(3)
    return [Pic(name_of(i), w, h, f"p{i:03}.jpg", sha=str(i), taken=i * 9000.0, dhash=f"{rng.getrandbits(64):016x}") for i, (w, h) in enumerate(sizes)]


def made(design, photos, product="standard", **order):
    pages = next(p.pages for p in catalogue().products if p.id == product)
    return compose(registry.get_design(design), photos, Order("Summer", "May 2026", pages, **order))[0]


def printed(pages, photos):
    """[(page role, slot, photo, PPI)] as they are drawn, with the bleed and the crop."""
    by_id = {p.id: p for p in photos}
    setting = Setting(style_id="",
                      facts={p.id: p.facts for p in photos})
    rows = []
    for page in pages:
        setting.style_id = page.design
        for e in resolve(page.content, setting, page.first_page).elements:
            if e.type == "image" and e.asset_id:
                p = by_id[e.asset_id]
                rows.append((page.content.role, e.slot, p.id, effective_ppi(p.width, p.height, e.frame_mm, (e.crop.x, e.crop.y), e.zoom, e.fit)))
    return rows


def rows_of(design, photos, **more):
    pages = made(design, photos, **more)
    for page in pages:
        page.design = design
    return printed(pages, photos)


def soft(rows):
    return [r for r in rows if r[3] < django_settings.PPI_SERIOUS]


@pytest.mark.parametrize("design", DESIGNS)
@pytest.mark.parametrize("sizes", [[LARGE] * 4 + [UPRIGHT] * 6 + [SMALL] * 6, [UPRIGHT, SMALL, LARGE] * 5])
def test_small_photographs_never_take_the_large_places(design, sizes):
    photos = pics(*sizes)
    rows = rows_of(design, photos)
    assert soft(rows) == [] and len({r[2] for r in rows}) == len(rows)
    assert next(r for r in rows if r[0] == "cover")[3] >= django_settings.PPI_SERIOUS


@pytest.mark.parametrize("design", DESIGNS)
def test_with_only_small_photographs_there_is_still_a_magazine(design):
    rows = rows_of(design, pics(*[TINY] * 14))
    assert len(rows) >= 7 and soft(rows)


@pytest.mark.parametrize("design", DESIGNS)
def test_what_the_user_chose_stays_where_it_is_and_the_others_still_fit(design):
    photos = pics(*[SMALL] * 5 + [LARGE] * 6 + [UPRIGHT] * 5)
    rows = rows_of(design, photos, cover=name_of(1))
    assert rows[0][2] == name_of(1) and [r[0] for r in soft(rows)] == ["cover"]
    role, slot, *_ = next(r for r in rows if r[0].endswith("opener"))
    edits = state.pin({}, design, role, slot, name_of(2))
    edits["photos"][name_of(7)] = {"crop": {"x": 0.1, "y": 0.9}, "zoom": 1.1}
    pages = made(design, photos, edits=edits)
    rows = rows_of(design, photos, edits=edits)
    assert [(r[0], r[2]) for r in soft(rows)] == [(role, name_of(2))]
    placed = next(p for page in pages for p in page.content.photos.values() if p.asset_id == name_of(7))
    assert placed.crop == Anchor(x=0.1, y=0.9) and placed.zoom == 1.1


@pytest.mark.parametrize("design", DESIGNS)
def test_sharing_out_again_never_moves_what_was_placed_by_hand(design):
    """Photographs that do not fit into the usual numbers, and a small one that the user put on a page."""
    photos = pics(*[LARGE] * 4 + [UPRIGHT] * 6 + [SMALL] * 6)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(composer, "share_again", lambda positions, shares, misses, held: shares)
        usual = rows_of(design, photos)
    assert not soft(rows_of(design, photos))        # shared again, or right at once now that the pages take turns (share_out)
    for role, slot, *_ in [r for r in usual if r[0] != "cover"]:
        edits = state.pin({}, design, role, slot, name_of(12))
        assert (role, slot, name_of(12)) in [r[:3] for r in rows_of(design, photos, edits=edits)]


def test_a_file_called_cover_is_the_cover_whatever_its_size():
    photos = pics(*[LARGE] * 10 + [SMALL])
    photos[-1] = composer.Pic(**{**photos[-1].__dict__, "name": "cover.jpg"})
    assert rows_of(DESIGNS[0], photos)[0][2] == photos[-1].id


def test_the_frame_is_counted_with_its_bleed():
    e = registry.get_template("editorial_classic_plate").images[0]
    exact = round(django_settings.PPI_SERIOUS * 210 / 25.4) + 3                      # enough for the trimmed page, not for what is printed
    assert effective_ppi(exact, exact * 2, e.frame_mm) >= django_settings.PPI_SERIOUS and too_soft(Pic("a", exact, exact * 2, "a"), e, 3)
    assert not too_soft(Pic("a", *UPRIGHT, "a"), e, 3) and too_soft(Pic("a", *UPRIGHT, "a"), e, 3, zoom=2)


def test_a_way_that_moves_three_photographs_is_found():
    soft_ = np.array([[1, 0, 1], [1, 1, 0], [0, 1, 1]], dtype=bool)        # only the round 0 -> 1 -> 2 -> 0 is sharp
    assert list(settle(composer.SOFT * soft_, soft_, np.arange(3))) == [1, 2, 0]
    rng = np.random.default_rng(1)
    for _ in range(60):
        n = 12
        soft_ = rng.random((n, n)) < 0.75
        way = rng.permutation(n)
        soft_[np.arange(n), way] = False                                    # so there is at least one
        found = settle(rng.random((n, n)) + composer.SOFT * soft_, soft_, np.arange(n))
        assert sorted(found) == list(range(n)) and not soft_[np.arange(n), found].any()
    fixed = settle(composer.SOFT * soft_, soft_, np.arange(n), {3})
    assert fixed[3] == 3


def test_photographs_are_shared_out_again_only_when_that_helps():
    positions = registry.get_design(DESIGNS[0]).modules[1]
    first = [p.photos for p in positions]
    assert share_again(positions, first, lambda shares: (0, set())) == first
    assert share_again(positions, first, lambda shares: (3, {0})) == first              # nothing helps: as the designer prefers
    other = share_again(positions, first, lambda shares: (int(shares[0] == first[0]), {0}))
    assert other[0] != first[0] and sum(other) == sum(first) and all(n in composer.counts(p) for p, n in zip(positions, other))


@pytest.mark.parametrize("turned", [False, True])
def test_preview_and_print_show_the_same_part_of_the_photograph(settings, turned):
    """A rotated photograph, much enlarged, over both pages: the small copy and the original are cropped alike."""
    from PIL import Image

    from apps.library import importer
    from apps.library.models import Photo
    from apps.rendering.images import LibrarySource, load_assets

    from .conftest import make_image

    exif = Image.Exif()
    exif[0x0112] = 6 if turned else 1
    make_image(settings.IMPORT_ROOT / "a.jpg", (3600, 2400), 4, exif=exif, quality=95)
    importer.scan()
    photo = Photo.objects.get()
    assert (photo.width, photo.height) == ((2400, 3600) if turned else (3600, 2400))
    asset = load_assets([str(photo.pk)])[str(photo.pk)]
    template = registry.get_template("editorial_classic_pano_1")
    content = composer.Content(template_id=template.id, role="pano", photos={"a": composer.PhotoPlacement(asset_id=asset.id, crop=Anchor(x=0.3, y=0.7), zoom=2.5)})
    drawn = next(e for e in resolve(content, Setting(style_id="editorial_classic"), 2).elements if e.type == "image")
    assert drawn.frame_mm.w > 420
    boxes, looks = [], []
    for profile in ("proxy", "source"):
        image = LibrarySource(profile).open(asset)
        box = crop_box(image.width, image.height, drawn.frame_mm.w / drawn.frame_mm.h, drawn.crop.x, drawn.crop.y, drawn.zoom)
        boxes.append([v / s for v, s in zip(box, image.size * 2)])
        looks.append(np.asarray(Image.open(cropped_jpeg(image, drawn)).convert("L").resize((60, 40)), dtype=float))
    assert np.allclose(*boxes, atol=0.001) and np.abs(looks[0] - looks[1]).mean() < 3
