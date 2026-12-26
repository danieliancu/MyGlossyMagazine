import io
import re
import shutil
from datetime import timedelta

import pytest
from django.utils import timezone
from pypdf import PdfReader

from apps.jobs.models import Job
from apps.jobs.runner import claim, enqueue, recover_stale
from apps.layouts.constraints import ERROR
from apps.layouts.registry import get_design, get_template
from apps.magazines import services
from apps.magazines.composer import ComposeError, Pic, plan_size, slot_cost
from apps.magazines.models import Issue
from apps.magazines.products import get_product

from .conftest import make_image, work

pytestmark = pytest.mark.django_db


def unlock(issue, product="standard"):
    Issue.objects.filter(pk=issue.pk).update(access="unlocked", unlocked_product=product)


def errors(issue):
    return [f.message for f in services.check_issue(issue) if f.severity == ERROR]


def used(issue):
    return [p["asset_id"] for u in issue.units.all() for p in u.content["photos"].values()]


def unit_of(issue, role):
    return next(u for u in issue.units.all() if u.content["role"] == role)


def write(client, issue, role, slot, value):
    return client.post(f"/magazine/{issue.pk}/text/{unit_of(issue, role).pk}/", {"slot": slot, "value": value})


# --- from a folder to a magazine

DESIGNS = ["editorial_classic", "modern_visual"]
STANDARD, PREMIUM = (get_product(p).pages for p in ("standard", "premium"))


@pytest.mark.parametrize("design", DESIGNS)
@pytest.mark.parametrize("photos", [7, 11, 16, 23, 31, 36, 40])
def test_standard_sizes(design, photos):
    rows, shares = plan_size(get_design(design), photos, STANDARD)
    assert sum(get_template(p.layouts[0]).span for _, p in rows) in STANDARD
    assert photos - 3 <= sum(shares) <= photos
    assert len({role for role, _ in rows}) == len(rows)


@pytest.mark.parametrize("design", DESIGNS)
@pytest.mark.parametrize("photos", [30, 41, 60, 80, 100])
def test_premium_sizes(design, photos):
    rows, shares = plan_size(get_design(design), photos, PREMIUM)
    pages = sum(get_template(p.layouts[0]).span for _, p in rows)
    assert pages in PREMIUM and sum(shares) <= photos


@pytest.mark.parametrize("design", DESIGNS)
def test_more_photographs_never_make_a_shorter_magazine(design):
    pages = [len(plan_size(get_design(design), n, STANDARD)[0]) for n in range(7, 41)]
    assert pages == sorted(pages)


def test_too_few_photographs_is_explained():
    with pytest.raises(ComposeError, match="3 more photos are needed"):
        plan_size(get_design("editorial_classic"), 4, STANDARD)


def test_a_folder_becomes_a_magazine_without_any_click(issue):
    assert (issue.title, issue.folder, issue.page_count, issue.problem) == ("Țărm", "Țărm", 12, "")
    assert errors(issue) == []
    assert len(used(issue)) == len(set(used(issue))) == 16
    assert work() == []                                              # nothing changed, nothing is done again


def test_a_folder_still_being_copied_is_left_alone(settings, picture_files):
    shutil.copytree(picture_files, settings.IMPORT_ROOT / "a")
    assert work(looks=1) == []


def test_underscore_and_loose_files_are_not_magazines(settings, picture_files):
    shutil.copytree(picture_files, settings.IMPORT_ROOT / "_arhiva")
    make_image(settings.IMPORT_ROOT / "singura.jpg")
    assert work() == []


def test_few_photographs_wait_for_more(client, settings, picture_files):
    folder = settings.IMPORT_ROOT / "mic"
    folder.mkdir()
    files = sorted(picture_files.iterdir())
    for f in files[:3]:
        shutil.copy2(f, folder)
    assert work()[0].status == "done"
    assert "4 more photos are needed" in client.get("/").content.decode()
    assert work() == []                                              # not tried again in a loop
    for f in files[3:9]:
        shutil.copy2(f, folder)
    work()
    issue = Issue.objects.get()
    assert issue.page_count == 12 and issue.problem == "" and errors(issue) == []


def test_the_same_photograph_twice_is_printed_once(issue, settings):
    folder = settings.IMPORT_ROOT / "Țărm"
    shutil.copy2(folder / "img_00.jpg", folder / "copie.jpg")
    work()
    assert len(used(issue)) == 16


def test_a_file_called_coperta_is_the_cover(issue, settings):
    folder = settings.IMPORT_ROOT / "Țărm"
    (folder / "img_05.jpg").rename(folder / "Coperta.jpg")
    work()
    chosen = used(issue)[0]
    assert services.Photo.objects.get(pk=chosen).name == "Coperta.jpg"


def test_small_or_wrongly_shaped_photographs_cost_more():
    hero = get_template("editorial_classic_plate").images[0]
    good, wide, small = (slot_cost(Pic("x", w, h, "x"), hero) for w, h in ((3000, 4200), (4200, 3000), (600, 840)))
    assert good < wide and good < small


# --- words

def test_text_is_edited_on_the_page_and_can_be_undone(client, issue):
    before = unit_of(issue, "opener").instance
    answer = write(client, issue, "opener", "headline", "Înapoi acasă").content.decode()
    assert "Înapoi acasă" in answer
    assert str(unit_of(issue, "letter").pk) in answer                # the contents page changed as well
    assert errors(issue) == []
    client.post(f"/magazine/{issue.pk}/undo/")
    assert unit_of(issue, "opener").instance == before


def test_new_name_goes_on_both_covers(client, issue):
    write(client, issue, "cover", "masthead", "  Marea \n noastră ")
    issue.refresh_from_db()
    assert issue.title == "Marea noastră"
    assert {unit_of(issue, r).content["texts"]["masthead"] for r in ("cover", "back")} == {"Marea noastră"}
    assert write(client, issue, "cover", "masthead", " ").status_code == 422


def test_automatic_and_unknown_texts_are_refused(client, issue):
    assert write(client, issue, "letter", "folio", "99").status_code == 422
    assert write(client, issue, "letter", "nimic", "x").status_code == 422


def test_words_survive_new_photographs(client, issue, settings):
    write(client, issue, "cover", "masthead", "Vara")
    write(client, issue, "story", "body", "Textul meu.")
    write(client, issue, "opener", "standfirst", "")
    story = unit_of(issue, "story").content
    slot = next(s for s in get_template(story["template_id"]).text_slots if s.startswith("caption_"))
    photo = story["photos"][slot.removeprefix("caption_")]["asset_id"]
    write(client, issue, "story", slot, "Bunica")
    for i in range(6):
        make_image(settings.IMPORT_ROOT / "Țărm" / f"nou_{i}.jpg", seed=100 + i)
    work()
    issue.refresh_from_db()
    assert issue.page_count == 16 and issue.title == "Vara" and len(used(issue)) == 22 and errors(issue) == []
    assert unit_of(issue, "cover").content["texts"]["masthead"] == "Vara"
    assert unit_of(issue, "story").content["texts"]["body"] == "Textul meu."
    assert unit_of(issue, "opener").content["texts"]["standfirst"] == ""
    captions = {c["photos"][s.removeprefix("caption_")]["asset_id"]: c["texts"][s] for c in (u.content for u in issue.units.all())
                for s in c["texts"] if s.startswith("caption_")}
    assert captions.get(photo, "Bunica") == "Bunica"                 # it follows the photograph wherever captions exist


def test_a_renamed_folder_keeps_its_magazine(client, issue, settings):
    write(client, issue, "cover", "masthead", "Vara")
    (settings.IMPORT_ROOT / "Țărm").rename(settings.IMPORT_ROOT / "Alt nume")
    work()
    kept = Issue.objects.get()
    assert (kept.pk, kept.folder, kept.title) == (issue.pk, "Alt nume", "Vara") and errors(kept) == []


# --- pages and the print file

def test_pages_open(client, issue):
    assert "Țărm" in client.get("/").content.decode()
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert page.count('class="sheet"') == 12 and "Standard · 12 pages · 16 photos" in re.sub("<[^>]*>", "", page)
    unit = issue.units.get(first_page=4)
    key = services.previews(unit)[0]
    assert client.get(f"/magazine/{issue.pk}/page/{unit.pk}-1-{key}.jpg").status_code == 200
    assert client.get(f"/magazine/{issue.pk}/page/{unit.pk}-2-{key}.jpg").status_code == 404


def test_words_are_escaped(client, issue):
    write(client, issue, "opener", "headline", '<script>"x"</script>')
    assert "<script>&quot;" not in client.get(f"/magazine/{issue.pk}/").content.decode()
    assert '<script>"x"' not in client.get(f"/magazine/{issue.pk}/").content.decode()


def test_print_file(client, issue, settings):
    unlock(issue)
    client.post(f"/magazine/{issue.pk}/pdf/")
    (job,) = work()
    assert job.status == "done", job.error
    data = b"".join(client.get(f"/pdf/{job.result['export']}/").streaming_content)
    reader = PdfReader(io.BytesIO(data))
    assert len(reader.pages) == 12
    trim, bleed = reader.pages[0].trimbox, reader.pages[0].bleedbox
    assert round(float(trim.width) / 72 * 25.4) == 210 and round(float(bleed.width) / 72 * 25.4) == 216
    assert [p.name for p in settings.OUTPUT_DIR.iterdir()] == [issue.exports.get().filename]
    again = client.post(f"/magazine/{issue.pk}/pdf/")                 # unchanged: the same file
    assert str(issue.exports.get().pk) in again.url and not Job.objects.filter(status="queued").exists()


def test_text_that_does_not_fit_blocks_the_print_file(client, issue):
    unlock(issue)
    answer = write(client, issue, "story", "headline", "Nesfârșit " * 60)
    assert "bad" in answer.content.decode()
    page = client.post(f"/magazine/{issue.pk}/pdf/", follow=True).content.decode()
    assert "does not fit" in page and not Job.objects.filter(kind="export").exists()


def test_changed_original_blocks_the_print_file(client, issue, settings):
    unlock(issue)
    make_image(settings.IMPORT_ROOT / "Țărm" / "img_03.jpg", seed=99)
    enqueue("export", issue)
    job = claim()
    from apps.jobs.runner import run
    job = run(job, heartbeat=False)
    assert job.status == "failed" and "has changed" in job.error


def test_interrupted_work_is_taken_up_again(issue):
    job = enqueue("export", issue)
    claim()
    Job.objects.filter(pk=job.pk).update(heartbeat=timezone.now() - timedelta(minutes=5))
    assert recover_stale() == 1 and claim().pk == job.pk


def test_the_worker_goes_on_when_a_magazine_is_deleted_while_it_is_made(issue, monkeypatch):
    from apps.jobs import handlers
    from apps.jobs.runner import run

    monkeypatch.setitem(handlers.HANDLERS, "export", lambda ctx: Issue.objects.filter(pk=issue.pk).delete())
    job = enqueue("export", issue)
    claim()
    assert run(job, heartbeat=False).status == "done" and not Job.objects.filter(pk=job.pk).exists()


def test_requests_without_a_token_are_refused(issue):
    from django.test import Client

    assert Client(enforce_csrf_checks=True).post(f"/magazine/{issue.pk}/undo/").status_code == 403


def _opened(issue):
    """[(first page, roles)] of what lies open together, between the cover and the back."""
    from apps.magazines.services import _spreads

    return [(s[0].first_page, [u.content["role"] for u in s]) for s in _spreads(issue)]


def test_a_spread_is_moved_and_everything_follows_it(client, issue):
    before, pages = _opened(issue), issue.page_count
    units = {u.content["role"]: u for u in issue.units.all()}
    moved = units[before[-1][1][0]]
    reply = client.post(f"/magazine/{issue.pk}/arrange/", {"move": moved.pk, "before": units[before[1][1][0]].pk})
    assert reply.status_code == 200 and reply.content.decode().count('class="sheet"') == pages
    issue.refresh_from_db()
    after = _opened(issue)
    assert [r for _, r in after] == [before[0][1], before[-1][1], *[r for _, r in before[1:-1]]]
    assert [n for n, _ in after] == list(range(2, pages, 2)) and issue.page_count == pages
    assert not [f for f in services.check_issue(issue) if f.severity == "error"]
    units = list(issue.units.all())
    assert units[0].content["role"] == "cover" and units[-1].content["role"] == "back"
    # the page numbers and the list of contents say where things stand now
    chapters = {u.first_page for u in units if u.content["chapter"]}
    listed = [row["page"] for u in units for e in u.instance["elements"] for row in e.get("rows") or []]
    assert listed == sorted(listed) and set(listed) <= chapters
    client.post(f"/magazine/{issue.pk}/undo/")
    assert _opened(issue) == before


def test_spreads_are_only_moved_never_deleted(client, issue):
    before, pages = _opened(issue), issue.page_count
    cover, inner, *_, back = issue.units.all()
    for fields in ({"delete": inner.pk}, {"move": cover.pk}, {"move": back.pk}, {"move": inner.pk, "before": back.pk}):
        assert client.post(f"/magazine/{issue.pk}/arrange/", fields).status_code == 409
    issue.refresh_from_db()
    assert issue.page_count == pages and _opened(issue) == before
    assert "delete" not in client.get("/static/spreads.js").getvalue().decode().lower()


def test_the_order_of_the_spreads_stays_when_the_magazine_is_composed_again(client, issue):
    roles = _opened(issue)
    units = {u.content["role"]: u for u in issue.units.all()}
    client.post(f"/magazine/{issue.pk}/arrange/", {"move": units[roles[1][1][0]].pk, "before": ""})
    arranged = _opened(issue)
    assert arranged != roles and arranged[-1][1] == roles[1][1]
    enqueue("build", issue)
    work()
    issue.refresh_from_db()
    assert _opened(issue) == arranged


def test_nobody_else_arranges_the_pages_and_small_pages_are_small(client, issue, settings):
    from io import BytesIO

    from django.test import Client
    from PIL import Image

    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert 'id="spreads"' in page and f'data-arrange="/magazine/{issue.pk}/arrange/"' in page
    picture = re.search(r'<img src="([^"]+)" alt="Page 4"', page)[1]
    assert Image.open(BytesIO(b"".join(client.get(picture + "?size=small")))).width == 200
    unit = issue.units.all()[1]
    settings.LOCAL_FOLDERS = False
    assert Client().post(f"/magazine/{issue.pk}/arrange/", {"move": unit.pk}).status_code in (403, 404)


def test_a_removed_bar_code_stays_away_after_other_changes(client, issue):
    from apps.magazines import state

    assert state.set_photo({"barcode": False, "order": {"roles": ["a"]}}, "x", caption="c") == {
        "barcode": False, "order": {"roles": ["a"]}, "texts": [], "pins": [], "photos": {"x": {"caption": "c"}}}


def test_a_badge_takes_one_of_the_designs_titles_and_the_editor_offers_them():
    """What we kept, What stayed with us, The detail, Behind the scenes (never advice): one at random as the sample while nobody wrote it (the same each
    time the magazine is made, two badges of a page never alike), and all of them offered where its words are changed."""
    from apps.layouts import registry
    from apps.layouts.schema import Content
    from apps.magazines.composer import chosen

    options = registry.get_design("editorial_classic").choices["tip_title"]
    assert options == ["What we kept", "What stayed with us", "The detail", "Behind the scenes"]
    design = registry.get_design("editorial_classic")
    every = [*design.front, *(p for m in design.modules for p in m), *design.back]
    assert not any("tip_title" in p.texts for p in every)            # no fixed title over the choice
    template = registry.get_template("editorial_classic_wedding_passion")
    content = Content(template_id=template.id, role="passion")
    picked = chosen(template, content, "editorial_classic", "Clara & Tom")
    assert set(picked) == {"tip_title", "tip_title_2"} and set(picked.values()) <= set(options)
    assert picked["tip_title"] != picked["tip_title_2"] and picked == chosen(template, content, "editorial_classic", "Clara & Tom")


def test_the_wedding_cover_takes_another_arrangement_only_where_the_photo_is_clearly_calmer(monkeypatch):
    """Bridal first (the one on Make it yours); the title low or the lines on the right where its words would stand on a
    face or a busy part of the photo, and only when clearly calmer, so a near tie keeps the first."""
    from apps.layouts import registry
    from apps.layouts.schema import Content, PhotoPlacement
    from apps.magazines import composer, looks

    ids = looks.own_covers("wedding")
    assert ids == ["editorial_classic_cover_bridal", "editorial_classic_cover_bridal_right", "editorial_classic_cover_bridal_low",
                   "editorial_classic_cover_bridal_high", "editorial_classic_cover_bridal_centred"]
    assert set(ids) <= looks.kept_covers() and set(ids) <= set(registry.get_design("editorial_classic").front[0].layouts)
    group = [registry.get_template(t) for t in ids[:3]]
    content = Content(template_id=ids[0], role="cover", photos={"hero": PhotoPlacement(asset_id="p")})
    for costs, wanted in (({ids[0]: 2, ids[1]: 0.4, ids[2]: 0.5}, ids[1]),          # a face under the bridal lines
                          ({ids[0]: 0.5, ids[1]: 0.42, ids[2]: 0.6}, ids[0]),       # nearly as calm: the first stays
                          ({ids[0]: 0.9, ids[1]: 0.8, ids[2]: 0.3}, ids[2])):
        monkeypatch.setattr(composer, "unrest", lambda pic, template, element, costs=costs: costs[template.id])
        assert composer.calmest_cover(group, content, {"p": object()}) == wanted
    assert composer.calmest_cover(group, content, {}) == ids[0]


def test_the_thank_you_page_has_no_caption_and_says_thank_you_in_the_magazine_language():
    """The last Wedding page: its title and its line only, no caption on the photograph; Thank you! in the magazine's language."""
    from types import SimpleNamespace

    from apps.layouts import registry
    from apps.layouts.resolver import Setting
    from apps.layouts.schema import Content
    from apps.magazines.composer import write

    template = registry.get_template("editorial_classic_wedding_back")
    assert not template.captions and not any(s.startswith("caption_") for s in template.text_slots)
    assert {e.slot for e in template.texts} == {"headline", "line"}                   # no name at the top, no page number
    for language, words in (("en", "Thank you!"), ("ro", "Mulțumim!"), ("fr", "Merci !"), ("de", "Danke!")):
        content = Content(template_id=template.id, role="back")
        order = SimpleNamespace(title="Clara & Tom", date="May 2027", language=language, look="wedding")
        write(template, content, Setting("editorial_classic"), 36, order, SimpleNamespace(texts={}))
        assert content.texts["headline"] == words



def test_a_look_page_with_words_on_its_photo_takes_it_only_when_the_photo_is_calm_there(monkeypatch):
    """Wedding: the place sets its title and text on the photograph. On a crowd it gives way to a page of the look with the
    words beside the photograph; on a calm sky it stays. Captions, which have their shade, do not count."""
    from apps.layouts import registry
    from apps.magazines import composer, looks

    place = registry.get_template("editorial_classic_wedding_place")
    busy = lambda pic, template, element, captions=True: 2 if any(not e.slot.startswith("caption_") for e in composer.words_on(template, element, captions)) else 0
    monkeypatch.setattr(composer, "unrest", busy)
    monkeypatch.setattr(composer, "slot_cost", lambda pic, element: 0)
    other = composer.steady(place, [object()], looks.own_layouts("wedding"))
    assert other.id != place.id and other.photo_slots == 1 and other.span == place.span and other.needs <= place.needs
    assert not composer.too_busy(other, [object()])
    monkeypatch.setattr(composer, "unrest", lambda *a, **k: 0.2)
    assert composer.steady(place, [object()], looks.own_layouts("wedding")) is place


def test_leave_it_empty_takes_a_text_off_the_page_and_the_print_and_nothing_writes_there_again(client, issue):
    """Leave it empty, then Save: our words or a caption from a photo's description go; nothing is missing, nothing is
    counted before paying, and nothing of ours writes there when the magazine is made again. Undo brings them back."""
    from apps.jobs.runner import enqueue

    from .conftest import work

    story = unit_of(issue, "story")
    before, empty = story.content["texts"].get("headline"), services.empty_places(issue)
    assert write(client, issue, "story", "headline", "").status_code == 200
    story.refresh_from_db()
    assert not any(e.get("slot") == "headline" for e in story.instance["elements"])
    after = (services.empty_places(issue) or {}).get("count", 0)              # blind text left empty is no longer counted
    assert "headline" not in story.instance.get("missing_text", []) and errors(issue) == [] and after == empty["count"] - (not before)
    enqueue("build", issue)
    work()
    story = unit_of(issue, "story")
    assert story.content["texts"]["headline"] == "" and "headline" in story.content["edited"]
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert 'id="leave"' in page and 'id="hide"' not in page
    client.post(f"/magazine/{issue.pk}/undo/")
    client.post(f"/magazine/{issue.pk}/undo/")
    assert unit_of(issue, "story").content["texts"].get("headline") == before
