"""A page asks the database as many questions for twenty magazines as for two."""
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.access.models import AICost, Payment
from apps.access.money import with_costs
from apps.analysis.models import PhotoAnalysis
from apps.jobs.models import Job
from apps.library.models import Photo
from apps.magazines import services
from apps.magazines.models import Export, Issue, MissedSearch, Unit

pytestmark = pytest.mark.django_db
ADMIN = {"HTTP_HOST": "admin.localhost"}


@pytest.fixture
def owner(django_user_model, client):
    user = django_user_model.objects.create_superuser("many", "many@example.com", "x")
    client.force_login(user)
    return user


def more(issue, owner, times):
    """That many other magazines with the same pages, each made by a job that cost something, sold and with its print file."""
    units, photos = list(issue.units.all()), list(Photo.objects.all())
    for n in range(times):
        other = Issue.objects.create(title=f"Copy {n}", owner=owner, origin="upload", page_count=issue.page_count, style_id=issue.style_id,
                                     signature="x", access=Issue.UNLOCKED)
        Unit.objects.bulk_create(Unit(issue=other, first_page=u.first_page, span=u.span, content=u.content, instance=u.instance) for u in units)
        job = Job.objects.create(issue=other, kind="build", status=Job.DONE)
        for state, spent in ((AICost.SETTLED, 100), (AICost.RELEASED, 7), (AICost.UNCERTAIN, 20)):
            AICost.objects.create(issue=other, job=job, purpose="photo", micro_usd=spent, model="m", state=state)
        AICost.objects.create(issue=other, purpose="text", role="Writer", micro_usd=3, model="m", state=AICost.SETTLED)
        Export.objects.create(issue=other, revision=0, filename=f"{n}.pdf")
        Payment.objects.create(issue=other, user=owner, product="standard", state=Payment.PAID, amount_pence=500)
        PhotoAnalysis.objects.create(issue=other, sha256=photos[n % len(photos)].sha256, state="done", model=f"m{n}", version=1, started_at=timezone.now(), data={"subject": "A tree"})


PLACES = [("/account/", {}), ("/account/orders/", {}), *((f"/{a}/", ADMIN) for a in (
    "magazines/issue", "magazines/unit", "magazines/revision", "magazines/export", "jobs/job", "analysis/photoanalysis",
    "newsroom/checkpoint", "access/aicost", "access/payment"))]


def test_more_magazines_ask_no_more_of_the_database(client, issue, owner):
    def questions():
        found = {}
        for address, host in PLACES:
            with CaptureQueriesContext(connection) as asked:
                page = client.get(address, **host)
            assert page.status_code == 200, address
            found[address] = len(asked)
        return found

    more(issue, owner, 2)
    questions()                         # what is kept after the first visit
    few = questions()
    more(issue, owner, 6)
    many = questions()
    assert not {a: (few[a], n) for a, n in many.items() if n > few[a]}


def test_more_pages_ask_no_more_of_the_database(issue):
    units = list(issue.units.all())
    with CaptureQueriesContext(connection) as asked:
        services.filled(issue, units[:2])
    with CaptureQueriesContext(connection) as all_of_them:
        services.filled(issue, units)
    assert len(units) > 3 and len(all_of_them) == len(asked)
    known = services.pictured(units)
    with CaptureQueriesContext(connection) as asked:
        together = [services.previews(u, draw=False, assets=known) for u in units]
    assert not len(asked) and together == [services.previews(u, draw=False) for u in units]


def test_covers_in_my_magazines_wait_until_they_are_scrolled_to(client, issue, owner):
    more(issue, owner, 1)
    page = client.get("/account/").content.decode()
    cover = page.split('width="210" height="297"')
    assert len(cover) > 1 and all(rest.startswith(' loading="lazy"') for rest in cover[1:])


def test_costs_are_counted_for_each_magazine_and_job(issue, owner):
    more(issue, owner, 1)
    it = with_costs(Issue.objects.filter(owner=owner)).get()
    assert (it.ai_all, it.ai_requests, it.ai_photo, it.ai_text, it.ai_single, it.ai_estimated) == (123, 3, 120, 3, 3, 1)
    job = with_costs(Job.objects.filter(issue=it)).get()
    assert (job.ai_all, job.ai_requests, job.ai_photo, job.ai_text, job.ai_single, job.ai_estimated) == (120, 2, 120, None, None, 1)
    empty = Issue.objects.create(title="No costs", origin="upload")
    nothing = with_costs(Issue.objects.filter(pk=empty.pk)).get()
    assert (nothing.ai_all, nothing.ai_requests, nothing.ai_estimated) == (None, 0, 0)


def test_photographs_are_counted_as_they_are_found(issue, owner):
    more(issue, owner, 1)
    issues = list(Issue.objects.all())
    assert services.photo_counts(issues) == {i.pk: services.issue_photos(i).count() for i in issues}
    assert services.photo_counts(issues)[issue.pk] > 0


def test_missed_searches_open_in_admin(client, owner):
    from apps.magazines import search

    for kept in vars(search).values():
        if hasattr(kept, "cache_clear"):
            kept.cache_clear()
    MissedSearch.objects.create(text="wedding")
    assert client.get("/magazines/missedsearch/", **ADMIN).status_code == 200
