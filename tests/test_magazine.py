import io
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
@pytest.mark.parametrize("photos", [7, 11, 16, 23, 31, 42, 50])
def test_standard_sizes(design, photos):
    rows, shares = plan_size(get_design(design), photos, STANDARD)
    assert sum(get_template(p.layouts[0]).span for _, p in rows) in STANDARD
    assert photos - 3 <= sum(shares) <= photos
    assert len({role for role, _ in rows}) == len(rows)


@pytest.mark.parametrize("design", DESIGNS)
@pytest.mark.parametrize("photos", [30, 50, 60, 80, 100])
def test_premium_sizes(design, photos):
    rows, shares = plan_size(get_design(design), photos, PREMIUM)
    pages = sum(get_template(p.layouts[0]).span for _, p in rows)
    assert pages in PREMIUM and sum(shares) <= photos


@pytest.mark.parametrize("design", DESIGNS)
def test_more_photographs_never_make_a_shorter_magazine(design):
    pages = [len(plan_size(get_design(design), n, STANDARD)[0]) for n in range(7, 51)]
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
    assert page.count('class="sheet"') == 12 and "12 pages, 16 photos" in page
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


def test_requests_without_a_token_are_refused(issue):
    from django.test import Client

    assert Client(enforce_csrf_checks=True).post(f"/magazine/{issue.pk}/undo/").status_code == 403
