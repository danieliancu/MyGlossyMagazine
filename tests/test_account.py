"""The signed-in visitor's own pages: who sees them, what search engines are told, and what stays when an account is deleted."""
import io
import json
import re
import zipfile

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.access.models import Payment, Profile
from apps.jobs.models import Job
from apps.library.models import Photo
from apps.magazines.models import Issue

from .conftest import work
from .test_acceptance import buy, make, project

pytestmark = pytest.mark.django_db
PAGES = ("/account/", "/account/orders/", "/account/settings/")
ACTIONS = [f"/account/settings/{name}/" for name in ("username", "country", "password", "copy", "delete")]
SECRET = "correct-horse-9"


@pytest.fixture(autouse=True)
def online(settings):
    settings.LOCAL_FOLDERS = False


def member(email="ana@example.com"):
    client = Client()
    assert client.post("/sign-up/", {"email": email, "password": SECRET}).url == "/account/"
    return client, User.objects.get(email=email)


def read(client, path):
    return client.get(path).content.decode()


def test_nobody_else_and_no_search_engine_sees_the_account():
    client, stranger = member()[0], Client()
    for path in PAGES:
        away, page = stranger.get(path), client.get(path)
        assert away.status_code == 302 and away.url == f"/sign-in/?next={path}"
        assert page.status_code == 200
        for reply in (away, page):
            assert reply["X-Robots-Tag"] == "noindex" and "no-store" in reply["Cache-Control"] and "private" in reply["Cache-Control"]
        head = page.content.decode().split("</head>")[0]
        assert '<meta name="robots" content="noindex">' in head
        assert not any(word in head for word in ("og:", "canonical", "description", "ld+json", "search.js"))
        body = page.content.decode()
        assert all(f">{door}<" in body for door in ("Occasions", "For someone", "Themes", "Styles")) and 'id="search"' not in body
        assert body.count("aria-current") == 1
    for path in ACTIONS:
        assert client.get(path).status_code == 405
        assert stranger.post(path).url == "/sign-in/?next=/account/"
    assert "account" not in stranger.get("/sitemap.xml").content.decode()
    assert "account" not in stranger.get("/robots.txt").content.decode()          # it could not read the noindex otherwise


def test_the_first_page_says_nothing_of_the_magazines_an_account_has():
    client, user = member()
    page = read(client, "/")
    assert 'id="magazines"' not in page and "Open My Magazines" not in page and 'id="deleting"' not in page
    issue = project(owner=user, title="Nora")
    page = read(client, "/")
    assert "You have 1 magazine" not in page and "Open My Magazines" not in page and 'id="magazines"' not in page and "Delete Nora" not in page
    assert page.count('href="/account/"') >= 2 and "#magazines" not in page        # signed in, My Magazines is under the name: it leads there
    assert "Delete Nora" in read(client, "/account/")
    assert client.post(f"/magazine/{issue.pk}/delete/").url == "/account/"
    assert all(words in read(client, "/account/") for words in ("You have no magazines yet", "Start your magazine for free"))
    guest = read(Client(), "/")
    assert "<h2>My Magazines</h2>" in guest and 'id="deleting"' in guest and 'href="/#magazines"' in guest


def test_signing_in_leads_to_the_account_or_back_to_what_one_was_doing():
    guest = Client()
    assert 'href="/sign-in/"' in read(guest, "/") and 'href="/sign-in/"' in read(guest, "/magazines/wedding/")
    assert "/sign-in/?next=/new/" in read(guest, "/new/")
    made = guest.post("/new/create/", {"title": "Mine", "design": "starter_modern"}).json()["id"]
    assert guest.get(f"/magazine/{made}/").url == f"/magazine/{made}/make/"            # not made yet: back to Make it yours
    assert f"/sign-in/?next=/magazine/{made}/make/" in read(guest, f"/magazine/{made}/make/")
    assert guest.post("/sign-up/", {"email": "new@example.com", "password": SECRET}).url == "/account/"
    assert "Delete Mine" in read(guest, "/account/")                               # it came along
    assert Client().post("/sign-in/", {"email": "new@example.com", "password": SECRET, "next": "https://evil.example"}).url == "/account/"


def test_orders_list_what_was_bought_with_its_pdf():
    client, user = member()
    assert "not ordered anything" in read(client, "/account/orders/")
    issue = make(client, 14)
    assert "Print PDF" not in read(client, "/account/") and 'aria-label="Share Summer"' in read(client, "/account/")
    buy(client, issue, "standard")
    page = read(client, "/account/orders/")
    assert "PDF, Standard, United Kingdom" in page and "Simulated payments." in page and "Make the PDF" in page
    assert "Print PDF" in read(client, "/account/")
    client.post(f"/magazine/{issue.pk}/pdf/")
    work()
    page = read(client, "/account/orders/")
    file = page.split('href="/pdf/')[1].split('"')[0]
    assert "Download the PDF" in page and client.get(f"/pdf/{file}").status_code == 200
    other = member("eva@example.com")[0]
    assert "Summer" not in read(other, "/account/orders/") and other.get(f"/pdf/{file}").status_code == 404
    client.post(f"/magazine/{issue.pk}/delete/")
    page = read(client, "/account/orders/")                                         # the record of the sale stays
    assert "This magazine was deleted." in page and "Summer" in page and Payment.objects.get().user == user


def test_the_username_is_shown_instead_of_the_email_address():
    client, user = member("ana.popescu@example.com")
    bar = lambda: read(client, "/").split('class="who me unrolls"')[1].split("</form>")[0]
    assert "<span>ana.popescu</span>" in bar() and "@" not in bar()                          # until there is one
    assert re.findall(">([A-Z][A-Za-z ]+)</(?:a|button)>", bar()) == ["Orders", "Settings", "Sign out"] and "who me" not in read(Client(), "/")
    assert re.search(r'class="mine" href="/account/">My Magazines <span class="count"', bar())          # with its number beside it
    assert "Your username is saved." in client.post("/account/settings/username/", {"username": "  Ana  Maria "}, follow=True).content.decode()
    assert "<span>Ana Maria</span>" in bar() and 'value="Ana Maria"' in read(client, "/account/settings/")
    for wrong in ("", "a", "x" * 31, "<b>Ana</b>", "ana@example.com", ". ."):
        assert "A username has" in client.post("/account/settings/username/", {"username": wrong}, follow=True).content.decode(), wrong
    assert "<span>Ana Maria</span>" in bar()
    new = Client()
    fields = {"email": "eva@example.com", "password": SECRET}
    refused = new.post("/sign-up/", fields | {"username": "<i>"})
    assert refused.status_code == 422 and "A username has" in refused.content.decode() and not User.objects.filter(email="eva@example.com").exists()
    new.post("/sign-up/", fields | {"username": "Zoë"})
    assert Profile.objects.get(user__email="eva@example.com").username == "Zoë"
    assert Client().post("/sign-in/", {"email": "Zoë", "password": SECRET}).status_code == 422


def test_the_country_is_kept_with_the_account():
    client, user = member()
    issue = project(owner=user)
    client.post("/account/settings/country/", {"country": "GB"})
    again = Client()
    again.post("/sign-in/", {"email": user.email, "password": SECRET})
    assert '<option value="GB" selected>' in read(again, "/account/settings/") and "Standard, printed" in read(again, f"/magazine/{issue.pk}/unlock/")
    again.get(f"/magazine/{issue.pk}/unlock/?country=FR")
    assert Profile.objects.get().country == "FR"
    client.post("/account/settings/country/", {"country": "<b>"})
    assert Profile.objects.get().country == ""


def test_the_country_is_guessed_until_one_is_chosen():
    from django.conf import settings

    from apps.magazines.countries import names

    client, user = member()
    issue = project(owner=user)
    unlock = f"/magazine/{issue.pk}/unlock/"
    assert "data-guess=" in read(client, "/account/settings/") and "data-guess=" in read(client, unlock)
    assert "data-guess=" not in read(client, f"{unlock}?country=")                   # taken back on purpose: not guessed over and over
    client.get(f"{unlock}?country=RO")
    assert "data-guess=" not in read(client, "/account/settings/") + read(client, unlock)
    zones = json.loads((settings.BASE_DIR / "static" / "zones.json").read_text("utf-8"))
    assert set(zones.values()) <= set(names()) and len(zones) > 400
    assert [zones[z] for z in ("Europe/London", "Europe/Bucharest", "Asia/Calcutta", "Europe/Kiev")] == ["GB", "RO", "IN", "UA"]


def test_the_password_is_changed_only_with_the_old_one(settings):
    client, user = member()
    elsewhere = Client()
    elsewhere.post("/sign-in/", {"email": user.email, "password": SECRET})

    def change(current, new):
        return client.post("/account/settings/password/", {"current": current, "new": new}, follow=True).content.decode()

    assert "The current password is not right." in change("wrong", "another-horse-7")
    assert "too short" in change(SECRET, "abc")
    assert "Your password is changed." in change(SECRET, "another-horse-7")
    assert client.get("/account/").status_code == 200 and elsewhere.get("/account/").status_code == 302
    assert Client().post("/sign-in/", {"email": user.email, "password": SECRET}).status_code == 422
    for _ in range(20):
        told = change("wrong", "x")
    assert "Too many tries" in told


def test_a_copy_holds_the_photos_and_the_words():
    client, user = member()
    issue = project(owner=user, title="A/B: Țărm", brief={"who": "Nora"})
    came = {"source": "meta", "medium": "paid_social", "campaign": "x", "clicks": {}, "shared": []}
    type(issue).objects.filter(pk=issue.pk).update(came_from=came)
    project(title="Not mine")
    reply = client.post("/account/settings/copy/")
    assert reply["Content-Type"] == "application/zip" and "attachment" in reply["Content-Disposition"]
    archive = zipfile.ZipFile(io.BytesIO(b"".join(reply.streaming_content)))
    assert archive.testzip() is None
    told = json.loads(archive.read("data.json"))
    (magazine,), photo = told["magazines"], Photo.objects.get(folder=str(issue.pk))
    from django.conf import settings
    assert told["account"]["email"] == user.email and magazine["title"] == "A/B: Țărm" and magazine["answers"] == {"who": "Nora"} and magazine["came_from"] == came
    name = magazine["photos"][0]["file"]
    assert name.count("/") == 1 and archive.read(name) == (settings.UPLOAD_ROOT / photo.rel_path).read_bytes()
    assert sorted(archive.namelist()) == sorted(["data.json", name])


def test_deleting_an_account_leaves_only_the_figures_of_what_was_sold(settings):
    client, user = member()
    issue, other = project(owner=user, title="Nora"), project(title="Somebody else's")
    Payment.objects.create(issue=issue, title="Nora", user=user, product="standard", country="GB", amount_pence=999, state="paid")
    Payment.objects.create(issue=issue, title="Nora", user=user, product="standard", state="cancelled")
    folder = settings.UPLOAD_ROOT / str(issue.pk)

    def close(**fields):
        return client.post("/account/settings/delete/", fields, follow=True).content.decode()

    assert "Please confirm" in close(current=SECRET) and "not right" in close(current="wrong", sure="1")
    job = Job.objects.create(kind="build", issue=issue)
    assert "is being composed" in close(current=SECRET, sure="1") and folder.exists()
    job.delete()
    assert "Your account, your magazines and their photos are deleted." in close(current=SECRET, sure="1")
    assert not User.objects.filter(pk=user.pk).exists() and not folder.exists() and list(Issue.objects.all()) == [other]
    sold = Payment.objects.get()
    assert (sold.user, sold.issue, sold.title, sold.amount_pence, sold.country) == (None, None, "", 999, "GB")
    assert client.get("/account/").status_code == 302
    assert Client().post("/sign-in/", {"email": user.email, "password": SECRET}).status_code == 422

    client, boss = member("boss@example.com")
    User.objects.filter(pk=boss.pk).update(is_staff=True)
    assert "cannot be deleted here" in close(current=SECRET, sure="1") and User.objects.filter(pk=boss.pk).exists()


def test_a_date_and_time_in_the_admin_is_one_field():
    from django.utils import timezone
    boss = User.objects.create_superuser("boss", "boss@example.com", "a long password")
    User.objects.filter(pk=boss.pk).update(last_login=timezone.now())
    client = Client(HTTP_HOST="admin.localhost")
    client.force_login(boss)
    page = client.get(f"/auth/user/{boss.pk}/change/").content.decode()
    assert page.count("mg-when__box") == page.count("Bucharest time") == 2 and 'name="last_login_0"' in page and 'name="last_login_1"' in page


def test_the_admin_shows_what_one_user_did_with_one_click():
    from apps.access import budget
    from apps.access.models import AICost
    from apps.access.money import exact
    from apps.magazines.models import Export

    client, ana = member()
    issue = make(client, title="ANA ONE")
    buy(client, issue)
    AICost.objects.filter(issue=issue).delete()
    budget.settle(budget.reserve(issue, AICost.PHOTO, 10, 10), 300_000, 0)
    budget.settle(budget.reserve(issue, AICost.TEXT, 10, 10), 0, 50_000)
    budget.release(budget.reserve(issue, AICost.TEXT, 10**4, 10))                       # cost nothing
    Export.objects.create(issue=issue, revision=1, filename="ana-one.pdf")
    bob = member("bob@example.com")[1]
    other = project(owner=bob, owner_token="", title="BOB ONE")
    spent = exact(budget.micro_usd(300_000, 50_000))
    boss = Client()
    boss.force_login(User.objects.create_superuser("boss", "boss@example.test", "not-a-real-password-1"))

    def shown(path):
        reply = boss.get(path, HTTP_HOST="admin.localhost")
        assert reply.status_code == 200, path
        return reply.content.decode()

    place = f"/auth/user/{ana.pk}/change/"
    Payment.objects.filter(user=ana, state=Payment.PAID).update(amount_pence=2499)
    listing = shown("/auth/user/")
    assert spent in listing and "Nothing yet" in listing and f'{place}?show=ai#activity' in listing
    page = shown(place)
    tables = re.findall(r'mgd-card-head"><h2>([^<]+)</h2>', page)
    assert tables[:4] == ["Magazines", "AI requests", "Orders", "Print files"]
    assert "ANA ONE" in page and "BOB ONE" not in page and spent in page and "£24.99" in page and "£24.99" in listing and 'name="email"' in page
    for name, title in (("magazines", "Magazines"), ("ai", "AI requests"), ("orders", "Orders"), ("files", "Print files")):
        page = shown(f"{place}?show={name}")
        assert [t for t in re.findall(r'mgd-card-head"><h2>([^<]+)</h2>', page) if t in tables[:4]] == [title] and "ANA ONE" in page
    assert "BOB ONE" not in shown(place + "?show=nonsense")                                # an unknown word shows everything
    assert "No magazines yet." not in shown(f"/auth/user/{bob.pk}/change/") and "Has not bought" in shown(f"/auth/user/{bob.pk}/change/")
    from django.urls import set_urlconf

    from apps.access.activity import lists

    set_urlconf("config.admin_urls")
    full, his = lists(ana), lists(bob)
    set_urlconf(None)
    for path in full.values():                                                      # the full lists, of this user alone
        page = shown(path)
        assert "ANA ONE" in page and "BOB ONE" not in page, path
    assert other.title in shown(his["magazines"])


def test_the_list_of_users_takes_the_same_number_of_queries_for_many(django_assert_max_num_queries):
    boss = Client()
    boss.force_login(User.objects.create_superuser("boss", "boss@example.test", "not-a-real-password-1"))
    for k in range(12):
        User.objects.create_user(f"u{k}@example.com", f"u{k}@example.com")
    with django_assert_max_num_queries(14):
        assert boss.get("/auth/user/", HTTP_HOST="admin.localhost").status_code == 200


def test_behind_the_proxy_each_visitor_counts_with_their_own_address(rf):
    from apps.access.middleware import ClientAddress

    seen = []
    middleware = ClientAddress(lambda request: seen.append(request.META["REMOTE_ADDR"]))
    middleware(rf.get("/", HTTP_X_FORWARDED_FOR="203.0.113.9, 198.51.100.7", REMOTE_ADDR="10.0.1.7"))   # the last one is the proxy's
    middleware(rf.get("/", REMOTE_ADDR="10.0.1.7"))
    assert seen == ["198.51.100.7", "10.0.1.7"]
