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


def start(client, design="editorial_classic", **more):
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
    client.post(f"/magazine/{issue.pk}/unlock/", {"action": "start", "product": product})
    issue.refresh_from_db()
    assert issue.access == "checkout_pending"
    client.post(f"/magazine/{issue.pk}/unlock/", {"action": "pay"})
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
    for design in ("modern_visual", "editorial_classic", "modern_visual"):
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


@pytest.mark.parametrize("fields", [{"x": "2", "y": "0", "zoom": "1"}, {"x": "nan", "y": "0", "zoom": "1"}, {"x": ".5", "y": ".5", "zoom": "9"},
                                    {"asset": "nonsense"}, {}])
def test_4_impossible_positions_are_refused(client, issue, fields):
    unit = unit_of(issue, "story")
    assert client.post(f"/magazine/{issue.pk}/photo/{unit.pk}/", {"slot": "hero"} | fields).status_code == 422


def test_4_changes_travel_between_templates_and_come_back(client, issue):
    story = unit_of(issue, "story")
    url = f"/magazine/{issue.pk}"
    client.post(f"{url}/text/{story.pk}/", {"slot": "headline", "value": "Our own words"})
    client.post(f"{url}/text/{story.pk}/", {"slot": "kicker", "value": "Only in Classic"})
    asset = story.content["photos"]["hero"]["asset_id"]
    client.post(f"{url}/photo/{story.pk}/", {"slot": "hero", "x": "0.55", "y": "0.45", "zoom": "1.3"})
    switch(client, issue, design="modern_visual")
    everywhere = [t for u in issue.units.all() for t in u.content["texts"].values()]
    assert everywhere.count("Our own words") == 1 and "Only in Classic" not in everywhere
    placed = [p for u in issue.units.all() for p in u.content["photos"].values() if p["asset_id"] == asset]
    assert placed[0]["zoom"] == 1.3
    switch(client, issue, design="editorial_classic")
    texts = unit_of(issue, "story").content["texts"]
    assert (texts["headline"], texts["kicker"]) == ("Our own words", "Only in Classic")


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
    client.post(f"/magazine/{issue.pk}/photo/{unit.pk}/", {"slot": "hero", "x": ".5", "y": ".5", "zoom": "1.3"})
    assert "warning" in tag()
    client.post(f"/magazine/{issue.pk}/photo/{unit.pk}/", {"slot": "hero", "x": ".5", "y": ".5", "zoom": "2"})
    assert "serious" in tag() and "pixels per inch" not in page()


# 6. the free limit --------------------------------------------------------------------------

@pytest.fixture
def small_limit(monkeypatch):
    monkeypatch.setattr(catalogue(), "free_photos", 8)


def test_6_the_configured_free_limit_is_fifty():
    assert catalogue().free_photos == 50


def test_6_more_than_the_limit_is_refused_even_after_repeating(client, small_limit):
    issue = make(client, 8)
    for _ in range(3):
        reply = send(client, issue.pk, tiny(50))
        assert reply.status_code == 409 and "Unlock Premium" in reply.json()["error"]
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

def test_7_premium_keeps_everything_and_analyses_only_what_is_new(client, small_limit):
    issue = make(client, 8)
    story = unit_of(issue, "story")
    client.post(f"/magazine/{issue.pk}/text/{story.pk}/", {"slot": "headline", "value": "Kept"})
    assert client.get(f"/magazine/{issue.pk}/unlock/").status_code == 302          # needs an account first
    client.post("/sign-up/", {"email": "reader@example.com", "password": "correct-horse-9"})
    issue.refresh_from_db()
    assert issue.owner.username == "reader@example.com"                             # the magazine moved into it
    assert send(client, issue.pk, tiny(200)).status_code == 409
    client.post(f"/magazine/{issue.pk}/unlock/", {"action": "start", "product": "premium"})
    assert send(client, issue.pk, tiny(200)).status_code == 409                     # pending is not paid
    client.post(f"/magazine/{issue.pk}/unlock/", {"action": "pay"})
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


# 8. sizes and bleed ----------------------------------------------------------------------------

@pytest.mark.parametrize("design", ["editorial_classic", "modern_visual"])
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
    few, many = make(client, 9, pages="36"), make(client, 30, seed=20)
    assert few.page_count == 12 < many.page_count <= 36
    page = client.get(f"/magazine/{few.pk}/").content.decode() + client.get("/new/").content.decode()
    assert 'name="pages"' not in page and "36 pages</option>" not in page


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
    assert report["photo"]["requests"] == 16 and report["text"]["requests"] == 1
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


@pytest.mark.parametrize("design", ["editorial_classic", "modern_visual"])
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
    fields = {"title": "x", "design": "modern_visual", "product": "standard"}
    assert [client.post("/new/create/", fields).status_code for _ in range(3)] == [201, 201, 403]
    challenge = client.session["challenge"]
    assert client.post("/human/", {"answer": "wrong"}).status_code == 403
    client.post("/new/create/", fields)
    challenge = client.session.get("challenge", challenge)
    answer = next(str(n) for n in range(10**6) if int(sha256(f"{challenge['nonce']}:{n}".encode()).hexdigest(), 16) >> (256 - challenge["bits"]) == 0)
    client.post("/human/", {"answer": answer})
    assert client.session["human_until"] and client.post("/new/create/", fields).status_code == 429


def test_the_address_is_a_separate_signal(settings):
    settings.RATE_LIMITS = settings.RATE_LIMITS | {"create": (100, 2)}
    settings.CHALLENGE_AT = 1
    fields = {"title": "x", "design": "modern_visual", "product": "standard"}
    assert [Client().post("/new/create/", fields).status_code for _ in range(3)] == [201, 201, 429]
    assert Client(REMOTE_ADDR="10.0.0.9").post("/new/create/", fields).status_code == 201


def test_abandoned_projects_expire_but_folders_never(client, issue, settings):
    old, kept = make(client, 7), make(client, 7, seed=60)
    Issue.objects.filter(pk__in=[old.pk, issue.pk]).update(updated_at=timezone.now() - timedelta(days=30))
    assert purge() == 1
    assert not (settings.UPLOAD_ROOT / str(old.pk)).exists() and (settings.UPLOAD_ROOT / str(kept.pk)).exists()
    assert Issue.objects.filter(pk=issue.pk).exists() and len(list((settings.IMPORT_ROOT / "Țărm").iterdir())) == 16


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


# --- lorem ipsum --------------------------------------------------------------------------------------------

def shown_texts(issue):
    return {(u.content["role"], e["slot"]): e["text"] for u in issue.units.all() for e in u.instance["elements"] if e["type"] == "text"}


@pytest.fixture
def without_ai(client, settings):
    settings.AI = settings.AI | {"provider": "off"}
    return make(client, 14)


@pytest.mark.parametrize("design", ["editorial_classic", "modern_visual"])
def test_the_preview_shows_lorem_ipsum_where_nothing_was_written(client, without_ai, design):
    issue = without_ai
    switch(client, issue, design=design)
    texts = shown_texts(issue)
    assert "orem ipsum" in texts["cover", "headline"] and texts["story", "body"] and texts["cover", "masthead"].lower() == "summer"
    assert errors(issue) == []


def test_own_words_take_the_place_of_lorem_ipsum_and_removed_ones_stay_away(client, without_ai):
    issue, story = without_ai, unit_of(without_ai, "story")
    client.post(f"/magazine/{issue.pk}/text/{story.pk}/", {"slot": "headline", "value": "Our own words"})
    client.post(f"/magazine/{issue.pk}/text/{story.pk}/", {"slot": "standfirst", "value": ""})
    for _ in range(2):
        texts = shown_texts(issue)
        assert texts["story", "headline"] == "Our own words" and ("story", "standfirst") not in texts
        switch(client, issue)


def test_pages_with_lorem_ipsum_say_it_is_not_printed(client, without_ai):
    issue = without_ai
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert 0 < page.count("Sample text. Not printed.") <= sum(u.span for u in issue.units.all() if u.content["placeholder"])
    unit = unit_of(issue, "story")
    for slot in unit.content["placeholder"]:
        client.post(f"/magazine/{issue.pk}/text/{unit.pk}/", {"slot": slot, "value": "Ours"})
    after = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert after.count("Sample text. Not printed.") < page.count("Sample text. Not printed.")


def test_lorem_ipsum_is_never_printed(client, without_ai, settings):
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
    pools = placeholder.HEADLINES + placeholder.STANDFIRSTS + placeholder.CAPTIONS + placeholder.QUOTES + [b[:30] for b in placeholder.BODY]
    flat = " ".join(printed.split()).lower()
    assert [p for p in pools if p.lower() in flat] == [] and "our own words" in flat and "not printed" not in flat
    assert any("Lorem ipsum was left out" in f["message"] for f in record.report["findings"])
    assert list(issue.units.values_list("instance", flat=True)) == before           # the preview keeps it


# --- generated story ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("design", ["editorial_classic", "modern_visual"])
def test_the_story_fills_every_place_as_it_is_in_the_magazine(client, issue, design):
    switch(client, issue, design=design)
    lorem = {(u.content["role"], s): t for u in issue.units.all() for s, t in u.content["placeholder"].items()}
    looked = paid()
    tell_story(client, issue)
    shown = shown_texts(issue)
    assert paid("Story") == 1 and paid() == looked and errors(issue) == []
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
    switch(client, issue, design="modern_visual")
    switch(client, issue, design="editorial_classic")
    switch(client, issue, design="modern_visual")
    assert paid("Story") == 2 and paid() == 16
    tell_story(client, issue)                                       # asked again: written again
    assert paid("Story") == 3


def test_undo_takes_the_story_back(client, issue):
    tell_story(client, issue)
    client.post(f"/magazine/{issue.pk}/undo/")
    issue.refresh_from_db()
    assert not issue.story and "orem ipsum" in shown_texts(issue)["cover", "headline"]


def test_without_budget_the_places_keep_lorem_ipsum(client, issue, settings):
    settings.AI_BUDGET = settings.AI_BUDGET | {"free_daily": 0}
    tell_story(client, issue)
    assert "orem ipsum" in shown_texts(issue)["cover", "headline"] and any("generate the story again" in n for n in issue.notes)


# --- words for a photograph ---------------------------------------------------------------------------------------

LONG = "We left the car by the gate and walked until the path ended. " * 5


@pytest.mark.parametrize("design", ["editorial_classic", "modern_visual"])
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
        if template.kind != "cover":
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


def test_the_story_speaks_in_the_first_person_and_does_not_describe_pictures():
    notes = ["Two adults stand on grass."]
    text = "We stood on the grass. The scene keeps to soft daylight. The adults look down. Two adults stand on grass."
    assert writer.own_voice(text, notes) == "We stood on the grass."
    assert "first person" in writer.WRITE and "first person" in writer.REWRITE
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
    assert client.post("/new/create/", {"title": "x", "design": "modern_visual", "product": "standard", "language": "xx"}).status_code == 422
    assert client.post("/new/create/", {"title": "Seventeen letters", "design": "modern_visual", "product": "standard"}).status_code == 422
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


def test_the_magazine_page_has_no_notices_and_no_template_or_product_switch(client, issue):
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert 'name="design"' not in page and 'name="product"' not in page and 'class="notice"' not in page
    assert 'id="language"' not in page and 'id="add"' in page


def test_lorem_ipsum_stands_in_the_field_as_on_the_page(client, issue):
    import re

    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    shown = re.findall(r'data-value="([^"]*)" data-dummy="1"', page)
    assert shown and all(shown)


def test_every_page_has_the_footer_and_its_links_work(client, issue):
    import re

    for url in ("/", "/new/", "/help/", "/sign-in/"):
        page = client.get(url).content.decode()
        foot = page[page.index('<footer class="foot">'):]
        for link in set(re.findall(r'href="([^"]+)"', foot)):
            path, _, anchor = link.partition("#")
            reply = client.get(path)
            assert reply.status_code == 200, link
            assert not anchor or f'id="{anchor}"' in reply.content.decode(), link


def test_the_magazine_fills_the_window_and_is_leafed_through(client, issue):
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert '<body class="reading"' in page and "<footer" not in page and page.count('data-turn="') == 2
    assert page.count('class="sheet"') == issue.page_count


def test_the_first_page_shows_the_templates_and_all_magazines(client):
    def make(title, **more):
        return client.post("/new/create/", {"title": title, "design": "editorial_classic"} | more)

    page = client.get("/").content.decode()
    assert "My Magazines</h2>" in page and "only on this device" in page and 'class="shelf"' not in page and "data-source" not in page and page.count('class="cover"') == 9
    assert page.count('<dialog class="look"') == 2 and "/new/?design=modern_visual" in page
    assert 'name="design" value="modern_visual"' in client.get("/new/?design=modern_visual").content.decode()
    assert 'name="title" value="Birthday"' in client.get("/new/?design=modern_visual&look=birthday").content.decode()
    assert 'name="design" value="editorial_classic"' in client.get("/new/?design=unknown").content.decode()
    assert "£9.99" in page and "£34.99" in page
    from django.conf import settings

    from django.utils.html import escape

    from apps.magazines.collections import collections

    entries = [p for group in collections() for p in group["pages"]]
    assert [len(g["pages"]) for g in collections()] == [12, 7, 8] and len({p["slug"] for p in entries}) == len({p["intro"] for p in entries}) == 27
    for entry in entries:
        own = client.get(f"/magazines/{entry['slug']}/")
        assert own.status_code == 200 and f"<h1>{escape(entry['name'])} Magazine</h1>" in own.content.decode() and registry.examples(entry["design"])
        assert page.count(f'href="/magazines/{entry["slug"]}/"') >= 2
    assert page.count("data-group=") == 3 and 'id="racks"' in page
    folder = settings.BASE_DIR / "static" / "covers"
    for slug in {e["slug"] for e in entries}:
        assert all((folder / d / f"{slug}.webp").exists() for d in registry.designs()), slug
    assert client.get("/magazines/nothing/").status_code == 404
    assert make("Plain").status_code == make("Wall", source="facebook").status_code == 201
    assert make("Nowhere", source="elsewhere").status_code == 422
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
    pk = start(client, story="1", occasion="A celebration", occasion_more="Emma's 40th", mood="Shouting", people="")
    for i in range(14):
        assert send(client, pk, tiny(i), f"p{i:02d}.jpg", **({"cover": "1"} if i == 9 else {})).status_code == 201
    client.post(f"/magazine/{pk}/build/")
    assert work()[0].status == "done"
    issue = Issue.objects.get(pk=pk)
    assert issue.brief == {"occasion": "A celebration: Emma's 40th"}                  # only real choices, nothing that was skipped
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
    everything = [{"shows": f"picture {i}"} for i in range(30)]
    place = {"key": "k", "kind": "story headline", "shortest": 10, "longest": 40, "pictures": [{"shows": "picture 3"}]}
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
    assert 'class="count"' not in stranger
    make(client, 8)
    for address in ("/", "/new/"):
        page = client.get(address).content.decode()
        assert page.count('<span class="count" aria-label="1 magazine">1</span>') == 2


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


def test_the_menu_leads_to_every_magazine_and_to_shelves_for_someone(client):
    from apps.magazines.collections import collections, everyone

    page = client.get("/").content.decode()
    for door in ("Occasions", "For someone", "Themes", "Styles", "Christmas"):
        assert f">{door}<" in page
    slugs = {p["slug"] for g in collections() for p in g["pages"]}
    for slug in slugs:
        assert f'href="/magazines/{slug}/"' in page
    everything = client.get("/magazines/").content.decode()
    assert all(f'href="/magazines/{slug}/"' in everything for slug in slugs)
    for who, shelf in everyone().items():
        found = client.get(f"/magazines/for/{who}/").content.decode()
        assert shelf["name"] in found and all(f'href="/magazines/{slug}/"' in found for slug in shelf["slugs"])
        assert set(shelf["slugs"]) <= slugs
    assert client.get("/magazines/for/nobody/").status_code == 404


def test_the_admin_answers_only_on_its_own_subdomain(client):
    assert client.get("/admin/").status_code == 404
    login = client.get("/", HTTP_HOST="admin.localhost")
    assert login.status_code == 302 and login["Location"].startswith("/login/")
    assert "MyGlossyMagazine admin" in client.get("/login/", HTTP_HOST="admin.localhost").content.decode()


def test_the_admin_dashboard_shows_the_figures_and_every_list_opens(client, issue):
    from django.contrib.auth.models import User
    client.force_login(User.objects.create_superuser("boss", "boss@example.test", "not-a-real-password-1"))
    home = client.get("/", HTTP_HOST="admin.localhost").content.decode()
    assert "mgd-kpi-value" in home and "AI spend, last 30 days" in home and issue.title in home
    for path in ("/magazines/issue/", "/magazines/unit/", "/library/photo/", "/jobs/job/", "/access/aicost/",
                 "/access/ratehit/", "/access/payment/", "/analysis/photoanalysis/", "/auth/user/"):
        assert client.get(path, HTTP_HOST="admin.localhost").status_code == 200, path
