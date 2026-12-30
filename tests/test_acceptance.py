"""The acceptance scenarios, through the same requests the browser makes. The simulated provider counts every paid call."""
import io
import json
import re
import shutil
import socket
import threading
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import Client
from django.utils import timezone
from PIL import Image
from pypdf import PdfReader

from apps.access import budget
from apps.access.models import AICost, Payment
from apps.analysis import writer
from apps.analysis.models import PhotoAnalysis
from apps.analysis.photos import analyse, picture
from apps.analysis.providers import ProviderError, Reply, SimulatedProvider
from apps.analysis.schema import PhotoReport
from apps.jobs.models import Job
from apps.layouts import registry
from apps.library.expiry import purge
from apps.library.models import Photo
from apps.library.uploads import UploadError, receive
from apps.magazines import services
from apps.magazines.models import Issue
from apps.magazines.products import catalogue
from apps.magazines.story import STOPPED

from .conftest import make_image, work
from .test_magazine import errors, unit_of, used

pytestmark = pytest.mark.django_db


def paid(kind="PhotoReport"):
    return SimulatedProvider.calls.count(kind)


def tiny(seed, size=(900, 700)):
    """A small distinct picture as bytes."""
    import numpy as np

    rng = np.random.default_rng(seed)
    image = Image.fromarray(rng.integers(0, 255, (7, 9, 3), dtype=np.uint8)).resize(size, Image.Resampling.BICUBIC)
    grain = Image.fromarray(rng.integers(0, 60, (size[1] // 4, size[0] // 4), dtype=np.uint8)).resize(size)
    image = Image.blend(image, Image.merge("RGB", [grain] * 3), 0.2)          # sharp enough to be wanted
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=85)
    return buffer.getvalue()


def send(client, issue_id, data, name="photo.jpg", **more):
    return client.post(f"/magazine/{issue_id}/upload/", {"photo": SimpleUploadedFile(name, data, "image/jpeg")} | more)


def start(client, design="", **more):
    from apps.magazines import looks
    if not design:                       # a collection with pages of its own is its own design
        design = looks.looks()[more["look"]]["design"] if looks.own_layouts(more.get("look", "")) else "starter_classic"
    reply = client.post("/new/create/", {"title": "Summer", "design": design, "product": "standard"} | more)
    assert reply.status_code == 201, reply.content
    return reply.json()["id"]


def tell_story(client, issue):
    client.post(f"/magazine/{issue.pk}/story/")
    (job,) = work()
    assert job.status == "done", job.error
    issue.refresh_from_db()


def make(client, count=14, seed=0, **more):
    pk = start(client, **more)
    for i in range(count):
        assert send(client, pk, tiny(seed + i), f"p{i:02d}.jpg").status_code == 201
    client.post(f"/magazine/{pk}/build/")
    (job,) = work()
    assert job.status == "done", job.error
    return Issue.objects.get(pk=pk)


def switch(client, issue, **fields):
    client.post(f"/magazine/{issue.pk}/build/", fields)
    jobs = work()
    assert jobs[-1].status == "done", jobs[-1].error
    issue.refresh_from_db()
    assert issue.problem == ""


def buy(client, issue, product="premium"):
    user, _ = User.objects.get_or_create(username="a@example.com")
    if "_auth_user_id" not in client.session:
        client.post("/sign-up/", {"email": f"{issue.pk}@example.com", "password": "correct-horse-9"})
    Issue.objects.filter(pk=issue.pk).update(product=product)
    client.post(f"/magazine/{issue.pk}/unlock/", {"action": "start", "product": "pdf", "country": "GB"})
    issue.refresh_from_db()
    assert issue.access == "checkout_pending"
    client.post(f"/magazine/{issue.pk}/unlock/", {"action": "pay", "agree": "1"})
    work()
    issue.refresh_from_db()


# 1. a magazine from a folder ------------------------------------------------------

def test_1_folder_to_magazine(issue):
    assert issue.page_count == 12 and errors(issue) == []
    assert paid() == 16 and paid("Story") == 0                      # looked at once, and nothing written unasked


# 2. both templates from one analysis --------------------------------------------------

def test_2_changing_the_template_never_analyses_again(client, issue):
    photos, texts = paid(), paid("Story")
    before = list(issue.analyses.values("sha256", "data", "finished_at"))
    for design in ("starter_modern", "starter_classic", "starter_modern"):
        switch(client, issue, design=design)
        assert issue.style_id == design and errors(issue) == []
        assert all(u.content["template_id"].startswith(design) for u in issue.units.all())
    assert (paid(), paid("Story")) == (photos, texts) == (16, 0)
    assert list(issue.analyses.values("sha256", "data", "finished_at")) == before


def test_2_moving_photos_and_editing_words_never_calls_the_ai(client, issue):
    calls = len(SimulatedProvider.calls)
    unit = unit_of(issue, "story")
    client.post(f"/magazine/{issue.pk}/text/{unit.pk}/", {"slot": "headline", "value": "Mine"})
    client.post(f"/magazine/{issue.pk}/photo/{unit.pk}/", {"slot": "hero", "x": ".5", "y": ".5", "zoom": "1.2"})
    assert len(SimulatedProvider.calls) == calls


# 3. new photographs --------------------------------------------------------------------

def test_3_only_new_photographs_are_analysed(client):
    issue = make(client, 9)
    assert paid() == 9
    for i in range(3):
        send(client, issue.pk, tiny(100 + i))
    send(client, issue.pk, tiny(0), "again.jpg")                    # already there under another name
    switch(client, issue)
    assert paid() == 12 and len(used(issue)) == 12


def test_3_a_replaced_file_in_a_folder_is_new_but_a_renamed_one_is_not(issue, settings):
    folder = settings.IMPORT_ROOT / "Țărm"
    (folder / "img_02.jpg").rename(folder / "renamed.jpg")
    work()
    assert paid() == 16
    make_image(folder / "img_03.jpg", seed=77)
    work()
    assert paid() == 17


def test_3_a_new_model_does_not_analyse_again_but_a_new_version_does(issue, settings, monkeypatch):
    settings.AI = settings.AI | {"model": "another-model"}
    analyse(issue, services.admitted_photos(issue))
    assert paid() == 16
    monkeypatch.setattr("apps.analysis.photos.VERSION", 2)
    analyse(issue, services.admitted_photos(issue))
    assert paid() == 32


# 4. changes inside the design -------------------------------------------------------------

def test_4_editing_cropping_and_replacing_keep_the_design(client, issue):
    unit = unit_of(issue, "story")
    frames = [(e["id"], e["frame_mm"]) for e in unit.instance["elements"] if e["type"] == "image"]
    reply = client.post(f"/magazine/{issue.pk}/photo/{unit.pk}/", {"slot": "hero", "x": "0.6", "y": "0.4", "zoom": "1.5"})
    assert reply.status_code == 200
    unit.refresh_from_db()
    hero = next(e for e in unit.instance["elements"] if e["id"] == "hero")
    assert (hero["crop"], hero["zoom"]) == ({"x": 0.6, "y": 0.4}, 1.5)
    assert [(e["id"], e["frame_mm"]) for e in unit.instance["elements"] if e["type"] == "image"] == frames

    other = unit_of(issue, "plate").content["photos"]["hero"]["asset_id"]
    mine = unit.content["photos"]["hero"]["asset_id"]
    client.post(f"/magazine/{issue.pk}/photo/{unit.pk}/", {"slot": "hero", "asset": other})
    assert unit_of(issue, "story").content["photos"]["hero"]["asset_id"] == other
    assert unit_of(issue, "plate").content["photos"]["hero"]["asset_id"] == mine       # they change places
    assert len(used(issue)) == len(set(used(issue))) and errors(issue) == []
    switch(client, issue)                                                                # and it survives composing again
    assert unit_of(issue, "story").content["photos"]["hero"]["asset_id"] == other


def test_4_running_text_is_written_in_paragraphs_and_subheadings(client, issue):
    """The text box offers subheadings for running text only, and saves them as the magazine reads them."""
    import re

    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    spots = re.findall(r'<button type="button" class="spot words[^>]*>', page)
    heads = {re.search(r'data-slot="([^"]+)"', s).group(1): re.search(r'data-heads="([^"]+)"', s).group(1) for s in spots if 'data-heads=' in s}
    assert "body" in heads and "headline" not in heads
    assert set(heads.values()) <= {"1", "upper"}             # "upper": the page sets its subheadings in capitals, and so does the editor
    assert 'id="rich"' in page and 'data-kind="h"' in page
    unit = unit_of(issue, "story")
    value = "We met in May.\n## The day\nIt rained, and we did not mind."
    assert client.post(f"/magazine/{issue.pk}/text/{unit.pk}/", {"slot": "body", "value": value}).status_code == 200
    assert unit_of(issue, "story").content["texts"]["body"] == value
    client.post(f"/magazine/{issue.pk}/undo/")


def test_4_a_photo_from_the_device_takes_the_place_of_another(client, issue):
    unit, url = unit_of(issue, "story"), f"/magazine/{issue.pk}"
    old, pages = unit.content["photos"]["hero"]["asset_id"], issue.units.count()
    before = client.get(f"{url}/photos/").json()
    new = send(client, issue.pk, tiny(4321)).json()["id"]
    after = client.get(f"{url}/photos/").json()
    assert (after["admitted"], after["room"]) == (before["admitted"] + 1, before["room"] - 1)
    assert client.post(f"{url}/photo/{unit.pk}/", {"slot": "hero", "asset": new}).status_code == 200
    assert unit_of(issue, "story").content["photos"]["hero"]["asset_id"] == new and issue.units.count() == pages and errors(issue) == []
    free = {p["id"]: p["used"] for p in client.get(f"{url}/photos/").json()["photos"]}
    assert free[new] and not free[old]                      # the old one stays at hand
    client.post(f"{url}/undo/")
    assert unit_of(issue, "story").content["photos"]["hero"]["asset_id"] == old


@pytest.mark.parametrize("fields", [{"x": "2", "y": "0", "zoom": "1"}, {"x": "nan", "y": "0", "zoom": "1"}, {"x": ".5", "y": ".5", "zoom": "9"},
                                    {"asset": "nonsense"}, {}])
def test_4_impossible_positions_are_refused(client, issue, fields):
    unit = unit_of(issue, "story")
    assert client.post(f"/magazine/{issue.pk}/photo/{unit.pk}/", {"slot": "hero"} | fields).status_code == 422


def test_4_changes_travel_between_templates_and_come_back(client, issue):
    story = unit_of(issue, "story")
    url = f"/magazine/{issue.pk}"
    # a place for words that only Classic has (the title of the magazine and the page numbers are the same in both)
    modern = {s for i in registry.templates() if i.startswith("starter_modern_") for s in registry.get_template(i).text_slots}
    own, slot = next((u, s) for u in issue.units.all() if u.content["role"] != "cover"
                     for s in sorted(registry.get_template(u.content["template_id"]).text_slots)
                     if s not in modern and not s.startswith("caption_"))
    client.post(f"{url}/text/{story.pk}/", {"slot": "headline", "value": "Our own words"})
    client.post(f"{url}/text/{own.pk}/", {"slot": slot, "value": "Only in Classic"})
    asset = story.content["photos"]["hero"]["asset_id"]
    client.post(f"{url}/photo/{story.pk}/", {"slot": "hero", "x": "0.55", "y": "0.45", "zoom": "1.3"})
    switch(client, issue, design="starter_modern")
    everywhere = [t for u in issue.units.all() for t in u.content["texts"].values()]
    assert everywhere.count("Our own words") == 1 and "Only in Classic" not in everywhere
    placed = [p for u in issue.units.all() for p in u.content["photos"].values() if p["asset_id"] == asset]
    assert placed[0]["zoom"] == 1.3
    switch(client, issue, design="starter_classic")
    texts, kept = unit_of(issue, "story").content["texts"], unit_of(issue, own.content["role"]).content["texts"]
    assert (texts["headline"], kept[slot]) == ("Our own words", "Only in Classic")


def test_4_removing_the_article_uses_the_page_drawn_without_it(client, issue):
    story = unit_of(issue, "story")
    assert "body" in story.content["placeholder"]
    client.post(f"/magazine/{issue.pk}/text/{story.pk}/", {"slot": "body", "value": ""})
    assert unit_of(issue, "story").content["template_id"].endswith("_v") and errors(issue) == []
    switch(client, issue)
    assert unit_of(issue, "story").content["template_id"].endswith("_v") and errors(issue) == []


def test_4_too_long_text_is_reported_and_shortened_only_on_request(client, issue):
    story = unit_of(issue, "story")
    long = "This sentence is far too long for a headline. " * 12
    page = client.post(f"/magazine/{issue.pk}/text/{story.pk}/", {"slot": "headline", "value": long}).content.decode()
    assert "bad" in page and unit_of(issue, "story").content["texts"]["headline"] == long.strip()
    drawn = next(e for e in unit_of(issue, "story").instance["elements"] if e["id"] == "headline")
    assert drawn["size_pt"] >= 22                                    # never smaller than the design allows
    reply = client.post(f"/magazine/{issue.pk}/rewrite/{story.pk}/", {"slot": "headline", "value": long, "shorter": "1"})
    short = reply.json()["text"]
    client.post(f"/magazine/{issue.pk}/text/{story.pk}/", {"slot": "headline", "value": short})
    assert errors(issue) == []


def test_4_rewrite_uses_saved_words_not_the_photograph(client, issue):
    photos = paid()
    story = unit_of(issue, "story")
    reply = client.post(f"/magazine/{issue.pk}/rewrite/{story.pk}/", {"slot": "headline", "value": "Old"})
    assert reply.json()["text"] and paid() == photos and SimulatedProvider.calls[-1] == "Rewrite"
    assert "headline" not in unit_of(issue, "story").content["texts"]          # only proposed


def answering(monkeypatch, answers):
    """The writer answers with these texts, one after the other, and then with nothing."""
    from types import SimpleNamespace

    calls = []
    monkeypatch.setattr(writer, "_ask", lambda *a: calls.append(a) or SimpleNamespace(text=(answers[len(calls) - 1:] or [""])[0]))
    return calls


def test_4_words_for_blind_text_take_exactly_its_room(client, issue, monkeypatch):
    element = lambda slot: next(e for e in unit_of(issue, "story").instance["elements"] if e.get("slot") == slot)
    for slot in ("headline", "body"):
        story = unit_of(issue, "story")
        url, before, size = f"/magazine/{issue.pk}/rewrite/{story.pk}/", element(slot), len(story.content["placeholder"][slot])
        words = "we walked on and the day was long "
        right = (words * 200)[:size].strip() if slot == "headline" else "We walked on and the day was long and good. " * (size // 44 + 4)
        calls = answering(monkeypatch, ["", "Too short", "far too long for this place " * 9 if slot == "headline" else "Short.", right])
        found = client.post(url, {"slot": slot, "value": ""}).json()["text"]
        assert len(calls) == 4 and found and right.startswith(found) and calls[-1][2]["earlier_tries"], slot
        client.post(f"/magazine/{issue.pk}/text/{story.pk}/", {"slot": slot, "value": found})
        after = element(slot)
        assert 0 <= after["size_pt"] - before["size_pt"] <= (0.51 if slot == "body" else 0) and not after["overflow"]
        assert abs(before["frame_mm"]["h"] - after["frame_mm"]["h"]) <= (after["leading_pt"] * 0.6 if slot == "body" else 0.1)
        client.post(f"/magazine/{issue.pk}/undo/")


def test_4_when_nothing_has_the_right_size_the_nearest_smaller_one_is_offered(client, issue, monkeypatch):
    story = unit_of(issue, "story")
    calls = answering(monkeypatch, ["A day", "A quiet", "wide and endless words " * 12])
    reply = client.post(f"/magazine/{issue.pk}/rewrite/{story.pk}/", {"slot": "headline", "value": ""})
    assert reply.json() == {"text": "A quiet"} and len(calls) == writer.REWRITES


@pytest.mark.parametrize("answers,expected,asked", [(["", "A quiet day"], "A quiet day", 2), (["", "We met Zorblax"], "", writer.REWRITES)])
def test_4_a_rewrite_without_a_usable_answer_is_asked_again_quietly(client, issue, monkeypatch, answers, expected, asked):
    story = unit_of(issue, "story")
    client.post(f"/magazine/{issue.pk}/text/{story.pk}/", {"slot": "headline", "value": "Our own words"})
    calls = answering(monkeypatch, answers)
    reply = client.post(f"/magazine/{issue.pk}/rewrite/{story.pk}/", {"slot": "headline", "value": "Old"})
    assert reply.status_code == 200 and reply.json() == {"text": expected} and len(calls) == asked


def test_4_undo_brings_back_photographs_and_decisions(client, issue):
    before = used(issue)
    unit = unit_of(issue, "story")
    other = unit_of(issue, "plate").content["photos"]["hero"]["asset_id"]
    client.post(f"/magazine/{issue.pk}/photo/{unit.pk}/", {"slot": "hero", "asset": other})
    client.post(f"/magazine/{issue.pk}/undo/")
    issue.refresh_from_db()
    assert used(issue) == before and not issue.edits.get("pins")


# 5. resolution ----------------------------------------------------------------------------

def test_5_resolution_is_judged_at_the_printed_size(client, issue):
    unit = unit_of(issue, "story")
    photo = Photo.objects.get(pk=unit.content["photos"]["hero"]["asset_id"])
    Photo.objects.filter(pk=photo.pk).update(width=2600, height=3700)
    page = lambda: client.get(f"/magazine/{issue.pk}/").content.decode()
    mark = f'data-name="{photo.name}"'
    tag = lambda: next(line for line in page().splitlines() if mark in line).split(mark)[0].rsplit("<button", 1)[1]
    assert "warning" not in tag() and "serious" not in tag()
    client.post(f"/magazine/{issue.pk}/photo/{unit.pk}/", {"slot": "hero", "x": ".5", "y": ".5", "zoom": "1.7"})
    assert "warning" in tag() and "serious" not in tag()
    client.post(f"/magazine/{issue.pk}/photo/{unit.pk}/", {"slot": "hero", "x": ".5", "y": ".5", "zoom": "3"})
    assert "serious" in tag() and "pixels per inch" not in page()


# 6. the free limit --------------------------------------------------------------------------

@pytest.fixture
def small_limit(monkeypatch):
    """No magazine, of either product, may have more than eight photographs."""
    for product in catalogue().products:
        monkeypatch.setattr(product, "max_photos", 8)


def test_6_a_magazine_has_up_to_a_hundred_photos_and_needs_premium_from_fifty(client):
    """Premium starts at 50 photographs: with fewer its pages were mostly words (Nunta de vis, 38 photographs in 40 pages)."""
    import re

    assert [(p.min_photos, p.max_photos) for p in catalogue().products] == [(1, 49), (50, 100)]
    words = lambda url: " ".join(re.sub(r"<[^>]*>", " ", client.get(url).content.decode()).split())
    compared, form = words("/standard-or-premium/"), words("/new/")
    assert "you need Premium" in compared and "newsstand" in compared and "because more photos need more pages" in compared
    assert "Premium starts at 50 photos" in compared and "50 to 100" in compared
    assert "Next you choose the edition, who writes the words and the cover." in form
    pk = start(client)
    for i in range(45):
        send(client, pk, tiny(i), f"p{i:02d}.jpg")
    page = client.get(f"/magazine/{pk}/make/").content.decode()
    assert 'name="product" value="standard" checked' in page and 'value="premium" disabled' in page   # 45: Standard only
    for i in range(45, 50):
        send(client, pk, tiny(i), f"p{i:02d}.jpg")
    made = words(f"/magazine/{pk}/make/")
    assert "You have chosen 50 photos. Standard holds up to 49: choose Premium, or fewer photos" in made
    assert "nlock" not in compared + form + made and "/standard-or-premium/" in client.get(f"/magazine/{pk}/make/").content.decode()


def test_6_more_photos_than_the_edition_holds_ask_for_a_choice(client, monkeypatch):
    monkeypatch.setattr(catalogue().products[0], "max_photos", 20)
    issue = make(client, 20)
    story = unit_of(issue, "story")
    client.post(f"/magazine/{issue.pk}/text/{story.pk}/", {"slot": "headline", "value": "Kept"})
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert issue.product == "standard" and 'data-turns="20"' in page and "Make it Premium, £39.90" in page
    for i in range(12):
        assert send(client, issue.pk, tiny(300 + i)).status_code == 201         # no account and no payment
    before, url = paid(), f"/magazine/{issue.pk}"
    reply = client.post(f"{url}/build/", headers={"accept": "application/json"})
    assert reply.status_code == 409 and reply.json()["choose"] == f"{url}/choose/" and "Choose Premium, or use fewer" in reply.json()["error"]
    assert client.post(f"{url}/build/").url == f"{url}/choose/" and not Job.objects.filter(status="queued").exists()
    from apps.jobs.runner import enqueue

    job = enqueue("build", issue)                                                # even when a job gets there another way
    work()
    issue.refresh_from_db()
    assert issue.product == "standard" and issue.page_count < 30 and "holds up to 20" in issue.problem and paid() == before
    assert issue.units.exists() and job.issue == issue                           # the magazine stays as it was
    page = client.get(f"{url}/choose/").content.decode()
    assert "Make it Premium" in page and page.count("checked") == 20

    chosen = [str(pk) for pk in services.issue_photos(issue).values_list("pk", flat=True)][5:25]
    assert "/choose/" in client.post(f"{url}/choose/", {"photo": chosen + [str(services.issue_photos(issue).first().pk)]}).url      # one too many
    client.post(f"{url}/choose/", {"photo": chosen})
    work()
    issue.refresh_from_db()
    assert issue.product == "standard" and issue.problem == "" and set(used(issue)) <= set(chosen)
    late = send(client, issue.pk, tiny(900)).json()["id"]
    issue.refresh_from_db()
    assert late in issue.selection and services.photo_count(issue) == 21

    client.post(f"{url}/choose/", {"edition": "premium"})
    work()
    Issue.objects.filter(pk=issue.pk).update(selection=None)
    switch(client, issue)
    assert issue.product == "premium" and issue.page_count == 40 and issue.access == "preview" and errors(issue) == []
    assert unit_of(issue, "story").content["texts"]["headline"] == "Kept"
    assert "data-turns" not in client.get(f"{url}/").content.decode()


def test_6_standard_has_at_most_36_pages_and_nothing_else_is_accepted():
    standard, premium = catalogue().products
    assert [standard.inside(n) for n in (12, 16, 20, 24, 28, 32, 36)] == [8, 12, 16, 20, 24, 28, 32]
    assert [premium.inside(n) for n in (40, 48, 64)] == [36, 44, 60]
    for product, pages in [(standard, 30), (standard, 34), (standard, 8), (standard, 40), (premium, 28), (premium, 44)]:
        with pytest.raises(ValueError, match=f"not {pages}"):
            product.inside(pages)
    assert (standard.price, premium.price, standard.print.text_gsm, premium.print.text_gsm) == ("£29.90", "£39.90", 115, 150)


@pytest.mark.parametrize("design", ["starter_classic", "starter_modern"])
def test_6_every_photo_a_standard_magazine_may_have_finds_a_place(design):
    from apps.layouts.registry import get_design
    from apps.magazines.composer import plan_size

    standard = catalogue().standard
    rows, shares = plan_size(get_design(design), standard.max_photos, standard.pages)
    assert sum(shares) == standard.max_photos


def test_6_the_inside_of_a_glued_cover_stays_white_beside_the_spine(client):
    from apps.rendering.images import LibrarySource
    from apps.rendering.pdf import rasterise, render_bytes
    from apps.layouts.schema import Instance
    import numpy as np

    for product, count in (("premium", 32), ("standard", 14)):
        issue = make(client, count, product=product)
        units = list(issue.units.all())
        glue = {u.first_page: [e["frame_mm"] for e in u.instance["elements"] if e["id"] == "glue"] for u in units}
        glue = {page: f for page, f in glue.items() if f}
        if product == "standard":
            assert glue == {}
            continue
        assert set(glue) == {2, issue.page_count - 1}
        pdf = render_bytes([Instance.model_validate(units[1].instance)], LibrarySource("proxy"))
        page = np.asarray(rasterise(pdf, 0, 60))
        assert page[:, -10:].min() > 250 and page[:, :100].min() < 240           # 5 mm without ink at the spine, the photo beside it
        assert errors(issue) == []


def test_6_a_bought_standard_stays_standard(client, monkeypatch):
    monkeypatch.setattr(catalogue().products[0], "max_photos", 14)
    issue = make(client, 14)
    buy(client, issue, "standard")
    reply = send(client, issue.pk, tiny(300))
    assert reply.status_code == 409 and "Standard magazine can use at most 14" in reply.json()["error"]


def test_6_more_than_the_limit_is_refused_even_after_repeating(client, small_limit):
    issue = make(client, 8)
    for _ in range(3):
        reply = send(client, issue.pk, tiny(50))
        assert reply.status_code == 409 and "at most 8 photos" in reply.json()["error"]
    assert send(client, issue.pk, tiny(3)).status_code == 201        # one of the eight, sent again
    Photo.objects.filter(folder=str(issue.pk)).update(missing=True)   # removing photographs frees no places
    assert send(client, issue.pk, tiny(51)).status_code == 409
    switch_count = paid()
    assert switch_count == 8 and issue.admitted.count() == 8


def test_6_large_folder_waits_for_a_choice(client, settings, picture_files, small_limit):
    shutil.copytree(picture_files, settings.IMPORT_ROOT / "Large")
    work()
    issue = Issue.objects.get()
    assert "Choose which ones" in issue.problem and paid() == 0      # nothing went to the AI
    page = client.get(f"/magazine/{issue.pk}/choose/").content.decode()
    assert page.count("checked") == 8
    ids = [str(p.pk) for p in Photo.objects.order_by("-rel_path")]
    client.post(f"/magazine/{issue.pk}/choose/", {"photo": ids[:9]})
    issue.refresh_from_db()
    assert issue.selection is None
    client.post(f"/magazine/{issue.pk}/choose/", {"photo": ids[:8]})
    work()
    issue.refresh_from_db()
    assert issue.problem == "" and set(used(issue)) <= set(ids[:8]) and paid() == 8


@pytest.mark.parametrize("data,message", [(b"not a picture", "not a photo"), (tiny(1, (300, 200)), "too small")])
def test_6_files_are_checked_on_the_server(client, data, message):
    pk = start(client)
    reply = send(client, pk, data)
    assert reply.status_code == 422 and message in reply.json()["error"] and not list(Path(Issue.objects.get().pk.hex).glob("*"))


def test_6_oversized_requests_are_refused_unread(client, settings):
    pk = start(client)
    settings.MAX_PHOTO_BYTES = 1000
    assert send(client, pk, b"x" * 200_000).status_code == 413


# 7. unlocking -------------------------------------------------------------------------------

def test_7_premium_keeps_everything_and_analyses_only_what_is_new(client):
    issue = make(client, 8)
    story = unit_of(issue, "story")
    client.post(f"/magazine/{issue.pk}/text/{story.pk}/", {"slot": "headline", "value": "Kept"})
    url = f"/magazine/{issue.pk}/unlock/"
    offer = client.get(url)
    assert offer.status_code == 200 and 'value="pdf"' in offer.content.decode()      # the offer comes before any account
    assert "We guessed the United Kingdom" in client.get(url + "?country=GB&guess=1").content.decode()
    assert "offer_country" not in client.session                                    # a guess is shown, not kept
    assert Client().get(url).status_code == 404                                     # only this browser has it
    went = client.post(url, {"action": "start", "product": "pdf", "country": "GB"})
    assert went.url.startswith("/sign-up/") and not Payment.objects.exists()
    assert client.session["offer_country"] == "GB" and client.session["offer_choice"] == {str(issue.pk): "pdf"}
    back = client.post("/sign-up/", {"email": "reader@example.com", "password": "correct-horse-9", "next": url})
    assert back.url == url                                                          # straight back to the offer, not the account
    issue.refresh_from_db()
    assert issue.owner.username == "reader@example.com" and Issue.objects.count() == 1    # the same magazine moved into it
    assert User.objects.get(username="reader@example.com").profile.country == "GB"
    assert client.get(url).url == url                                               # on with the PDF, once, checked again
    (waiting,) = Payment.objects.all()
    assert waiting.state == "pending" and not client.session.get("offer_choice")
    assert 'value="pay"' in client.get(url).content.decode()                         # nothing is paid until the person presses it
    Issue.objects.update(product="premium")
    client.post(f"/magazine/{issue.pk}/unlock/", {"action": "pay"})
    issue.refresh_from_db()
    assert issue.access == "checkout_pending"                                       # the right to cancel was not given up
    client.post(f"/magazine/{issue.pk}/unlock/", {"action": "pay", "agree": "1"})
    client.post(f"/magazine/{issue.pk}/build/")
    work()                                                                          # too few for 40 pages: the pages stay
    issue.refresh_from_db()
    assert (issue.access, issue.unlocked_product) == ("unlocked", "premium")
    assert "more photos are needed" in issue.problem and issue.units.exists()
    for i in range(24):
        assert send(client, issue.pk, tiny(300 + i)).status_code == 201
    switch(client, issue)
    assert issue.page_count == 40 and paid() == 32 and errors(issue) == []
    assert unit_of(issue, "story").content["texts"]["headline"] == "Kept"
    assert Payment.objects.get().state == "paid" and Payment.objects.get().simulated


def test_7_the_print_file_needs_unlocking(client, issue):
    assert "/unlock/" in client.post(f"/magazine/{issue.pk}/pdf/").url and not Job.objects.filter(kind="export").exists()
    buy(client, issue, "standard")
    assert "/job/" in client.post(f"/magazine/{issue.pk}/pdf/").url
    (job,) = work()
    assert client.get(f"/pdf/{job.result['export']}/").status_code == 200
    Issue.objects.update(product="premium")                          # unlocked as Standard only
    assert client.get(f"/pdf/{job.result['export']}/").status_code == 404


def test_7_printed_magazines_only_where_the_admin_ticked_the_country(client, issue):
    from apps.magazines.models import Country

    assert Country.objects.count() == 249 and [c.code for c in Country.objects.filter(prints=True)] == ["GB"]
    url = f"/magazine/{issue.pk}/unlock/"
    client.post("/sign-up/", {"email": "reader@example.com", "password": "correct-horse-9"})

    def start(product, country=""):
        return client.post(url, {"action": "start", "product": product, "country": country})

    def offered(query=""):
        return re.findall(r'name="product" value="(\w+)"', client.get(url + query).content.decode())

    assert offered() == ["pdf"] and offered("?country=FR") == ["pdf"]
    assert offered("?country=GB") == ["pdf", "standard"] == offered()                          # remembered; Premium only when the photos fit it
    for country in ("FR", "", "XX"):
        start("standard", country)
    assert not Payment.objects.exists()                                                       # also when the form is not ours
    start("pdf", "FR")
    page = client.get(url).content.decode()
    assert "<b>PDF</b>" in page and "printed magazine" not in page
    client.post(url, {"action": "pay", "agree": "1"})
    bought = Payment.objects.get()
    issue.refresh_from_db()
    assert (bought.format, bought.country, bought.amount_pence, bought.state) == ("pdf", "FR", 990, "paid")
    assert issue.access == "unlocked" and issue.unlocked_product == issue.product == "standard"
    assert "/job/" in client.post(f"/magazine/{issue.pk}/pdf/").url
    work()

    assert start("standard", "GB").url == f"/magazine/{issue.pk}/print/"
    assert start("premium", "GB").url == url                                                  # it would be composed as Premium first
    Country.objects.filter(code="GB").update(prints=False)                                    # switched off
    assert start("standard", "GB").url == url and not Payment.objects.filter(format="print").exists() and offered() == ["pdf"]
    assert "Coming soon." in client.get("/").content.decode()
    assert "Printed magazines are not available yet" in client.get("/help/").content.decode()

    boss(client)
    files = client.get("/magazines/export/", HTTP_HOST="admin.localhost").content.decode()
    assert "PDF only" in files and "Countries where we print" in files
    at = "/magazines/country/"
    rows = list(Country.objects.all())
    form = {"form-TOTAL_FORMS": len(rows), "form-INITIAL_FORMS": len(rows), "_save": "Save"} | {f"form-{i}-code": c.code for i, c in enumerate(rows)}
    form |= {f"form-{i}-prints": "on" for i, c in enumerate(rows) if c.code in ("GB", "IE")}
    assert client.post(at, form, HTTP_HOST="admin.localhost").status_code == 302
    assert {c.code for c in Country.objects.filter(prints=True)} == {"GB", "IE"}
    assert client.get(f"{at}add/", HTTP_HOST="admin.localhost").status_code == 403
    for address in ("/", "/help/", "/terms/", "/standard-or-premium/"):
        assert re.search("Ireland(,| and) the United Kingdom", client.get(address).content.decode()), address
    Payment.objects.create(issue=issue, user=issue.owner, product="standard", format="print", country="GB", state="paid")
    assert "Print, Ireland" not in files
    assert "Print, United Kingdom" in client.get("/magazines/export/", HTTP_HOST="admin.localhost").content.decode()


# 8. sizes and bleed ----------------------------------------------------------------------------

@pytest.mark.parametrize("design", ["starter_classic", "starter_modern"])
@pytest.mark.parametrize("product,pages,count", [("standard", 12, 14), ("premium", 40, 34)])
def test_8_print_file_has_the_configured_pages_and_bleed(client, design, product, pages, count, settings):
    issue = make(client, count, design=design, product=product)
    Issue.objects.update(access="unlocked", unlocked_product=product)
    client.post(f"/magazine/{issue.pk}/pdf/")
    (job,) = work()
    assert job.status == "done", job.error
    reader = PdfReader(settings.OUTPUT_DIR / issue.exports.get().filename)
    assert len(reader.pages) == pages == issue.page_count
    mm = lambda v: round(float(v) / 72 * 25.4, 1)
    for page in reader.pages:
        assert (mm(page.trimbox.width), mm(page.trimbox.height)) == (210, 297)
        assert (mm(page.bleedbox.width), mm(page.bleedbox.height)) == (216, 303)


def test_8_the_photos_decide_the_number_of_pages(client):
    few, many = make(client, 9, pages="28"), make(client, 30, seed=20)
    assert few.page_count == 12 < many.page_count <= 28
    page = client.get(f"/magazine/{few.pk}/").content.decode() + client.get("/new/").content.decode()
    assert 'name="pages"' not in page and "28 pages</option>" not in page


# 9. nothing leaves the computer --------------------------------------------------------------------

def test_9_no_network_at_all(client, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("something tried to use the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    issue = make(client, 9)
    buy(client, issue, "standard")
    client.post(f"/magazine/{issue.pk}/pdf/")
    assert work()[0].status == "done"


def test_9_payments_exist_only_as_a_simulation(client, issue, settings):
    settings.SIMULATED_PAYMENTS = False
    assert client.get(f"/magazine/{issue.pk}/unlock/").status_code == 404


# --- privacy -----------------------------------------------------------------------------------------

def test_strangers_see_nothing(client):
    issue = make(client, 8)
    Issue.objects.update(access="unlocked", unlocked_product="standard")
    client.post(f"/magazine/{issue.pk}/pdf/")
    (job,) = work()
    unit = issue.units.first()
    key, photo = services.previews(unit)[0], Photo.objects.first()
    pages = [f"/magazine/{issue.pk}/" + p for p in ("", "choose/", "photos/", "analysis.json", "unlock/", f"photos/{photo.pk}.jpg",
                                                    f"page/{unit.pk}-0-{key}.jpg")]
    pages += [f"/pdf/{job.result['export']}/", f"/job/{job.pk}/"]
    posts = [f"/magazine/{issue.pk}/" + p for p in ("upload/", "build/", "undo/", "pdf/", "unlock/", f"text/{unit.pk}/", f"rewrite/{unit.pk}/",
                                                    f"photo/{unit.pk}/")]
    other, stranger = Client(), Client()
    other.force_login(User.objects.create_user("other"))
    for visitor in (stranger, other):
        assert [p for p in pages if visitor.get(p).status_code != 404] == []
        assert [p for p in posts if visitor.post(p).status_code != 404] == []
        assert str(issue.pk) not in visitor.get("/").content.decode()
    assert client.get(pages[0]).status_code == 200


def test_folders_are_only_for_this_computer(issue):
    away = Client(REMOTE_ADDR="192.168.1.20")
    assert away.get(f"/magazine/{issue.pk}/").status_code == 404 and "Țărm" not in away.get("/").content.decode()


def test_a_photograph_of_another_magazine_cannot_be_used(client):
    mine, theirs = make(client, 8), make(Client(), 8, seed=40)
    foreign = Photo.objects.filter(folder=str(theirs.pk)).first()
    unit = unit_of(mine, "story")
    assert client.post(f"/magazine/{mine.pk}/photo/{unit.pk}/", {"slot": "hero", "asset": str(foreign.pk)}).status_code == 422
    assert client.get(f"/magazine/{mine.pk}/photos/{foreign.pk}.jpg").status_code == 404


def test_analyses_are_not_shared_between_magazines(client):
    make(client, 8), make(Client(), 8)                               # the same eight pictures
    assert paid() == 16 and PhotoAnalysis.objects.count() == 16


def test_no_metadata_is_sent_to_the_ai(settings):
    from apps.library.importer import scan

    exif = Image.Exif()
    exif[0x010F] = "SecretCamera"
    exif.get_ifd(0x8825)[1] = "N"
    make_image(settings.IMPORT_ROOT / "a" / "x.jpg", exif=exif)
    scan()
    data, size = picture(Photo.objects.get())
    assert b"SecretCamera" not in data and not Image.open(io.BytesIO(data)).getexif() and max(size) <= 640
    assert max(picture(Photo.objects.get(), 1024)[1]) > 640                      # the larger copy, for a second look


def report_with(*zones):
    return PhotoReport(description="People", caption="People", subject="people", setting="street", tags=[],
                       focus={"x": 500, "y": 500}, protect=list(zones), relevance=6, cover_score=5)


def test_small_faces_are_looked_at_once_more_and_paid_apart(issue, settings, monkeypatch):
    settings.AI = settings.AI | {"model": "second"}
    PhotoAnalysis.objects.all().delete()
    sides = []
    small = report_with({"kind": "face", "x1": 500, "y1": 100, "x2": 520, "y2": 130})

    def complete(self, system, text, schema, max_output_tokens, image=None, model=None):
        SimulatedProvider.calls.append(schema.__name__)
        sides.append(max(Image.open(io.BytesIO(image)).size))
        return Reply(small.model_dump_json(), 900, 200)
    monkeypatch.setattr(SimulatedProvider, "complete", complete)
    before = AICost.objects.count()
    analyse(issue, services.admitted_photos(issue)[:1])
    row = PhotoAnalysis.objects.get()
    assert len(sides) == 2 and sides[0] <= 640 < sides[1] <= 1024 and AICost.objects.count() == before + 2
    assert row.state == "done" and row.data["px"] == 1024


@pytest.mark.parametrize("zones, again", [
    ([], False), ([{"kind": "face", "x1": 400, "y1": 100, "x2": 520, "y2": 260}], False),
    ([{"kind": "face", "x1": 400, "y1": 100, "x2": 430, "y2": 140}], True),
    ([{"kind": "face", "x1": i * 200, "y1": 100, "x2": i * 200 + 100, "y2": 250} for i in range(4)], True),
    ([{"kind": "person", "x1": 100, "y1": 100, "x2": 600, "y2": 900}], True)])
def test_what_needs_a_second_look(zones, again):
    from apps.analysis.photos import needs_detail
    assert needs_detail(report_with(*zones)) is again and needs_detail(None)


# --- costs --------------------------------------------------------------------------------------------

def test_the_ceiling_stops_before_anything_is_sent(client, settings):
    settings.AI_BUDGET = settings.AI_BUDGET | {"free_daily": 0}
    issue = make(client, 8)
    assert SimulatedProvider.calls == [] and issue.page_count == 12 and errors(issue) == []
    settings.AI_BUDGET = settings.AI_BUDGET | {"free_daily": 5}
    switch(client, issue)
    assert paid() == 8                                               # made up for later


def test_photo_and_text_costs_are_counted_apart(client, issue, settings):
    tell_story(client, issue)
    report = budget.report(issue)
    assert report["photo"]["requests"] == 16 and report["text"]["requests"] == paid("Story") + paid("Plan")    # the Editor-in-Chief's plan too
    price = settings.AI["price_input"], settings.AI["price_output"]
    assert price == (0.10, 0.50)
    assert report["photo"]["usd"] == pytest.approx(16 * (1500 * price[0] + 300 * price[1]) / 1e6)


def test_an_unanswered_request_stays_counted_and_a_refused_one_does_not(issue, settings, monkeypatch):
    settings.AI = settings.AI | {"model": "second"}
    photos = services.admitted_photos(issue)
    PhotoAnalysis.objects.filter(sha256__in=[p.sha256 for p in photos[:2]]).delete()
    for billed, state in ((True, "uncertain"), (False, "released")):
        def fail(*args, **kwargs):
            raise ProviderError("no", billed=billed)
        monkeypatch.setattr(SimulatedProvider, "complete", fail)
        analyse(issue, photos[:1] if billed else photos[1:2])
        assert AICost.objects.latest("pk").state == state
    assert PhotoAnalysis.objects.filter(model="second").count() == 1


def test_invented_facts_are_removed():
    sources = "Summer by the sea. A red boat on calm water. 2024"
    assert writer.verified("A red boat waits. Maria smiles at Anna. It was 1987.", sources) == "A red boat waits."
    assert writer.verified("The boat in 2024 is red.", sources) == "The boat in 2024 is red."


@pytest.mark.parametrize("design", ["starter_classic", "starter_modern"])
def test_the_words_of_a_photo_are_used_without_ai(client, settings, design):
    settings.AI = settings.AI | {"provider": "off"}
    for spoken in (0, 4, 8):
        pk = start(client, design=design)
        for i in range(9):
            send(client, pk, tiny(i), f"p{i:02d}.jpg", **({"text": "We walked along the shore."} if i == spoken else {}))
        client.post(f"/magazine/{pk}/build/")
        work()
        issue = Issue.objects.get(pk=pk)
        assert not any("no place" in n for n in issue.notes), (spoken, issue.notes)
        assert errors(issue) == []


# --- abuse ----------------------------------------------------------------------------------------------

def test_human_check_then_refusal(client, settings):
    from hashlib import sha256

    settings.RATE_LIMITS = settings.RATE_LIMITS | {"create": (4, 100)}
    fields = {"title": "x", "design": "starter_modern", "product": "standard"}
    assert [client.post("/new/create/", fields).status_code for _ in range(3)] == [201, 201, 403]
    challenge = client.session["challenge"]
    solves = lambda n: int(sha256(f"{challenge['nonce']}:{n}".encode()).hexdigest(), 16) >> (256 - challenge["bits"]) == 0      # noqa: E731
    assert client.post("/human/", {"answer": next(str(n) for n in range(10**6) if not solves(n))}).status_code == 403
    client.post("/new/create/", fields)
    challenge = client.session.get("challenge", challenge)
    answer = next(str(n) for n in range(10**6) if solves(n))
    client.post("/human/", {"answer": answer})
    assert client.session["human_until"] and client.post("/new/create/", fields).status_code == 429


def test_the_address_is_a_separate_signal(settings):
    settings.RATE_LIMITS = settings.RATE_LIMITS | {"create": (100, 2)}
    settings.CHALLENGE_AT = 1
    fields = {"title": "x", "design": "starter_modern", "product": "standard"}
    assert [Client().post("/new/create/", fields).status_code for _ in range(3)] == [201, 201, 429]
    assert Client(REMOTE_ADDR="10.0.0.9").post("/new/create/", fields).status_code == 201


def age(issue, **days):
    Issue.objects.filter(pk=issue.pk).update(**{k: timezone.now() - timedelta(days=v) for k, v in days.items()})


def project(**fields):
    issue = Issue.objects.create(origin="upload", **({"title": "x", "owner_token": "t"} | fields))
    receive(issue, SimpleUploadedFile("a.jpg", tiny(issue.pk.int % 1000)))
    return issue


@pytest.fixture
def mail(settings):
    from django.core import mail

    settings.EMAIL_READY, settings.PUBLIC_SITE_URL, settings.DEFAULT_FROM_EMAIL = True, "https://www.example.com", "hello@example.com"
    return mail.outbox


def test_projects_without_an_account_go_after_a_day_but_folders_never(client, issue, settings):
    old, kept, paid_for, before = project(), project(), project(access="unlocked"), project()
    age(old, seen_at=1.1), age(kept, seen_at=.9, updated_at=20), age(paid_for, seen_at=400, updated_at=400), age(before, updated_at=13)
    age(issue, updated_at=400)
    assert purge() == 1 and not Issue.objects.filter(pk=old.pk).exists()
    assert not (settings.UPLOAD_ROOT / str(old.pk)).exists() and (settings.UPLOAD_ROOT / str(kept.pk)).exists()
    assert Issue.objects.filter(pk=issue.pk).exists() and len(list((settings.IMPORT_ROOT / "Țărm").iterdir())) == 16
    age(before, updated_at=15)                                       # made before the day was counted
    assert purge() == 1 and not Issue.objects.filter(pk=before.pk).exists()


def test_using_a_project_without_an_account_keeps_it_for_another_day(client):
    pk = start(client)
    issue = Issue.objects.get(pk=pk)
    assert issue.seen_at
    age(issue, seen_at=.9)
    client.get(f"/magazine/{pk}/")
    age(issue, updated_at=400)
    assert purge() == 0 and Issue.objects.get(pk=pk).seen_at > timezone.now() - timedelta(minutes=1)
    age(issue, seen_at=2)
    job = Job.objects.create(kind="build", issue=issue)              # being made right now
    assert purge() == 0
    job.delete()
    assert purge() == 1


def test_an_account_is_warned_a_month_before_and_a_change_keeps_the_magazine(client, mail):
    client.post("/sign-up/", {"email": "ana@example.com", "password": "correct-horse-9"})
    mail.clear()                                            # the link that confirms the address
    user = User.objects.get(email="ana@example.com")
    issue, other, paid_for = project(title="Summer", owner=user), project(title="Winter", owner=user), project(owner=user, access="unlocked")
    age(issue, updated_at=150, seen_at=150), age(paid_for, updated_at=900)
    assert purge() == 0 and not mail and "We will delete it" not in client.get("/account/").content.decode()
    age(issue, updated_at=400), age(other, updated_at=160)
    assert purge() == purge() == 0 and len(mail) == 1                # both in one message, sent once
    assert mail[0].to == ["ana@example.com"] and "Summer" in mail[0].body and "Winter" in mail[0].body
    assert f"https://www.example.com/magazine/{issue.pk}/" in mail[0].body and str(paid_for.pk) not in mail[0].body
    assert client.get("/account/").content.decode().count("We will delete it on") == 2
    client.get(f"/magazine/{issue.pk}/")                             # looking at it is not a change
    age(issue, warned_at=29), age(other, warned_at=31)
    assert purge() == 0                                              # one was warned too recently, the other is not six months old
    age(issue, warned_at=31)
    send(client, other.pk, tiny(900))
    assert Issue.objects.get(pk=other.pk).deletes_on is None
    assert purge() == 1 and set(Issue.objects.all()) == {other, paid_for}


def test_without_a_sent_email_nothing_of_an_account_is_deleted(mail, settings, monkeypatch):
    from apps.library import expiry

    issue = project(owner=User.objects.create_user("a@example.com", "a@example.com"))
    age(issue, updated_at=400)

    def broken(*args):
        raise ConnectionRefusedError

    with monkeypatch.context() as patch:
        patch.setattr(expiry, "send_mail", broken)
        assert purge() == 0 and Issue.objects.get().warned_at is None
    settings.EMAIL_READY = False
    assert purge() == 0 and not mail
    age(issue, warned_at=100)
    assert purge() == 0 and Issue.objects.get().deletes_on is None
    settings.EMAIL_READY = True
    assert purge() == 1


def test_the_session_ends_with_the_browser_unless_signed_in(client):
    start(client)
    assert client.session.get_expire_at_browser_close() and not client.cookies["glossy_session"]["max-age"]
    client.post("/sign-up/", {"email": "a@example.com", "password": "correct-horse-9"})
    assert client.cookies["glossy_session"]["max-age"] == 30 * 86400
    assert Issue.objects.get().owner                                 # what was made before moved into the account
    client.post("/sign-out/")
    start(client)
    assert client.session.get_expire_at_browser_close()


# --- at the same moment ------------------------------------------------------------------------------------

def together(task, count):
    """Run a task in real threads, each with its own database connection."""
    results, barrier = [], threading.Barrier(count)

    def run(i):
        try:
            barrier.wait()
            results.append(task(i))
        except Exception as exc:
            results.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(i,)) for i in range(count)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return results


@pytest.mark.django_db(transaction=True)
def test_simultaneous_uploads_cannot_pass_the_limit(settings, small_limit):
    issue = Issue.objects.create(origin="upload", title="x")
    for i in range(5):
        receive(issue, SimpleUploadedFile("a.jpg", tiny(i)))
    results = together(lambda i: receive(issue, SimpleUploadedFile("b.jpg", tiny(100 + i))), 8)
    assert sum(isinstance(r, Photo) for r in results) == 3 and sum(isinstance(r, UploadError) for r in results) == 5
    assert Photo.objects.count() == 8 and len(list((settings.UPLOAD_ROOT / str(issue.pk)).iterdir())) == 8


@pytest.mark.django_db(transaction=True)
def test_simultaneous_requests_cannot_pass_the_budget(settings):
    issue = Issue.objects.create(origin="upload", title="x")
    one = budget.micro_usd(2000, 500) / 1e6
    settings.AI_BUDGET = settings.AI_BUDGET | {"free_daily": one * 3.5}
    results = together(lambda i: budget.reserve(issue, "photo", 2000, 500), 8)
    assert sum(isinstance(r, AICost) for r in results) == 3 and sum(isinstance(r, budget.BudgetExhausted) for r in results) == 5


@pytest.mark.django_db(transaction=True)
def test_the_same_photograph_is_never_paid_twice():
    issue = Issue.objects.create(origin="upload", title="x")
    photos = [receive(issue, SimpleUploadedFile("a.jpg", tiny(i))) for i in range(3)]
    results = together(lambda i: analyse(issue, photos), 6)
    assert paid() == 3 and sum(r["done"] for r in results) == 3


def test_report_values_are_clamped():
    report = PhotoReport(description="x " * 400, caption="c", subject="s", setting="t", tags=["A"] * 20, focus={"x": -5, "y": 4000},
                         protect=[{"kind": "face", "x1": 10, "y1": 10, "x2": 5, "y2": 5}], relevance=44, cover_score=-1)
    assert len(report.description) <= 300 and report.focus.y == 1000 and report.protect == [] and report.relevance == 10


# --- places without words --------------------------------------------------------------------------------------------

def shown_texts(issue):
    return {(u.content["role"], e["slot"]): e["text"] for u in issue.units.all() for e in u.instance["elements"] if e["type"] == "text"}


@pytest.fixture
def without_ai(client, settings):
    settings.AI = settings.AI | {"provider": "off"}
    return make(client, 14)


@pytest.mark.parametrize("design", ["starter_classic", "starter_modern"])
def test_the_preview_shows_faded_blind_text_where_nothing_was_written(client, without_ai, design):
    issue = without_ai
    switch(client, issue, design=design)
    texts = shown_texts(issue)
    assert texts["cover", "headline"].lower() == "lorem ipsum dolor sit amet" and len(texts["story", "body"]) > 300
    assert texts["cover", "masthead"].lower() == "summer"
    for u in issue.units.all():                                     # exactly the blind text is faded
        for e in u.instance["elements"]:
            if e["type"] == "text":
                assert e["sample"] == (e["text"].lower() == u.content["placeholder"].get(e["slot"], "").lower()), e["slot"]
            elif e["type"] == "contents":
                assert e["rows"] and all(row["sample"] for row in e["rows"])
    switch(client, issue, language="ro")
    assert "Povestește" in client.get(f"/magazine/{issue.pk}/").content.decode()        # the hint waits in the empty field
    assert errors(issue) == []


def test_own_words_take_the_place_of_hints_and_removed_ones_stay_away(client, without_ai):
    issue, story = without_ai, unit_of(without_ai, "story")
    client.post(f"/magazine/{issue.pk}/text/{story.pk}/", {"slot": "headline", "value": "Our own words"})
    client.post(f"/magazine/{issue.pk}/text/{story.pk}/", {"slot": "standfirst", "value": ""})
    for _ in range(2):
        texts = shown_texts(issue)
        assert texts["story", "headline"] == "Our own words" and ("story", "standfirst") not in texts
        switch(client, issue)


def test_pages_with_empty_places_say_so(client, without_ai):
    issue = without_ai
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert 0 < page.count("sample-note\">Sample text") <= sum(u.span for u in issue.units.all() if u.content["placeholder"])
    unit = unit_of(issue, "story")
    for slot in unit.content["placeholder"]:
        client.post(f"/magazine/{issue.pk}/text/{unit.pk}/", {"slot": slot, "value": "Ours"})
    after = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert after.count("sample-note\">Sample text") < page.count("sample-note\">Sample text")


def test_blind_text_makes_room_for_own_words_and_comes_back(client, without_ai):
    issue, story = without_ai, unit_of(without_ai, "story")
    url, before = f"/magazine/{issue.pk}/text/{story.pk}/", shown_texts(issue)["story", "body"]
    client.post(url, {"slot": "standfirst", "value": "We walked along the shore until the evening came. " * 5})
    body = next(e for e in unit_of(issue, "story").instance["elements"] if e.get("slot") == "body")
    assert body["sample"] and not body["overflow"] and before.startswith(body["text"][:100])
    client.post(url, {"slot": "standfirst", "value": "Short."})
    assert len(shown_texts(issue)["story", "body"]) >= len(body["text"])


def test_hints_are_never_printed(client, without_ai, settings):
    issue, story = without_ai, unit_of(without_ai, "story")
    client.post(f"/magazine/{issue.pk}/text/{story.pk}/", {"slot": "headline", "value": "Our own words"})
    before = list(issue.units.values_list("instance", flat=True))
    Issue.objects.update(access="unlocked", unlocked_product="standard")
    client.post(f"/magazine/{issue.pk}/pdf/")
    (job,) = work()
    assert job.status == "done", job.error
    record = issue.exports.get()
    printed = " ".join(p.extract_text() for p in PdfReader(settings.OUTPUT_DIR / record.filename).pages)
    from apps.magazines import placeholder
    from apps.magazines.languages import get_language
    pools = placeholder.HEADLINES + placeholder.STANDFIRSTS + placeholder.CAPTIONS + placeholder.QUOTES + [b[:30] for b in placeholder.BODY]
    flat = " ".join(printed.split()).lower()
    pools += get_language(issue.language).hints.values()
    assert [p for p in pools if p.lower() in flat] == [] and "our own words" in flat and "not printed" not in flat
    assert any("have no words yet" in f["message"] for f in record.report["findings"])
    assert list(issue.units.values_list("instance", flat=True)) == before           # the preview keeps it


# --- generated story ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("design", ["starter_classic", "starter_modern"])
def test_the_story_fills_every_place_as_it_is_in_the_magazine(client, issue, design):
    switch(client, issue, design=design)
    lorem = {(u.content["role"], s): t for u in issue.units.all() for s, t in u.content["placeholder"].items()}
    looked = paid()
    tell_story(client, issue)
    shown = shown_texts(issue)
    # again only for what has another size, and once more for the desk's notes (the Copy Editor's, the Art Director's)
    assert 1 <= paid("Story") <= 6 and paid() == looked and errors(issue) == []
    for (role, slot), filler in lorem.items():
        if (role, slot) in shown:
            assert shown[role, slot].lower() != filler.lower()
        if slot == "body":                                          # neither a hole nor too long
            assert 0.8 * len(filler) <= len(shown[role, slot]) <= 1.25 * len(filler) + 1
    assert issue.notes == []


def test_the_story_is_paid_once_for_each_layout_and_keeps_own_words(client, issue):
    story = unit_of(issue, "story")
    client.post(f"/magazine/{issue.pk}/text/{story.pk}/", {"slot": "headline", "value": "Mine"})
    tell_story(client, issue)
    assert shown_texts(issue)["story", "headline"] == "Mine"
    switch(client, issue, design="starter_modern")
    once = paid("Story")
    switch(client, issue, design="starter_classic")
    switch(client, issue, design="starter_modern")
    assert 2 <= once == paid("Story") and paid() == 16
    tell_story(client, issue)                                       # asked again: written again
    assert paid("Story") > once


def test_the_same_story_is_rewritten_three_times_at_most(client, issue):
    tell_story(client, issue)
    for _ in range(3):
        tell_story(client, issue)
    once = paid("Story")
    response = client.post(f"/magazine/{issue.pk}/story/", follow=True)
    assert not work() and paid("Story") == once and "three times" in response.content.decode()
    client.post(f"/magazine/{issue.pk}/story/", {"asked": "1", "about": "A summer by the sea", "voice": "warm"})
    (job,) = work()                                                 # other answers: written anew, not counted
    assert job.status == "done" and not job.params.get("again") and paid("Story") > once


def test_a_place_without_blind_text_gets_it_when_the_magazine_is_opened(client, issue):
    """A layout that gained a place (a second column) after the magazine was made: it is shown with blind text, so it can be written."""
    unit = next(u for u in issue.units.all() if any(s.startswith("body") for s in u.content.get("placeholder", {})))
    slot = next(s for s in unit.content["placeholder"] if s.startswith("body"))
    kept = {s: t for s, t in unit.content["placeholder"].items() if s != slot}
    unit.content = unit.content | {"placeholder": kept}
    unit.save(update_fields=["content"])
    assert client.get(f"/magazine/{issue.pk}/").status_code == 200
    unit.refresh_from_db()
    assert unit.content["placeholder"].get(slot) and all(unit.content["placeholder"][s] == t for s, t in kept.items())
    assert any(e.get("slot") == slot and e.get("sample") for e in unit.instance["elements"])


def test_undo_takes_the_story_back(client, issue):
    tell_story(client, issue)
    client.post(f"/magazine/{issue.pk}/undo/")
    issue.refresh_from_db()
    assert not issue.story and shown_texts(issue)["cover", "headline"].lower() == "lorem ipsum dolor sit amet"


def test_without_budget_the_places_keep_their_blind_text(client, issue, settings):
    settings.AI_BUDGET = settings.AI_BUDGET | {"free_daily": 0}
    tell_story(client, issue)
    assert shown_texts(issue)["cover", "headline"].lower() == "lorem ipsum dolor sit amet" and issue.notes == [STOPPED]    # no words at all: told once
    assert "budget" in issue.writing_failures[0]["reason"]                                                          # the admin sees it


# --- words for a photograph ---------------------------------------------------------------------------------------

LONG = "We left the car by the gate and walked until the path ended. " * 5


@pytest.mark.parametrize("design", ["starter_classic", "starter_modern"])
def test_words_written_for_a_photo_at_upload_stand_beside_it(client, settings, design):
    settings.AI = settings.AI | {"provider": "off"}
    pk = start(client, design=design)
    for i in range(14):
        words = {3: LONG, 7: "The gate at noon"}.get(i, "")
        reply = client.post(f"/magazine/{pk}/upload/", {"photo": SimpleUploadedFile(f"p{i:02d}.jpg", tiny(i), "image/jpeg"), "text": words})
        assert reply.status_code == 201
    client.post(f"/magazine/{pk}/build/")
    work()
    issue = Issue.objects.get()
    ids = {p.caption: str(p.pk) for p in Photo.objects.exclude(caption="")}
    for words in (LONG.strip(), "The gate at noon"):
        page = next(u for u in issue.units.all() if ids[words] in [p["asset_id"] for p in u.content["photos"].values()])
        shown = [" ".join(e["text"].split()) for e in page.instance["elements"] if e["type"] == "text"]
        assert words in shown, (words, shown)


def test_words_for_a_photo_can_be_written_changed_and_removed_in_the_magazine(client, issue):
    unit, url = unit_of(issue, "story"), None
    url = f"/magazine/{issue.pk}/photo/{unit.pk}/"
    before = shown_texts(issue)
    assert client.post(url, {"slot": "hero", "words": LONG}).status_code == 422                   # a caption is short
    assert client.post(url, {"slot": "hero", "words": "The gate at noon"}).status_code == 200
    after = shown_texts(issue)
    assert {k: v for k, v in after.items() if before.get(k) != v} == {("story", "caption_hero"): "The gate at noon"}
    assert 'data-caption="The gate at noon"' in client.get(f"/magazine/{issue.pk}/").content.decode()
    switch(client, issue)
    assert [slot for (_, slot), text in shown_texts(issue).items() if text == "The gate at noon"][0].startswith("caption_")
    unit, slot = next((u, s) for u in issue.units.all() for s, p in u.content["photos"].items() if p["asset_id"] in issue.edits["photos"])
    client.post(f"/magazine/{issue.pk}/photo/{unit.pk}/", {"slot": slot, "words": ""})
    assert "The gate at noon" not in shown_texts(issue).values()


def test_every_photo_inside_has_a_place_for_its_caption():
    for template in registry.templates().values():
        if template.kind != "cover" and template.captions:     # the back page of Wedding: its title only, no caption
            assert {f"caption_{e.slot}" for e in template.images} <= template.text_slots, template.id


def test_the_pages_show_no_ppi_number(client, issue):
    Photo.objects.update(width=900, height=700)
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert " PPI<" not in page and "serious" in page


def test_every_cover_fills_the_page():
    for design in registry.designs():
        for name in registry.position_of(registry.get_design(design), "cover").layouts:
            frame = registry.get_template(name).images[0].frame_mm
            assert (frame.x, frame.y, frame.w, frame.h) == (0, 0, 210, 297)


def test_the_story_is_written_by_an_editor_and_does_not_describe_pictures():
    notes = ["Two adults stand on grass."]
    text = "We stood on the grass. The scene keeps to soft daylight. The adults look down. Two adults stand on grass."
    assert writer.own_voice(text, notes) == "We stood on the grass."
    for voice in ("editorial", "warm"):
        assert "editor of a personal printed magazine" in writer.write_prompt(voice) and "not in the owner's first person" in writer.rewrite_prompt(voice)
    assert writer.verified("We laughed, and I’ve kept it.", "") == "We laughed, and I’ve kept it."


def test_an_article_does_not_repeat_itself():
    from apps.magazines.story import without_echoes

    known = {"a": "We walked. It rained.", "b": "We walked. It rained. Then we went home."}
    without_echoes(known, [{"key": "a", "longest": 99}, {"key": "b", "longest": 99}])
    assert known == {"a": "We walked. It rained.", "b": "Then we went home."}


def test_a_long_story_is_written_in_portions_without_dividing_an_article():
    from apps.magazines.story import CALL, portions

    requests = [{"key": f"a{n}:{i}", "kind": f"story body, paragraph {i + 1} of 6", "longest": 700} for n in range(9) for i in range(6)]
    parts = list(portions(requests + [{"key": "caption:en:x", "kind": "caption", "longest": 55}]))
    assert sum(map(len, parts)) == 55 and len(parts) > 2
    assert all(sum(r["longest"] for r in p) <= CALL + 6 * 700 for p in parts)
    for n in range(9):
        assert sum(any(r["key"].startswith(f"a{n}:") for r in p) for p in parts) == 1


def test_the_language_is_for_everything_printed(client):
    assert client.post("/new/create/", {"title": "x", "design": "starter_modern", "product": "standard", "language": "xx"}).status_code == 422
    assert client.post("/new/create/", {"title": "Seventeen letters", "design": "starter_modern", "product": "standard"}).status_code == 422
    issue = make(client, 9, language="ro")
    looked = paid()
    assert shown_texts(issue)["letter", "contents_title"] == "Cuprins" and issue.language == "ro"
    switch(client, issue, language="de")
    assert shown_texts(issue)["letter", "contents_title"] == "Inhalt" and paid() == looked
    tell_story(client, issue)
    assert all(k.startswith("caption:de:") for k in issue.copy if k.startswith("caption:"))
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert 'name="language"' not in page and 'id="remove"' not in page and 'id="reset"' not in page


def test_german_nouns_are_not_mistaken_for_names():
    assert writer.verified("Wir standen am Fenster und die Stadt zog vorbei.", "", "de").endswith("vorbei.")


def test_deleting_a_magazine_removes_everything_that_belongs_to_it(client, issue, settings):
    from django.test import Client

    mine = make(client, 9)
    folder = settings.UPLOAD_ROOT / str(mine.pk)
    assert folder.exists() and "data-delete" in client.get("/").content.decode()
    assert Client().post(f"/magazine/{mine.pk}/delete/").status_code == 404 and client.get(f"/magazine/{mine.pk}/delete/").status_code == 405
    client.post(f"/magazine/{mine.pk}/delete/")
    assert not Issue.objects.filter(pk=mine.pk).exists() and not folder.exists()
    assert not Photo.objects.filter(folder=str(mine.pk)).exists()


def test_what_is_told_about_a_magazine_stands_in_the_messages_at_the_bottom(client, issue):
    Issue.objects.filter(pk=issue.pk).update(notes=["4 photos were left out."], problem="4 more photos are needed.")
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    told = page[page.index('id="toasts"'):]
    assert "<p>4 photos were left out.</p>" in told and "<p>4 more photos are needed.</p>" in told and told.count('class="shut"') == told.count('class="toast') == 2
    assert "left out" not in page[:page.index('id="toasts"')] and 'class="notes"' not in page


def test_the_photos_left_out_are_shown_small_in_their_message_until_it_is_closed(client):
    """The arranging's note of the photos it left out shows those still out of the magazine, small, beneath its words without a
    click, the cross before them at the top left, and it stays until it is closed. Placed, they are not told."""
    from apps.magazines.composer import left_out_words
    from apps.magazines.services import issue_photos

    pk = start(client)
    for i in range(14):
        send(client, pk, tiny(i), f"p{i:02d}.jpg")
    client.post(f"/magazine/{pk}/build/")
    (job,) = work()
    assert job.status == "done", job.error
    for i in (20, 21):                                       # brought after the arranging: out of the magazine
        send(client, pk, tiny(i), f"later{i}.jpg")
    issue = Issue.objects.get(pk=pk)
    used = {p["asset_id"] for u in issue.units.all() for p in u.content["photos"].values()}
    out = [str(p.pk) for p in issue_photos(issue) if str(p.pk) not in used]
    assert out, "every photo was placed: nothing left out to show"
    placed = sorted(used)[:2]
    Issue.objects.filter(pk=pk).update(left_out=out + placed, notes=[left_out_words(len(out) + 2), "Another note."])
    page = client.get(f"/magazine/{pk}/").content.decode()
    told = page[page.index('id="toasts"'):]
    box = told[told.index('class="toast stay left-out"'):told.index("</div></div>", told.index("left-out"))]
    assert f"<p>{left_out_words(len(out))}</p>" in box and 'data-shut-once="' in box and 'class="shut"' in told
    assert box.count('loading="lazy"') == len(out) and '<div class="left-row">' in box and "hidden" not in box
    toast = told[told.index('class="toast stay left-out"'):]
    assert toast.index(left_out_words(len(out))) < toast.index('class="shut"')       # the × at the top right, after the words
    assert all(i in box for i in out) and not any(i in box for i in placed)
    assert told.count(left_out_words(len(out) + 2)) == 0 and "<p>Another note.</p>" in told     # the saved words are not told twice
    Issue.objects.filter(pk=pk).update(left_out=placed, notes=[left_out_words(2)])
    told = client.get(f"/magazine/{pk}/").content.decode().split('id="toasts"')[1]
    assert "left-out" not in told and "left out" not in told      # all of them in the magazine: nothing to tell


def test_a_photo_the_arranging_leaves_out_is_kept_with_its_note(client):
    """Making the magazine keeps the ids of the photos it left out, so their message can show them."""
    from apps.magazines.composer import left_out_words

    pk = start(client)
    for i in range(14):
        send(client, pk, tiny(i), f"p{i:02d}.jpg")
    for i in range(3):                                   # the same picture a little larger: similar, so set aside
        send(client, pk, tiny(0, (900 + 3 * (i + 1), 700 + 2 * (i + 1))), f"again{i}.jpg")
    client.post(f"/magazine/{pk}/build/")
    (job,) = work()
    assert job.status == "done", job.error
    issue = Issue.objects.get(pk=pk)
    assert issue.left_out and left_out_words(len(issue.left_out)) in issue.notes
    assert 'class="toast stay left-out"' in client.get(f"/magazine/{pk}/").content.decode()


def test_the_magazine_page_has_no_notices_and_no_template_or_product_switch(client, issue):
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert 'name="design"' not in page and 'name="product"' not in page and 'class="notice"' not in page
    assert 'id="language"' not in page and 'id="add"' in page


def test_an_empty_place_opens_an_empty_field_with_its_hint(client, issue):
    import re

    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    shown = re.findall(r'data-value="([^"]*)" data-dummy="1" data-hint="([^"]*)"', page)
    assert shown and all(hint and not value for value, hint in shown) and 'id="leave"' in page


def test_the_story_asks_first_and_again_later(client, issue, monkeypatch):
    url = f"/magazine/{issue.pk}/"
    page = client.get(url).content.decode()
    assert page.count('id="asking"') == 1 and 'name="photo_' not in page and 'name="voice" value="editorial" checked' in page
    asked, systems, real = [], [], SimulatedProvider.complete
    monkeypatch.setattr(SimulatedProvider, "complete", lambda self, system, text, *a, **k: asked.append(text) or systems.append(system) or real(self, system, text, *a, **k))
    client.post(f"{url}story/", {"asked": "1", "details": "Anna and  her friends, Brașov", "voice": "warm"})
    assert work()[0].status == "done"
    issue.refresh_from_db()
    assert issue.story and issue.brief == {"details": "Anna and her friends, Brașov"} and issue.voice == "warm"
    assert any("Anna and her friends" in t for t in asked) and all("Tone: warm" in s for s in systems if "magazine" in s)
    page = client.get(url).content.decode()
    # one field is still asked: names, place and date; the rest is told in each spread's chat
    assert 'name="details" value="Anna and her friends, Brașov"' in page and 'name="about"' not in page and 'name="voice" value="warm" checked' in page
    client.post(f"{url}story/")                                                  # without the details nothing is forgotten
    issue.refresh_from_db()
    assert issue.brief == {"details": "Anna and her friends, Brașov"} and issue.voice == "warm"


def test_after_the_photos_one_screen_makes_it_theirs(client, settings):
    """Standard is chosen when the photos fit it, the story is offered but not ticked, the cover is optional, and the button comes last."""
    pk = start(client)
    for i in range(14):
        send(client, pk, tiny(i), f"p{i:02d}.jpg")
    page = client.get(f"/magazine/{pk}/make/").content.decode()
    assert 'name="product" value="standard" checked' in page and 'value="premium" disabled' in page and "A flat, glued spine" in page
    assert 'name="story" value="1">' in page and 'name="story" value="">' in page and "orem ipsum" not in page and " AI" not in page
    assert 'name="cover_way" value="photo">' in page and 'name="cover_way" value="us">' in page and not re.search(r'name="(story|cover_way|cover)" value="[^"]*" checked', page)
    assert 'id="go" disabled' in page                                                       # until the three parts are chosen
    assert page.index('id="edition"') < page.index('id="texts"') < page.index('id="cover"') < page.index('id="go"')
    assert client.post(f"/magazine/{pk}/make/", {"product": "premium"}).status_code == 302 and not work()      # not for 14 photos
    client.post(f"/magazine/{pk}/make/", {"product": "standard", "cover": ""})
    (job,) = work()
    issue = Issue.objects.get(pk=pk)
    assert job.status == "done" and issue.product == "standard" and not issue.story and issue.units.exists()
    assert client.get(f"/magazine/{pk}/make/").status_code == 302                                         # made: the magazine itself
    settings.AI = settings.AI | {"provider": "off"}
    other = start(client)
    for i in range(14):
        send(client, other, tiny(i), f"p{i:02d}.jpg")
    assert 'name="story" value="1" disabled' in client.get(f"/magazine/{other}/make/").content.decode()


def test_above_standard_the_choice_is_theirs_and_fewer_photos_come_back_here(client):
    pk = start(client)
    for i in range(50):
        send(client, pk, tiny(i), f"p{i:02d}.jpg")
    page = client.get(f"/magazine/{pk}/make/").content.decode()
    assert " checked" not in page[page.index('class="products"'):page.index("</fieldset>")] and 'value="standard" disabled' in page
    photos = [str(p.pk) for p in Photo.objects.order_by("original_name")][:49]
    assert client.post(f"/magazine/{pk}/choose/", {"photo": photos, "then": "make"})["Location"] == f"/magazine/{pk}/make/"
    assert 'name="product" value="standard" checked' in client.get(f"/magazine/{pk}/make/").content.decode() and not work()


def test_every_language_has_its_hints():
    from apps.magazines.languages import languages

    keys = set(languages()["en"].hints)
    assert all(set(l.hints) == keys and all(l.hints.values()) for l in languages().values())


def test_every_page_has_the_footer_and_its_links_work(client, issue):
    import re

    for url in ("/", "/new/", "/help/", "/sign-in/", "/privacy/"):
        page = client.get(url).content.decode()
        foot = page[page.index('<footer class="foot">'):]
        for link in set(re.findall(r'href="([^"]+)"', foot)):
            path, _, anchor = link.partition("#")
            reply = client.get(path)
            assert reply.status_code == 200, link
            assert not anchor or f'id="{anchor}"' in reply.content.decode(), link


def test_the_form_says_how_few_photos_are_enough(client):
    import json
    import re

    from apps.layouts.registry import get_design
    from apps.magazines.composer import ComposeError, for_look, plan_size
    from apps.magazines.looks import collections
    from apps.magazines.products import catalogue

    page = client.get("/new/?design=starter_modern").content.decode()
    least = json.loads(re.search(r'<script id="least"[^>]*>(.*?)</script>', page)[1])
    designs = {p["slug"]: p["design"] for group in collections() for p in group["pages"]}
    assert set(least) == set(designs)                                       # each look its own least, as it is made
    for look, editions in least.items():
        made = for_look(get_design(designs[look]), look, strict=True)
        for p in catalogue().products:
            plan_size(made, editions[p.id], p.pages)              # this many are enough, one fewer is not
            with pytest.raises(ComposeError, match="1 more photo is needed"):
                plan_size(made, editions[p.id] - 1, p.pages)
    assert least["wedding"]["standard"] == 10 and least["birthday"]["standard"] == 8 and least["travel"]["standard"] == 7       # their own pages only, the back too
    assert page.index('id="details"') < page.index('id="photos"') and 'id="edition"' not in page                # the photos come first, the edition after them


def test_a_phone_is_offered_its_gallery_and_nobody_is_told_to_click(client, issue):
    import re

    page = client.get("/new/").content.decode()
    assert '<span class="by-touch">Choose from your gallery</span>' in page
    assert "Write a few words under a photo and we print them with it." in page
    assert '<ul class="sources by-mouse">' in page and 'id="there"' in page and 'from-there by-mouse"' in page
    for url in ("/", "/new/", "/help/", "/magazines/", f"/magazine/{issue.pk}/"):
        assert not re.search(r"\bclick", re.sub(r"<[^>]*>", " ", client.get(url).content.decode()), re.I), url


def test_the_fonts_of_the_site_are_small():
    import re

    from django.conf import settings

    static = settings.BASE_DIR / "static"
    files = [static / f for f in re.findall(r"@font-face[^}]*url\(([^)]+)\)", (static / "site.css").read_text("utf-8"))]
    assert len(files) == 4 and all(f.read_bytes()[:4] == b"wOF2" for f in files) and sum(f.stat().st_size for f in files) < 200_000


def test_static_files_may_be_kept_and_texts_are_compressed(client):
    import gzip
    import re

    page = client.get("/", headers={"accept-encoding": "gzip, br"})
    html = gzip.decompress(page.content).decode()
    assert page["Content-Encoding"] == "gzip" and len(page.content) < len(html) / 2 and "Accept-Encoding" in page["Vary"]
    assert "Content-Encoding" not in client.get("/")
    address = re.search(r'href="(/static/v[0-9a-f]{8}/site.css)"', html)[1]
    style = client.get(address, headers={"accept-encoding": "gzip"})
    packed = b"".join(style.streaming_content)
    assert "immutable" in style["Cache-Control"] and int(style["Content-Length"]) == len(packed) < 34_000 and b"--desk" in gzip.decompress(packed)
    for other in ("/static/site.css", "/static/v00000000/site.css"):               # no version, or an old one: asked for again
        assert client.get(other)["Cache-Control"] == "no-cache"
    picture = client.get(address.replace("site.css", "shelves.webp"), headers={"accept-encoding": "gzip"})
    assert "Content-Encoding" not in picture and "immutable" in picture["Cache-Control"]
    assert client.get(address.replace("site.css", "nothing.css")).status_code == 404


def test_every_magazine_can_be_made_from_the_shelves(client):
    import re

    page = client.get("/magazines/").content.decode()
    links = re.findall(r'<a class="make" href="([^"]+)"><i></i><span>(.+?)</span>', page)
    assert "<h1>Make your own magazine</h1>" in page
    assert {name for _, name in links} == {"Make your Wedding magazine", "Make your Birthday magazine"}
    assert page.count('<img src=') == page.count("See what’s inside") == len(links) + page.count('<span class="not-yet">Coming soon</span>')
    assert '<span class="soon">' not in page                 # said where the others have their link, not over the cover
    assert 'alt="Wedding magazine"' in page
    for address, _ in links[:3]:
        form = client.get(address.replace("&amp;", "&")).content.decode()
        assert f'name="look" value="{address.split("look=")[1]}"' in form and '<link rel="canonical" href="http://testserver/new/">' in form
        assert 'content="noindex"' in form and "Change</a>" not in form and "data-stage=" not in form and 'class="every"' not in form      # nothing to find here, and nothing else to choose
    assert "<h1>Make your Wedding magazine</h1>" in client.get("/new/?look=wedding").content.decode()


@pytest.mark.as_on_the_site
def test_a_collection_still_to_come_cannot_be_begun(client, settings):
    """Only the collections with pages of their own on the magazine's rules; the others say Coming soon and lead to their page."""
    from apps.magazines.collections import collections

    settings.RATE_LIMITS = settings.RATE_LIMITS | {"create": (1000, 1000)}
    begin = lambda **more: client.post("/new/create/", {"title": "Summer", "product": "standard"} | more).status_code
    for page in (p for g in collections() for p in g["pages"]):
        reply = client.get(f"/new/?design={page['design']}&look={page['slug']}")
        if page.get("open"):
            assert reply.status_code == 200 and begin(design=page["design"], look=page["slug"]) == 201, page["slug"]
        else:
            assert reply["Location"] == f"/magazines/{page['slug']}/" and begin(design=page["design"], look=page["slug"]) == 422, page["slug"]
    assert begin(design="starter_modern") == begin(design="starter_classic", look="wedding") == begin(design="birthday", look="wedding") == 422       # never on the old pages
    assert 'name="design" value="birthday"' in client.get("/new/?look=birthday").content.decode()
    home = client.get("/").content.decode()
    assert "look=travel" not in home and "look=wedding" in home and '<span class="soon">Coming soon</span><b>Travel</b>' in home


def test_the_pillars_keep_only_what_was_written():
    from django.http import QueryDict

    from apps.magazines.brief import answers, voice

    assert answers(QueryDict("about=  Anna   and Tom &for_whom=&happened=x&nothing=y")) == {"about": "Anna and Tom", "happened": "x"}
    assert len(answers(QueryDict("details=" + "a" * 500))["details"]) == 300
    assert voice(QueryDict("voice=warm")) == "warm" and voice(QueryDict("voice=shouting")) == voice(QueryDict("")) == "editorial"


def test_the_legal_pages_name_the_company_and_say_what_the_settings_say(client, settings, monkeypatch):
    import re

    from apps.magazines import legal

    settings.GUEST_PROJECT_HOURS = 9
    titles = set()
    for page in legal.PAGES:
        text = client.get(f"/{page['name']}/").content.decode()
        titles.add(re.search("<title>(.*?)</title>", text)[1])
        assert text.count("<h1") == 1 and '<meta name="description"' in text
        assert legal.company()["name"] in text and "mailto:editor@cremedition.com" in text
        assert "Company number" not in text and "None" not in text                # not known yet, so not shown
        for link in set(re.findall(r'href="(/[^"]*)"', text)):
            path, _, place = link.partition("#")
            reply = client.get(path, follow=True)      # the settings lead to Sign in first
            assert reply.status_code == 200, link
            assert path.startswith("/static/") or not place or f'id="{place}"' in reply.content.decode(), link
    assert len(titles) == 4
    assert "after 9 hours without use" in client.get("/privacy/").content.decode()
    for url in ("/", "/sign-up/"):                       # /new/ asks for nothing yet: the terms come once, on the next screen
        assert client.get(url).content.decode().count('href="/privacy/"') == 2     # where data is asked for, and in the footer
    monkeypatch.setattr(legal, "enabled", lambda: False)
    assert "OpenAI" not in client.get("/privacy/").content.decode()
    monkeypatch.setattr(legal, "enabled", lambda: True)
    assert "OpenAI" in client.get("/privacy/").content.decode()
    monkeypatch.setattr("apps.magazines.sources.company", lambda: legal.company() | {"address": "1 Test Street", "company_number": "123"})
    assert "1 Test Street" in (text := client.get("/contact/").content.decode()) and "Company number 123" in text


def test_the_magazine_fills_the_window_and_is_leafed_through(client, issue):
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert '<body class="reading"' in page and "<footer" not in page and page.count('data-turn="') == 2
    assert page.count('class="sheet"') == issue.page_count


def test_the_first_page_shows_the_templates_and_all_magazines(client):
    def make(title, **more):
        return client.post("/new/create/", {"title": title, "design": "wedding"} | more)

    page = client.get("/").content.decode()
    assert "My Magazines</h2>" in page and "only on this device" in page and 'class="shelf"' not in page and "data-source" not in page and page.count('class="cover"') == 5
    assert page.index("begin\" href=\"/magazines/\"") < page.index('id="magazines"')         # the way in, on the first screen
    assert page.count('<dialog class="look"') == 4 and "/new/?design=starter_modern" in page
    assert 'name="design" value="birthday"' in client.get("/new/?design=birthday").content.decode()
    assert 'name="title" value="Birthday"' in client.get("/new/?design=starter_modern&look=birthday").content.decode()
    assert 'name="design" value="wedding"' in client.get("/new/?design=unknown").content.decode()
    assert all(price in page for price in ("£9.90", "£29.90", "£39.90")) and "£24.99" not in page
    from django.conf import settings

    from django.utils.html import escape

    from apps.magazines.collections import collections

    entries = [p for group in collections() for p in group["pages"]]
    assert [len(g["pages"]) for g in collections()] == [12, 7, 8] and len({p["slug"] for p in entries}) == len({p["intro"] for p in entries}) == 27
    for entry in entries:
        own = client.get(f"/magazines/{entry['slug']}/")
        assert own.status_code == 200 and f"""<h1 style="--letters: {len(entry['name'])} + 9">{escape(entry['name'])} Magazine</h1>""" in own.content.decode() and registry.examples(entry["design"])
        assert page.count(f'href="/magazines/{entry["slug"]}/"') >= 2
    assert "data-group=" not in page and 'class="groups"' not in page and 'class="stage"' in page and 'class="strip"' in page
    deck = json.loads(re.search(r'<script id="deck" type="application/json">(.*?)</script>', page, re.S).group(1))
    assert [cover[1] for cover in deck] == ["wedding", "birthday", "new-baby"]          # the first page's three covers, round again
    for cover in deck:
        assert len(cover[4]) == 3 and len({turn["name"] for turn in cover[4]}) == 3, cover[1]     # three photographs, three names
        for turn in cover[4]:
            assert all(client.get(turn[key]).status_code == 200 for key in ("image", "photo", "words", "named")), turn["name"]
    folder = settings.BASE_DIR / "static" / "covers"
    for entry in entries:
        assert (folder / entry["design"] / f"{entry['slug']}.webp").exists(), entry["slug"]
    assert client.get("/magazines/nothing/").status_code == 404
    assert make("Plain").status_code == make("Wall", source="folder").status_code == 201
    assert make("Nowhere", source="elsewhere").status_code == make("Old", source="facebook").status_code == 422
    page = client.get("/").content.decode()
    assert all(t in page for t in ("<h2>My Magazines</h2>", "Delete Plain", "Delete Wall"))


# --- in the page, and what the AI is told -------------------------------------------------------------------

def test_what_lies_over_a_photo_is_drawn_without_the_photo(client, issue):
    cover = unit_of(issue, "cover")
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    address = re.search(rf'data-above="([^"]*{cover.pk}-0-[^"]*)"', page).group(1)
    reply = client.get(address, {"slot": next(iter(cover.content["photos"]))})
    with Image.open(io.BytesIO(reply.content)) as over:
        low, high = over.convert("RGBA").getchannel("A").getextrema()
    assert reply["Content-Type"] == "image/png" and low == 0 and high == 255          # the title is there, the paper is not
    assert client.get(address, {"slot": "nothing"}).status_code == 404


def test_the_answers_reach_the_writer_and_the_chosen_photo_the_cover(client, monkeypatch):
    asked = []
    real = SimulatedProvider.complete
    monkeypatch.setattr(SimulatedProvider, "complete", lambda self, system, text, *a, **k: asked.append(text) or real(self, system, text, *a, **k))
    pk = start(client, story="1", about="Emma's 40th", voice="Shouting", details="")
    for i in range(14):
        assert send(client, pk, tiny(i), f"p{i:02d}.jpg", **({"cover": "1"} if i == 9 else {})).status_code == 201
    client.post(f"/magazine/{pk}/build/")
    assert work()[0].status == "done"
    issue = Issue.objects.get(pk=pk)
    assert issue.brief == {"about": "Emma's 40th"} and issue.voice == "editorial"      # nothing empty, no voice that does not exist
    assert any("Emma's 40th" in text for text in asked)
    assert [p["asset_id"] for p in unit_of(issue, "cover").content["photos"].values()] == [issue.cover]


def test_sample_reviews_are_only_shown_at_home(client):
    assert "What people say" in client.get("/").content.decode()
    assert "What people say" not in client.get("/", REMOTE_ADDR="10.0.0.9").content.decode()


def test_a_magazine_from_a_folder_only_leaves_the_list(client, issue, settings):
    folder = settings.IMPORT_ROOT / issue.folder
    photos = sorted(p.name for p in folder.rglob("*"))
    assert f"Delete {issue.title}" in client.get("/").content.decode()
    client.post(f"/magazine/{issue.pk}/delete/")
    page = client.get("/").content.decode()
    assert f"Delete {issue.title}" not in page and 'class="shelf"' not in page
    assert Issue.objects.filter(pk=issue.pk).exists() and sorted(p.name for p in folder.rglob("*")) == photos


# --- shorter context for the writer ------------------------------------------------------------------------

def asked_story(monkeypatch):
    asked = []
    real = SimulatedProvider.complete
    monkeypatch.setattr(SimulatedProvider, "complete",
                        lambda self, system, text, *a, **k: asked.append(text) or real(self, system, text, *a, **k))
    return asked


def test_only_texts_about_the_whole_magazine_see_every_picture(issue, monkeypatch):
    import json
    asked = asked_story(monkeypatch)
    everything = [{"seen": f"picture {i}"} for i in range(30)]
    place = {"key": "k", "kind": "story headline", "shortest": 10, "longest": 40, "pictures": [{"seen": "picture 3"}]}
    earlier = [f"Headline number {i}" for i in range(100)] + ["A long article. " * 40]
    writer.write_story(issue, [place], everything, earlier, {"pictures": 30, "settings": ["coast"]})
    writer.write_story(issue, [place | {"kind": "cover headline"}], everything, earlier)
    narrow, wide = (json.loads(a) for a in asked)
    assert "all_pictures" not in narrow and narrow["magazine"] == {"pictures": 30, "settings": ["coast"]}
    assert wide["all_pictures"] == everything and "magazine" not in wide
    used = narrow["already_used"]
    assert len(used) <= 60 and all(len(u) <= 80 for u in used) and "already_written" not in narrow
    assert used[-1] == "A long article."


def test_a_rewrite_sends_only_its_page_and_the_owners_words(client, issue, monkeypatch):
    import json
    unit = unit_of(issue, "story")
    asset = next(iter(unit.content["photos"].values()))["asset_id"]
    issue.edits = {"photos": {asset: {"text": "Grandma's garden"}}}
    Issue.objects.filter(pk=issue.pk).update(edits=issue.edits)
    asked = asked_story(monkeypatch)
    reply = client.post(f"/magazine/{issue.pk}/rewrite/{unit.pk}/", {"slot": "headline", "value": "Old words"})
    assert reply.status_code == 200, reply.content
    data = json.loads(asked[-1])
    assert data["owner_says"] == ["Grandma's garden"] and "all_pictures" not in data and "already_used" not in data


# --- the menu ---------------------------------------------------------------------------------------------

def test_my_magazines_shows_how_many_there_are(client, settings):
    settings.LOCAL_FOLDERS = False
    stranger = Client().get("/").content.decode()
    assert stranger.count('<span class="count" aria-label="0 magazines">0</span>') == 3     # twice in the menu, once in the footer
    make(client, 8)
    for address in ("/", "/new/"):
        page = client.get(address).content.decode()
        assert page.count('<span class="count" aria-label="1 magazine">1</span>') == 3


def test_the_search_finds_every_page_and_only_ones_own_magazines(client, settings):
    from apps.magazines.collections import collections, everyone
    from apps.magazines.search import _words

    settings.LOCAL_FOLDERS = False
    asked = lambda visitor: visitor.get("/search.json").json()["entries"]
    stranger = Client()
    entries = asked(stranger)
    assert "sessionid" not in stranger.cookies
    addresses = {e["href"] for e in entries}
    slugs = {p["slug"] for g in collections() for p in g["pages"]}
    assert {f"/magazines/{s}/" for s in slugs} | {f"/magazines/for/{who}/" for who in everyone()} <= addresses
    assert set(_words()["keywords"]) == slugs and set(_words()["people"]) == set(everyone())
    for address in addresses:                                      # every result leads somewhere, also down to its heading
        path, _, place = address.partition("#")
        page = stranger.get(path)
        assert page.status_code == 200 and (not place or f'id="{place}"' in page.content.decode()), address
    make(client, 8)
    mine = [e for e in asked(client) if e["group"] == "My Magazines"]
    assert len(mine) == 1 and client.get(mine[0]["href"]).status_code == 200
    assert not [e for e in asked(Client()) if e["group"] == "My Magazines"]
    assert "no-store" in client.get("/search.json")["Cache-Control"]
    page = client.get("/").content.decode()
    assert page.count('role="search"') == 1 and page.count('class="seek"') == 1


@pytest.mark.parametrize("asked, first", [
    ("weding", "Wedding"), ("tie the knot", "Wedding"), ("hubby", "For your partner"), ("gift for my wife", "For your partner"), ("chrismas", "Christmas"),
    ("50th birthday", "Birthday"), ("soccer team", "Sports"), ("holiday photos", "Travel"), ("photos from our trip to italy", "Travel"), ("puppy", "Pets"),
    ("cookbook", "Food and Friends"), ("bestie", "For friends"), ("nan", "For grandparents"), ("how much does it cost", "Prices"), ("money back", "Returns and refunds"),
    ("forgot password", "Sign in"), ("old photos", "Vintage"), ("Mother’s Day", "Mother's Day"), ("we", "Wedding")])
def test_the_search_understands_other_words_and_misspellings(client, asked, first):
    assert client.get("/search.json", {"q": asked}).json()["entries"][0]["name"] == first


def test_the_search_says_when_nothing_suits(client):
    assert client.get("/search.json", {"q": "qwxzv"}).json()["entries"] == [] and client.get("/search.json", {"q": "?!"}).json()["entries"] == []


def test_searches_without_an_answer_are_listed_in_the_admin_without_who_asked(client, issue, settings):
    from apps.magazines.models import MissedSearch
    from apps.magazines.search import forget_old

    stranger = Client(enforce_csrf_checks=True)
    tell = lambda text: stranger.post("/search/missed/", {"q": text}).status_code
    assert [tell(t) for t in ("Qwxzv  blorf", "qwxzv blorf!", "wedding", "x", "zzqq@example.com", "07700 900123", "q" * 500)] == [204] * 7
    assert {m.text: m.count for m in MissedSearch.objects.all()} == {"qwxzv blorf": 2, "q" * 60: 1}
    assert not stranger.cookies and client.get("/search/missed/").status_code == 405
    assert {f.name for f in MissedSearch._meta.fields} == {"id", "text", "count", "first_at", "last_at"}
    settings.MISSED_SEARCHES_PER_HOUR = 3
    tell("another blorf"), tell("yet another qqzx")
    assert MissedSearch.objects.count() == 2                          # one address cannot fill the list
    MissedSearch.objects.create(text="weding", count=9)               # something that is found by now
    boss(client)
    page = client.get("/magazines/missedsearch/", HTTP_HOST="admin.localhost").content.decode()
    assert page.index("weding") < page.index("qwxzv blorf") and "Nothing" in page and ">Wedding<" in re.sub(r">\s+|\s+<", lambda m: m[0].strip(), page)
    row = MissedSearch.objects.get(text="weding")
    assert client.get(f"/magazines/missedsearch/{row.pk}/change/", HTTP_HOST="admin.localhost").status_code == 200
    assert client.get("/magazines/missedsearch/add/", HTTP_HOST="admin.localhost").status_code == 403
    MissedSearch.objects.filter(pk=row.pk).update(last_at=timezone.now() - timedelta(days=181))
    forget_old()
    assert not MissedSearch.objects.filter(pk=row.pk).exists() and MissedSearch.objects.count() == 2


def test_the_progress_page_moves_with_the_magazines_own_photos_and_words(client):
    pk = start(client)
    for i in range(3):
        send(client, pk, tiny(i), f"p{i}.jpg", text=f"Words {i}")
    client.post(f"/magazine/{pk}/build/")
    job = Job.objects.get(issue_id=pk)
    page = client.get(f"/job/{job.pk}/").content.decode()
    data = json.loads(re.search(r'id="scene-data"[^>]*>(.*?)</script>', page, re.S).group(1))
    assert len(data["photos"]) == 3 and data["words"][0] == "Summer" and {"Words 0", "Words 1", "Words 2"} <= set(data["words"]) and "data-stage=" in page
    assert all(client.get(url).status_code == 200 for url in data["photos"])


def test_the_moving_words_are_in_the_language_of_the_magazine(client, monkeypatch):
    from apps.jobs.views import scene
    from apps.magazines.languages import languages

    issue = Issue.objects.get(pk=start(client))
    issue.brief = {"occasion": "A celebration", "people": "Family, Friends: Ana: sora mea", "where_and_when": "Sibiu", "mood": "Warm"}
    for language in languages().values():
        issue.language = language.id
        assert scene(issue)["words"] == [issue.title, "Ana: sora mea", "Sibiu", *language.waiting]       # no English choices
        assert len(set(language.waiting)) == 11 and max(map(len, language.waiting)) <= 60


def test_the_menu_leads_to_every_magazine_and_to_shelves_for_someone(client):
    from apps.magazines.collections import collections, everyone

    page = client.get("/").content.decode()
    for door in ("Occasions", "For someone", "Themes", "Styles", "Christmas"):
        assert f">{door}<" in page
    covers = dict(re.findall(r'<a href="([^"]+)" data-cover="([^"]+)"', page))            # shown beside the links
    held = dict(re.findall(r'<a href="([^"]+)" data-holds="([^"]+)"', page))
    assert len(covers) == 27 and all(client.get(cover).status_code == 200 for cover in covers.values())
    assert set(held) == {f"/magazines/for/{who}/" for who in everyone()} and all(set(holds.split()) <= set(covers) for holds in held.values())
    slugs = {p["slug"] for g in collections() for p in g["pages"]}
    for slug in slugs:
        assert f'href="/magazines/{slug}/"' in page
    everything = client.get("/magazines/").content.decode()
    assert all(f'href="/magazines/{slug}/"' in everything for slug in slugs)
    for who, shelf in everyone().items():
        found = client.get(f"/magazines/for/{who}/").content.decode()
        assert f"<title>{shelf['title']} | " in found and found.count('<meta name="description"') == 1
        assert f'href="/magazines/for/{who}/"' in page.split("<footer")[1]
        assert shelf["name"] in found and all(f'href="/magazines/{slug}/"' in found for slug in shelf["slugs"])
        assert set(shelf["slugs"]) <= slugs
    assert client.get("/magazines/for/nobody/").status_code == 404
    for address in ("/", "/magazines/wedding/"):          # the templates can also be chosen by the person they are for
        tab = client.get(address).content.decode().split('id="by-someone"')[1].split("</section>")[0]
        assert all(f'href="/magazines/for/{who}/"' in tab for who in everyone())
        assert "data-look" not in tab
    assert 'href="/magazines/for/mum/">See all magazines for Mum' in client.get("/magazines/mothers-day/").content.decode()       # one gift, two pages
    assert 'href="/magazines/mothers-day/">See the Mother&#x27;s Day magazine' in client.get("/magazines/for/mum/").content.decode()


def test_a_tick_puts_the_written_captions_on_every_photo(client, issue):
    from apps.access.models import AICost
    def lines():
        issue.refresh_from_db()
        return {(u.first_page, e["slot"]): e["text"] for u in issue.units.all() for e in u.instance["elements"]
                if e["type"] == "text" and e["slot"].startswith("caption_") and e["text"]}
    address, page = f"/magazine/{issue.pk}/captions/", f"/magazine/{issue.pk}/"
    assert 'id="only-captions"' not in client.get(page).content.decode()         # there is nothing to show yet
    assert 'name="captions"' in client.get(page).content.decode()                # but it can be asked for with the story
    tell_story(client, issue)
    before, paid = lines(), AICost.objects.count()
    client.post(address, {"captions": "1"})
    every = lines()
    photos = sum(len(u.content["photos"]) for u in issue.units.all() if u.first_page > 1)
    assert len(before) < len(every) == photos and before.items() <= every.items() and errors(issue) == []
    assert AICost.objects.count() == paid and not issue.jobs.filter(status="queued").exists()         # already written
    assert 'name="captions" value="1" checked>' in client.get(page).content.decode() and 'id="only-captions"' in client.get(page).content.decode()
    place = next(p for p in every if p not in before)                            # one can be changed or taken off
    unit = issue.units.get(first_page=place[0])
    client.post(f"/magazine/{issue.pk}/text/{unit.pk}/", {"slot": place[1], "value": ""})
    assert place not in lines() and len(lines()) == len(every) - 1
    client.post(f"/magazine/{issue.pk}/undo/")
    assert lines() == every
    client.post(address)
    assert lines() == before


def test_captions_can_be_asked_for_before_the_story_is_written(client, issue):
    from apps.magazines.models import Issue
    assert Issue.objects.get(pk=start(client, story="1", captions="1")).edits == {"captions": True}
    assert Issue.objects.get(pk=start(client, story="1")).edits == {}
    client.post(f"/magazine/{issue.pk}/story/", {"asked": "1", "captions": "1"})
    work()
    issue.refresh_from_db()
    assert issue.story and issue.edits["captions"] is True
    client.post(f"/magazine/{issue.pk}/story/", {"asked": "1"})                  # without the tick they are taken off
    work()
    issue.refresh_from_db()
    assert issue.edits["captions"] is False


def test_the_admin_answers_only_on_its_own_subdomain(client):
    assert client.get("/admin/").status_code == 404
    login = client.get("/", HTTP_HOST="admin.localhost")
    assert login.status_code == 302 and login["Location"].startswith("/login/")
    assert "Chique Magazine admin" in client.get("/login/", HTTP_HOST="admin.localhost").content.decode()


def test_the_admin_dashboard_shows_the_figures_and_every_list_opens(client, issue):
    from django.contrib.auth.models import User
    client.force_login(User.objects.create_superuser("boss", "boss@example.test", "not-a-real-password-1"))
    home = client.get("/", HTTP_HOST="admin.localhost").content.decode()
    assert "mgd-kpi-value" in home and "AI spend, last 30 days" in home and issue.title in home
    for path in ("/magazines/issue/", "/magazines/unit/", "/library/photo/", "/jobs/job/", "/access/aicost/",
                 "/access/ratehit/", "/access/payment/", "/magazines/missedsearch/", "/magazines/country/", "/analysis/photoanalysis/", "/auth/user/"):
        assert client.get(path, HTTP_HOST="admin.localhost").status_code == 200, path


def test_the_admin_shows_what_every_job_and_magazine_cost(client, issue):
    from django.contrib.auth.models import User
    from apps.access import budget
    from apps.access.money import exact
    from apps.access.models import AICost
    tell_story(client, issue)
    job = issue.jobs.order_by("-created_at").first()
    texts = AICost.objects.filter(issue=issue, purpose=AICost.TEXT)
    assert texts.exists() and all(row.job_id == job.pk for row in texts)         # each request belongs to the job that made it
    AICost.objects.all().delete()
    issue.building = job
    budget.settle(budget.reserve(issue, AICost.PHOTO, 10, 10), 300_000, 0)
    budget.settle(budget.reserve(issue, AICost.TEXT, 10, 10), 0, 50_000)
    budget.release(budget.reserve(issue, AICost.TEXT, 10**4, 10))                # cost nothing
    issue.building = None
    budget.settle(budget.reserve(issue, AICost.TEXT, 10, 10), 200_000, 0)            # "Let us rewrite it": no job
    made, single = budget.micro_usd(300_000, 0) + budget.micro_usd(0, 50_000), budget.micro_usd(200_000, 0)
    assert exact(5633) == "£0.004" and exact(0) == "£0.000" and exact(171) == "<£0.001"
    client.force_login(User.objects.create_superuser("boss", "boss@example.test", "not-a-real-password-1"))
    def shown(path):
        return client.get(path, HTTP_HOST="admin.localhost").content.decode()
    for path in ("/", "/jobs/job/", f"/jobs/job/{job.pk}/change/", f"/magazines/issue/{issue.pk}/change/"):
        assert exact(made) in shown(path), path
    for path in ("/", "/magazines/issue/", f"/magazines/issue/{issue.pk}/change/"):
        assert exact(made + single) in shown(path), path
    assert f'field-pages">{sum(u.span for u in issue.units.all())}<' in re.sub(r'\s*(class="field-pages)[^>]*>\s*', r'\1">', shown("/magazines/issue/"))


def boss(client):
    from django.contrib.auth.models import User
    client.force_login(User.objects.create_superuser("boss", "boss@example.test", "not-a-real-password-1"))


def test_the_admin_shows_every_record_in_words_and_pictures(client, issue, settings):
    """No raw JSON anywhere, and every picture it asks for is there."""
    import re

    from apps.access.models import AICost
    from apps.analysis.models import PhotoAnalysis
    from apps.library.models import Photo
    from apps.magazines.models import Export
    tell_story(client, issue)
    issue.refresh_from_db()
    photo = Photo.objects.first()
    unit = issue.units.filter(span=2).first()
    issue.edits = {"texts": [{"id": "x", "design": issue.style_id, "role": "cover", "slot": "headline", "value": "<b>Mine</b>", "photo": None}],
                   "photos": {str(photo.pk): {"caption": "By the lake", "zoom": 1.4, "crop": {"x": .25, "y": .5}}},
                   "pins": [{"design": issue.style_id, "role": "opener", "slot": "hero", "asset": str(photo.pk)}]}
    issue.brief, issue.selection, issue.cover = {"occasion": "A trip: to Wales"}, [str(photo.pk)], str(photo.pk)
    issue.save()
    export = Export.objects.create(issue=issue, revision=1, filename="a.pdf", report={
        "counts": {"error": 0, "serious": 1, "warning": 0}, "findings": [{"code": "ppi", "severity": "serious", "message": "Too small here.", "page": 3, "element": "a"}],
        "facts": {"pages": 12, "file_mb": 4.2, "pages_with_ink": 12, "boxes_mm": [dict.fromkeys(("media_w", "media_h", "bleed_w", "bleed_h", "trim_w", "trim_h"), 210)],
                  "fonts": [{"name": "ABC+Inter", "embedded": True}], "image_colour_spaces": ["DeviceRGB"], "ppi_target": 300, "ppi_serious": 200}})
    job = issue.jobs.filter(status="done").first()
    boss(client)
    for path, wanted in ((f"jobs/job/{job.pk}", ["Pages made", "What the AI did with the photos", "Signs of life"]),
                         (f"magazines/issue/{issue.pk}", ["By the lake", "to Wales", "Zoom 1.4×", "&lt;b&gt;Mine&lt;/b&gt;", "Chosen for the cover", "Opener · Main photo", "The part that shows on the page"]),
                         (f"magazines/unit/{unit.pk}", ["How it looks", "Page size"]),
                         (f"magazines/revision/{issue.revisions.first().pk}", ["mgs-sketch", "Undo goes back to"]),
                         (f"magazines/export/{export.pk}", ["Too small here.", "DeviceRGB", "210 × 210 mm"]),
                         (f"analysis/photoanalysis/{PhotoAnalysis.objects.filter(state='done').first().pk}", ["Good for a cover", "mgs-marked"]),
                         (f"access/aicost/{AICost.objects.filter(state='settled').first().pk}", ["Sent to the AI", "The real cost of the request."]),
                         (f"library/photo/{photo.pk}", ["Measured here", "Centre of interest"])):
        page = client.get(f"/{path}/change/", HTTP_HOST="admin.localhost")
        html = page.content.decode()
        assert page.status_code == 200 and all(w in html for w in wanted), path
        assert "&quot;:" not in html.split('class="mgd mgs"')[1].split("<form")[0], path
        for src in set(re.findall(r'src="(/[^"]*/picture/[^"]*)"', html)):
            assert client.get(src, HTTP_HOST="admin.localhost").status_code == 200, src
    html = client.get(f"/magazines/issue/{issue.pk}/change/", HTTP_HOST="admin.localhost").content.decode()
    changed = html.split("mgs-changes")[1].split("</section>")[0]
    assert changed.count('<th scope="row">') == 1 and changed.count(f">{photo.name}</a>") == 1        # one line for all that was done to a photo
    for sheet in (settings.BASE_DIR / "static/css/admin").glob("*.css"):                                # an open comment swallows the rules after it
        text = re.sub(r"/\*.*?\*/", lambda m: "" if "{\n" not in m[0] else "OPEN", sheet.read_text("utf-8"), flags=re.S)
        assert "OPEN" not in text and "/*" not in text, sheet.name
    for path in ("magazines/revision", "magazines/export", "analysis/photoanalysis", "library/photo", "magazines/unit"):
        assert client.get(f"/{path}/", HTTP_HOST="admin.localhost").status_code == 200, path
    client.logout()
    assert client.get(f"/library/photo/{photo.pk}/picture/", HTTP_HOST="admin.localhost").status_code == 302


def test_a_job_is_cancelled_from_the_admin(client, issue):
    from apps.jobs import runner
    from apps.jobs.models import Job
    boss(client)

    def press(job, method="post"):
        return getattr(client, method)(f"/jobs/job/{job.pk}/cancel/", HTTP_HOST="admin.localhost")
    waiting = runner.enqueue("build", issue)
    assert "Cancel job" in client.get(f"/jobs/job/{waiting.pk}/change/", HTTP_HOST="admin.localhost").content.decode()
    assert press(waiting, "get").status_code == 405                             # never by following a link
    press(waiting)
    waiting.refresh_from_db()
    assert waiting.status == Job.CANCELLED and runner.claim() is None
    assert "Cancel job" not in client.get(f"/jobs/job/{waiting.pk}/change/", HTTP_HOST="admin.localhost").content.decode()
    # one in progress stops at its next step; the pages it had stay and nothing is reported as wrong
    runner.enqueue("build", issue)
    running, pages = runner.claim(), issue.units.count()
    press(running)
    running.refresh_from_db()
    assert running.cancel_requested and running.status == Job.RUNNING
    assert "Stopping..." in client.get(f"/jobs/job/{running.pk}/change/", HTTP_HOST="admin.localhost").content.decode()
    assert runner.run(running, heartbeat=False).status == Job.CANCELLED
    issue.refresh_from_db()
    assert pages and issue.units.count() == pages and issue.problem == ""
    # a magazine without pages says why it has none
    issue.units.all().delete()
    runner.enqueue("build", issue)
    running = runner.claim()
    press(running)
    runner.run(running, heartbeat=False)
    issue.refresh_from_db()
    assert "stopped" in issue.problem
    done = issue.jobs.filter(status=Job.DONE).first()
    if done:
        press(done)
        done.refresh_from_db()
        assert done.status == Job.DONE and not done.cancel_requested


def test_through_a_tunnel_the_admin_answers_at_admin(client, settings):
    settings.TUNNELS = [".ngrok-free.dev"]
    tunnel = "someone.ngrok-free.dev"
    login = client.get("/admin/", HTTP_HOST=tunnel)
    assert login.status_code == 302 and login["Location"].startswith("/admin/login/")
    assert client.get("/", HTTP_HOST=tunnel).status_code == 200
    settings.TUNNELS = []
    assert client.get("/admin/", HTTP_HOST=tunnel).status_code == 404


# --- photos made smaller in the browser keep their moment of capture ---------------------------------------------------

def test_a_photo_made_smaller_in_the_browser_keeps_the_moment_it_was_taken(client):
    from apps.library.models import Photo

    pk = start(client)
    assert send(client, pk, tiny(1), "a.jpg", taken="2023:07:14 16:05:09").status_code == 201
    assert Photo.objects.get(original_name="a.jpg").captured_at.isoformat() == "2023-07-14T16:05:09+00:00"
    for n, odd in enumerate(("yesterday", "1970:01:01 00:00:00", "2999:01:01 00:00:00")):   # not believable: none
        assert send(client, pk, tiny(20 + n), f"odd{n}.jpg", taken=odd).status_code == 201
        assert Photo.objects.filter(original_name=f"odd{n}.jpg").first().captured_at is None


def test_the_date_inside_the_photo_comes_before_the_one_sent_beside_it(client):
    from apps.library.models import Photo

    image, exif = Image.open(io.BytesIO(tiny(9))), Image.Exif()
    exif.get_ifd(0x8769)[0x9003] = "2021:05:01 10:00:00"
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", exif=exif)
    assert send(client, start(client), buffer.getvalue(), "inside.jpg", taken="2023:07:14 16:05:09").status_code == 201
    assert Photo.objects.get(original_name="inside.jpg").captured_at.year == 2021


def _public(client):
    import re

    found = re.findall("<loc>http://testserver([^<]+)</loc>", client.get("/sitemap.xml").content.decode())
    return [*found, "/sign-in/", "/sign-up/"]


def test_every_public_page_tells_search_engines_and_shared_links_what_it_is(client, settings):
    import json
    import re
    from html import unescape

    from apps.magazines.collections import collections, everyone
    from apps.magazines.legal import PAGES
    from apps.marketing.models import MarketingSettings

    MarketingSettings.objects.update_or_create(pk=1, defaults={"indexed": True})
    settings.PUBLIC_SITE_URL = ""
    paths = _public(client)
    assert len(paths) == len(set(paths)) == 4 + sum(len(g["pages"]) for g in collections()) + len(everyone()) + len(PAGES) + 2
    titles, descriptions = set(), set()
    for path in paths:
        reply = client.get(path)
        assert reply.status_code == 200, path
        head = reply.content.decode().split("</head>")[0]
        (title,), (description,) = re.findall("<title>(.*?)</title>", head), re.findall('<meta name="description" content="([^"]+)">', head)
        titles.add(title), descriptions.add(description)
        assert title.endswith(" | Chique Magazine") and 50 <= len(unescape(description)) <= 165, (path, len(unescape(description)))
        assert f'<link rel="canonical" href="http://testserver{path}">' in head and "noindex" not in head
        assert 'property="og:title"' in head and f'property="og:url" content="http://testserver{path}"' in head
        picture = re.search('property="og:image" content="http://testserver([^"]+[.]jpg)"', head)[1]
        assert client.get(picture).status_code == 200, picture
        for data in re.findall(r'<script type="application/ld\+json">(.*?)</script>', head):
            assert json.loads(data)["@context"] == "https://schema.org"
    assert len(titles) == len(descriptions) == len(paths)
    assert "Personalised Photo Magazine from Your Photos | Chique Magazine" in titles
    home = client.get("/").content.decode()
    assert '"@type": "Organization"' in home and "Ola Technologies Ltd" in home.split("</head>")[0]
    assert '"@type": "BreadcrumbList"' in client.get("/magazines/wedding/").content.decode()


def test_search_engines_are_kept_to_the_public_pages_at_the_public_address(client, settings):
    from apps.marketing.models import MarketingSettings

    MarketingSettings.objects.update_or_create(pk=1, defaults={"indexed": True})
    settings.PUBLIC_SITE_URL = "https://www.example.com"
    robots = client.get("/robots.txt")
    assert robots["Content-Type"].startswith("text/plain") and "Sitemap: https://www.example.com/sitemap.xml" in robots.content.decode()
    assert "Disallow: /magazine/\n" in robots.content.decode() and "Disallow: /magazines" not in robots.content.decode()
    assert '<link rel="canonical" href="https://www.example.com/magazines/wedding/">' in client.get("/magazines/wedding/?utm=1").content.decode()
    settings.PUBLIC_SITE_URL, settings.TUNNELS, settings.ALLOWED_HOSTS = "", [".ngrok.dev"], ["*"]
    shared = client.get("/", HTTP_HOST="me.ngrok.dev").content.decode()
    assert 'content="noindex"' in shared and 'property="og:image" content="https://me.ngrok.dev/static/' in shared


def test_until_the_switch_is_on_search_engines_are_asked_to_leave_every_page_out(client, settings):
    from apps.marketing.models import MarketingSettings

    settings.PUBLIC_SITE_URL = "https://www.example.com"
    assert MarketingSettings.get().indexed is False                       # off until someone turns it on
    for path in ("/", "/magazines/wedding/", "/help/"):
        assert '<meta name="robots" content="noindex">' in client.get(path).content.decode().split("</head>")[0], path
    robots = client.get("/robots.txt").content.decode()
    assert "Sitemap:" not in robots and "Disallow: /\n" not in robots    # still read, so that the noindex is seen
    MarketingSettings.objects.filter(pk=1).update(indexed=True)
    assert "noindex" not in client.get("/magazines/wedding/").content.decode().split("</head>")[0]
    assert "Sitemap: https://www.example.com/sitemap.xml" in client.get("/robots.txt").content.decode()


def test_the_browser_has_an_icon(client):
    import re

    icons = re.findall(r'<link rel="(?:icon|apple-touch-icon)" href="([^"]+)"', client.get("/").content.decode())
    assert len(icons) == 3 and all(client.get(icon).status_code == 200 for icon in icons)


def test_each_magazine_says_something_of_its_own_beside_its_pages(client):
    from apps.magazines.collections import collections

    pages = [p for g in collections() for p in g["pages"]]
    texts = [text for p in pages for _, text in p["inside"]]
    assert len(texts) == len(set(texts)) and all(5 <= len(p["inside"]) <= {"wedding": 21, "birthday": 5}.get(p["slug"], 7) for p in pages)    # Wedding: every spread of its own, its light pages too; Birthday: every spread of its example
    for page in pages:
        shown = client.get(f"/magazines/{page['slug']}/").content.decode()
        assert "Look inside" not in shown and '<dialog class="look"' not in shown and "pages, up to" not in shown
        begins = shown.count(f'look={page["slug"]}">Make your {page["name"]} magazine'.replace("'", "&#x27;"))
        assert (begins, shown.count('class="button soon">Coming soon'), "Free to start." in shown) == ((2, 0, True) if page.get("open") else (0, 2, False))
        tongues = re.findall(r'<a href="\?in=(\w+)#inside"', shown)      # with its pages in other languages, a list of them
        assert tongues in ([], ["en", "fr", "de", "es", "ro"]) and 'id="inside"' in shown
        assert ('<a class="button" href="#inside">Inside the magazine</a>' in shown) == (not tongues)
        name = page["name"].replace("'", "&#x27;")
        assert f'{name} · Example cover.' in shown and "Example magazine" not in shown          # the example said once, at the cover
        assert shown.count('class="inside') == len(page["inside"]) and "Lorem" not in shown and "Maecenas" not in shown


def test_inside_the_magazine_shows_the_example_pages_in_the_language_chosen(client):
    import re

    pictures = lambda address: re.findall(r'<img src="(/example/[^"]+|/[^"]*\?look=wedding[^"]*)"', client.get(address).content.decode())
    english = pictures("/magazines/wedding/")
    assert english and not any("in=" in p for p in english) and pictures("/magazines/wedding/?in=xx") == english
    for tongue in ("fr", "de", "es", "ro"):
        shown = pictures(f"/magazines/wedding/?in={tongue}")
        assert len(shown) == len(english) and all(f"&amp;in={tongue}&amp;" in p for p in shown)
        page = client.get(shown[1].replace("&amp;", "&"))                      # the first one, 02, is a photo without words
        assert page.status_code == 200 and b"".join(page.streaming_content) != b"".join(client.get(english[1].replace("&amp;", "&")).streaming_content)
    assert "canonical" in (page := client.get("/magazines/wedding/?in=fr").content.decode()) and 'rel="canonical" href="http://testserver/magazines/wedding/"' in page
    assert client.get("/magazines/travel/?in=fr").status_code == 200           # it has none: its own pages, and no list


def test_my_magazines_are_listed_in_the_menu_from_the_first_one(client, settings):
    from django.test import Client

    settings.LOCAL_FOLDERS = False
    empty = client.get("/").content.decode()
    assert 'class="unroll"' not in empty and 'id="my-list"' not in empty and '<a class="mine"' in empty
    made = [client.post("/new/create/", {"title": title, "design": "starter_modern"}).json()["id"] for title in ("Nora", "Tom & Ana")]
    for path in ("/", "/magazines/wedding/"):
        page = client.get(path).content.decode()
        for pk in made:                                     # beside Sign in, and behind the plus on a phone
            assert page.split("<main>")[0].count(f'href="/magazine/{pk}/"') == 2
        assert "Tom &amp; Ana" in page and 'class="unroll"' in page and 'id="my-menu"' in page
    assert made[0] not in Client().get("/").content.decode()


def test_a_magazine_is_changed_from_the_edit_list(client, issue):
    """More photos straight from their button (the words are changed on the pages, and soon in a spread's chat); writing the
    inside pages only while there is no story; the cover's lines in the Cover panel."""
    from apps.magazines.models import Issue

    for story in (False, True):
        Issue.objects.filter(pk=issue.pk).update(story=story)
        page = client.get(f"/magazine/{issue.pk}/").content.decode()
        assert "edit-list" not in page and "Words &amp; photos" not in page
        assert '<button type="button" class="cover-open" id="add"><span class="wide">Add more photos</span><span class="narrow">Photos</span></button>' in page
        assert ('id="tell"' in page) is (not story) and page.count(f'action="/magazine/{issue.pk}/story/"') == 1
        assert page.count('id="add"') == page.count('id="adding"') == 1
        assert '<span class="wide">Cover style</span><span class="narrow">Cover</span></button>' in page and 'aria-controls="cover-panel"' in page
        side = page.split('id="cover-panel"')[1].split("</aside>")[0]  # Cover: its own panel, beside the pages and made like it
        assert '<aside class="spreads cover-panel"' in page and page.index('id="cover-panel"') < page.index('id="spreads"')
        heads = side.split('class="cover-heads"')[1].split('class="cover-choices"')[0]   # the three lines, always at the top
        assert heads.index("Cover colours") < heads.index("Cover barcode") and heads.index('type="checkbox"') < heads.index("Cover barcode")
        assert heads.count('name="cover-view"') == 1 + heads.count("Cover layout")       # one of the two, chosen as a radio
        assert 'value="colour-list" checked' in heads and 'id="colour-list"' in side and 'aria-label="Cover colours">' in side
        assert 'id="barcode-on"' in side and 'type="checkbox"' in side and "<select" not in side and 'id="cover-lines"' in heads
        assert re.search(r'<input type="radio" name="colours" value="[^"]*" checked><span>Automatic</span>', side)   # the chosen one ticked
    issue.units.all().delete()                              # nothing to change yet: photos can still be added
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert page.count('id="add"') == page.count('id="adding"') == 1 and "edit-list" not in page


@pytest.mark.django_db(transaction=True)
def test_one_magazine_never_has_two_running_jobs():
    from apps.jobs.runner import claim

    issues = [Issue.objects.create(origin="upload", title=str(i)) for i in range(2)]
    for issue in issues:
        for kind in ("build", "export", "build"):
            Job.objects.create(kind=kind, issue=issue)
    results = together(lambda i: claim(), 6)
    taken = [r for r in results if r]
    assert not [r for r in taken if isinstance(r, Exception)]
    assert len(taken) == 2 and {j.issue_id for j in taken} == {i.pk for i in issues}
    taken[0].status = "done"
    taken[0].save()
    assert claim().issue_id == taken[0].issue_id and claim() is None


def test_the_database_itself_refuses_a_second_running_job():
    from django.db import IntegrityError, transaction

    issue = Issue.objects.create(origin="upload", title="x")
    Job.objects.create(kind="build", issue=issue, status="running")
    with pytest.raises(IntegrityError), transaction.atomic():
        Job.objects.create(kind="export", issue=issue, status="running")
    Job.objects.create(kind="scan", status="running")
    Job.objects.create(kind="scan", status="running")                # jobs of no magazine do not stand in each other's way


# --- print files -----------------------------------------------------------------------------------------------

def test_print_files_with_the_same_name_do_not_replace_each_other(client, settings, monkeypatch):
    from apps.jobs import handlers
    from apps.jobs.runner import run
    from apps.library.expiry import delete_magazine

    one, two = make(client, 7), make(client, 7, seed=60)
    Issue.objects.update(access="unlocked", unlocked_product="standard")
    now = timezone.now()
    jobs = [Job.objects.create(kind="export", issue=i) for i in (one, two)]
    Job.objects.update(created_at=now)
    for job in jobs:
        job.refresh_from_db()
        assert run(job, heartbeat=False).status == "done", job.error
    files = [settings.OUTPUT_DIR / i.exports.get().filename for i in (one, two)]
    assert files[0] != files[1] and all(f.exists() for f in files)
    reply = client.get(f"/pdf/{one.exports.get().pk}/")
    assert b"".join(reply.streaming_content).startswith(b"%PDF")
    assert f'filename="Summer-{timezone.localtime(now):%Y-%m-%d}.pdf"' in reply["Content-Disposition"]
    assert run(jobs[0], heartbeat=False).status == "done" and one.exports.count() == 1      # again after an interruption: the same file
    delete_magazine(one)
    assert not files[0].exists() and files[1].exists()

    three = Issue.objects.create(origin="upload", title="x")          # a name from before, shared by two records
    three.exports.create(revision=1, filename=files[1].name)
    delete_magazine(three)
    assert files[1].exists()


# --- other addresses -------------------------------------------------------------------------------------------

def test_online_only_the_public_address_and_its_admin_are_answered(tmp_path, settings):
    import os
    import subprocess
    import sys

    code = """
import django
django.setup()
from django.conf import settings
from django.core.management import call_command
from django.test import Client
call_command("migrate", verbosity=0)
get = lambda host: Client(raise_request_exception=False).get("/sign-up/", HTTP_HOST=host, secure=True).status_code
print(get("www.example.com"), get("evil.example.com"), get("example.org"), Client().get("/login/", HTTP_HOST="admin.example.com", secure=True).status_code)
for origin in ("https://www.example.com", "https://evil.com"):
    c = Client(enforce_csrf_checks=True)
    c.get("/sign-up/", HTTP_HOST="www.example.com", secure=True)
    token = c.cookies[settings.CSRF_COOKIE_NAME].value
    print(c.post("/sign-up/", {"email": "x", "password": "y", "csrfmiddlewaretoken": token}, HTTP_HOST="www.example.com", HTTP_ORIGIN=origin).status_code)
"""
    env = os.environ | {"DJANGO_SETTINGS_MODULE": "config.settings", "DEBUG": "0", "PUBLIC_SITE_URL": "https://www.example.com/", "DATABASE_URL": "",
                        "PYTHONPATH": str(settings.BASE_DIR)} | {n: str(tmp_path / n) for n in ("WORKING_DIR", "IMPORT_ROOT", "OUTPUT_DIR", "UPLOAD_ROOT")}
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, cwd=settings.BASE_DIR)
    assert done.stdout.split() == ["200", "400", "400", "200", "422", "403"], done.stdout + done.stderr


# --- the cover and the working copies ----------------------------------------------------------------------------

def test_the_chosen_cover_is_used_without_a_story(client):
    pk = start(client, story="")
    for i in range(9):
        assert send(client, pk, tiny(i), f"p{i}.jpg", **({"cover": "1"} if i == 6 else {})).status_code == 201
    client.post(f"/magazine/{pk}/build/")
    work()
    issue = Issue.objects.get(pk=pk)
    assert not issue.story and Photo.objects.get(pk=used(issue)[0]).name == "p6.jpg"
    page = client.get(f"/magazine/{start(client)}/make/").content.decode()
    assert page.index('id="cover"') > page.index('id="brief"') and "data-ask=\"cover\"" not in page


def test_older_jpeg_working_copies_are_still_read(client):
    from apps.library.importer import derived_path, working_copy

    issue = make(client, 7)
    for photo in Photo.objects.all():
        new = derived_path(photo.pk, "proxy")
        Image.open(new).save(new.with_suffix(".jpg"))
        new.unlink()
        assert working_copy(photo.pk).suffix == ".jpg"
    photo = Photo.objects.first()
    url = f"/magazine/{issue.pk}/photos/{photo.pk}.jpg?size=large"
    reply = client.get(url)
    assert reply.status_code == 200 and reply["Content-Type"] == "image/jpeg" and b"".join(reply.streaming_content)[:2] == b"\xff\xd8"
    switch(client, issue, design="starter_modern")
    copy = working_copy(photo.pk)
    client.post(f"/magazine/{issue.pk}/delete/")
    assert not copy.exists()


def test_the_home_page_sells_the_pdf_and_both_magazines_at_one_price_everywhere(client, db):
    page = client.get("/").content.decode()
    prices = page[page.index('class="prices"'):page.index("</ul>", page.index('class="prices"'))]
    assert re.findall(r'<h3 class="even" aria-label="([^"]+)"', prices) == ["PDF", "Standard Magazine", "Premium Magazine"]
    assert re.findall(r"£[0-9.]+", prices) == ["£9.90", *(p.price for p in catalogue().products)]
    assert "hardcover" not in page.lower()


def test_the_letters_of_a_heading_are_spaced_by_eye():
    from apps.rendering import optical
    from apps.rendering.text import advances

    def look(text, font, tracking=0):
        """(white, nearest distance) of every pair, as the font has it and as it becomes"""
        kern = [a - advances(c, font)[0] for a, c in zip(advances(text, font), text)]
        new = optical.spacing(text, 500, font, tracking)
        assert len(new) == len(text)
        pairs = {text[i:i + 2]: (i, optical._pair(font, 500, *text[i:i + 2])) for i in range(len(text) - 1)}
        return [{k: (p[0] + by[i], optical._distance(p[1], by[i] + tracking)) for k, (i, p) in pairs.items()} for by in (kern, new)]

    for font in ("DMSerifDisplay-Italic", "IBMPlexSerif-Italic", "Spectral-Italic"):
        before, after = look("TRAVEL", font)
        assert after["AV"][0] < before["AV"][0] - 0.04                       # A and V come closer
        assert before["RA"][1] < 0.03 and after["RA"][1] > 0.04              # R and A no longer touch
    for font in ("DMSerifDisplay-Regular", "BarlowCondensed-ExtraBold", "AlegreyaSans-Bold"):
        before, after = look("TRAVEL", font)
        assert after["AV"][0] <= before["AV"][0] + 0.001                     # already close: not pulled apart
    for font, tracking in (("BarlowCondensed-ExtraBold", -0.01), ("BarlowCondensed-ExtraBold", 0.02), ("DMSerifDisplay-Regular", 0.06)):
        before, after = look("LAURA", font, tracking)
        assert after["UR"][1] < before["UR"][1] + 0.01                       # straight sides do not drift apart beside L and A
    before, after = look("Prices", "BodoniModa")
    spread = lambda pairs: max(w for w, _ in pairs.values()) - min(w for w, _ in pairs.values())
    assert spread(after) < spread(before) / 2
    assert optical.spacing("") == [] and optical.spacing("A") == [0.0] and len(optical.spacing("a  b, é - Ă'ș")) == 13


def test_the_title_of_a_cover_is_spaced_by_eye_in_every_look(client):
    from apps.magazines import looks
    from apps.rendering.text import advances, lay_out, placed, width_pt

    assert all(looks.masthead(look)["even"] for look in looks.looks())
    font = "IBMPlexSerif-Regular"
    assert placed("TRAVEL", font) == advances("TRAVEL", font) != placed("TRAVEL", font, 0.04, True)
    wide = width_pt("TRAVEL", font, 100, 0.04, True)
    assert wide != width_pt("TRAVEL", font, 100, 0.04)
    right = lay_out("TRAVEL", font, 100, 100, 0.04, 300, 100, align="right", even=True).lines[0]
    assert abs(right.x_mm + wide * 25.4 / 72 - 300) < 0.01                   # what is measured is what is drawn

    reply = client.get("/new/title.json", {"look": "travel", "title": "Laura"}).json()
    assert reply["text"] == "LAURA" and reply["advances"] == list(placed("LAURA", "BarlowCondensed-ExtraBold", 0.02, True))
    assert client.get("/new/title.json", {"look": "travel", "title": "日本"}).json()["advances"] == []     # the browser finds another font
    bold, reply = looks.masthead("bold"), client.get("/new/title.json", {"look": "bold", "title": "Laura"}).json()
    assert reply["advances"] == list(placed(reply["text"], bold["font"], bold["tracking"], True))      # every look, also those once left out
    assert '"letters": "/new/title.json"' in client.get("/new/?look=wedding").content.decode()


def test_the_first_page_shows_what_one_can_do_with_a_magazine(client, settings):
    page = client.get("/").content.decode()
    part = page[page.index('aria-labelledby="care"'):page.index('class="landscape"')]
    assert page.index('id="prices"') < page.index('id="care"') and "27 magazines" in part and "each with a cover of its own" in part
    assert "if you want us to" in part and part.index("What we do") < part.index("Write your story") < part.index("What you can do") < part.index("Reword a text") and "Let us" not in part and " AI" not in part
    for src in re.findall(r'(?:src|data-film)="([^"]+)"', part):
        assert client.get(src).status_code == 200, src
    films = re.findall(r'data-film="[^"]*/(\w+)\.mp4', part)
    assert films == ["check", "chat", "text", "move", "swap", "layouts", "order", "add", "undo", "cover", "share"] and "<video" not in part    # a phone loads none of them
    from apps.magazines.brief import VOICES

    # before the story only names, place and date are asked, and how it reads; the rest is told in the chat of each spread
    assert 'data-ask="details"' in part and all(f'data-voice="{v["id"]}"' in part for v in VOICES) and re.findall(r'data-scene="(\w+)"', part) == ["flight", "telling"]
    assert part.index("Check every page") < part.index("What you can do") < part.index("Tell us about these pages") < part.index("Choose another layout") and "written again" not in part
    script = (settings.BASE_DIR / "static" / "care.js").read_text("utf-8")
    for name in re.findall(r'"((?:fly|loose)-\w+|spread)"', script):
        assert (settings.BASE_DIR / "static" / "care" / f"{name}.webp").exists(), name
    steps = page[page.index('id="steps"'):]
    assert page.count('href="#how">How it works</a>') == 1 and page.index("Choose where it starts") < page.index('id="how"') < page.index("See how it comes together")    # beside the red button, to the steps it shows
    assert steps.index('class="steps"') < steps.index("the print shop you choose") < steps.index("Start your magazine for free")
    settings.AI = settings.AI | {"provider": "off"}
    page = client.get("/").content.decode()
    assert "if you want us to" not in page and "another version" not in page and "written again" not in page and "Write your story" not in page and "write, if" not in page        # nothing is promised that is switched off
    assert "Tell us about these pages" not in page and "can’t show" not in page and "shorten it" not in page and "Names are spelled" not in page and "Check every page" in page


def test_no_comment_of_a_template_reaches_the_page(settings):
    """Django hides {# ... #} only when it stands on one line; longer ones need the comment tag."""
    for path in (settings.BASE_DIR / "templates").rglob("*.html"):
        for line in path.read_text("utf-8").splitlines():
            assert line.count("{#") == line.count("#}"), (path.name, line[:80])


def test_a_page_is_asked_for_again_and_its_files_are_not_refused(client):
    from django.core.servers.basehttp import WSGIServer

    assert client.get("/")["Cache-Control"] == client.get("/help/")["Cache-Control"] == "no-cache"
    assert WSGIServer.request_queue_size >= 128                     # through a tunnel a page opens dozens of connections at once
