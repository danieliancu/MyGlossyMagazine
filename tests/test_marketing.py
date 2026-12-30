"""Measuring: consent first, tags only on public pages, where a buyer came from without anything about the person, keys never shown,
and what a campaign leaves."""
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from apps.access.models import AICost, Payment
from apps.magazines.models import Issue
from apps.marketing import conversions, report
from apps.marketing.models import AdSpend, Campaign, Conversion, Event, MarketingSettings, Visit

from .test_acceptance import boss, start

pytestmark = pytest.mark.django_db
ADMIN = {"HTTP_HOST": "admin.localhost"}
IDS = {"ga4_measurement_id": "G-TEST123", "clarity_project_id": "clar1", "google_ads_conversion_id": "AW-123", "meta_pixel_id": "998877",
       "pinterest_tag_id": "26123", "pinterest_ad_account_id": "549", "tiktok_pixel_id": "TTPX1"}
NETWORKS = ("googletagmanager.com", "clarity.ms", "connect.facebook.net", "s.pinimg.com", "analytics.tiktok.com")


def html(client, path, **more):
    return client.get(path, **more).content.decode()


def test_nothing_loads_before_a_choice_and_reject_is_as_easy_as_accept(client):
    MarketingSettings.objects.update_or_create(pk=1, defaults=IDS)
    home = html(client, "/")
    assert 'data-ask="1"' in home and not any(n in home for n in NETWORKS)
    client.post("/consent/", {"analytics": "0", "marketing": "0"})
    assert client.cookies["consent"].value == "none"
    home = html(client, "/")
    assert 'data-ask="0"' in home and not any(n in home for n in NETWORKS)
    client.post("/consent/", {"analytics": "1", "marketing": "0"})
    home = html(client, "/")
    assert "G-TEST123" in home and "clarity.ms" in home and "connect.facebook.net" not in home and "AW-123" not in home
    client.post("/consent/", {"analytics": "1", "marketing": "1"})
    home = html(client, "/")
    assert all(n in home for n in NETWORKS) and "AW-123" in home
    for private in ("/new/", "/sign-in/", "/sign-up/"):            # making a magazine, the account and paying never load them
        assert not any(n in html(client, private) for n in NETWORKS), private
    pk = start(client)
    assert not any(n in html(client, f"/magazine/{pk}/make/") for n in NETWORKS)


def test_an_id_cannot_carry_a_script(client):
    from django.core.exceptions import ValidationError

    row = MarketingSettings.get()
    row.meta_pixel_id = '1");alert(1);("'
    with pytest.raises(ValidationError):
        row.full_clean()


def test_where_a_visitor_came_from_is_ours_for_all_and_shared_only_with_consent(client):
    client.get("/?utm_source=Meta&utm_medium=paid_social&utm_campaign=wedding-2027&fbclid=abc")
    (visit,) = Visit.objects.all()
    assert (visit.source, visit.medium, visit.campaign, visit.landing, visit.count) == ("meta", "paid_social", "wedding-2027", "/", 1)
    ours = {"source": "meta", "medium": "paid_social", "campaign": "wedding-2027", "clicks": {}, "shared": []}      # the click of the ad is not kept
    client.post("/consent/", {"analytics": "0", "marketing": "0"})
    pk = start(client)
    assert Issue.objects.get(pk=pk).came_from == ours
    client.post("/consent/", {"analytics": "1", "marketing": "0", "query": "", "referrer": ""})      # accepted later: from now on also for this magazine
    assert Issue.objects.get(pk=pk).came_from == ours | {"shared": ["analytics"]}
    client.post("/consent/", {"analytics": "0", "marketing": "0"})
    assert Issue.objects.get(pk=pk).came_from == ours
    client.session.flush()
    client.cookies.clear()
    client.get("/")
    client.post("/consent/", {"analytics": "1", "marketing": "1", "query": "utm_source=pinterest&utm_campaign=wedding-2027&epik=xyz",
                              "referrer": "https://www.pinterest.co.uk/"})
    pk = start(client)
    came = Issue.objects.get(pk=pk).came_from
    assert came == {"source": "pinterest", "medium": "paid_social", "campaign": "wedding-2027", "clicks": {"epik": "xyz"}, "shared": ["analytics", "marketing"]}
    client.post("/consent/", {"analytics": "1", "marketing": "0"})    # advertising withdrawn: its click goes
    assert Issue.objects.get(pk=pk).came_from == came | {"clicks": {}, "shared": ["analytics"]}
    client.get("/")                                                   # the page loaded again after the choice
    client.get("/", HTTP_REFERER="https://www.google.com/")
    assert Visit.objects.get(source="google.com").medium == "organic"


def test_a_visit_is_counted_once_and_says_who_else_saw_it(client):
    MarketingSettings.objects.update_or_create(pk=1, defaults=IDS)
    entry = "/?utm_source=meta&utm_campaign=x"
    seen = lambda: Visit.objects.values_list("count", "analytics", "marketing").get(source="meta")
    client.get(entry)
    assert seen() == (1, 0, 0)
    client.post("/consent/", {"analytics": "1", "marketing": "0", "query": "utm_source=meta&utm_campaign=x"})
    client.get(entry)                                                 # the browser loads the page again, with the tags
    assert seen() == (1, 1, 0)
    client.post("/consent/", {"analytics": "0", "marketing": "0"})
    client.get(entry)
    assert seen() == (1, 1, 0)
    client.get(entry)                                                 # a new visit, after rejecting: only ours
    assert seen() == (2, 1, 0)
    MarketingSettings.objects.filter(pk=1).update(ga4_measurement_id="", clarity_project_id="")
    client.post("/consent/", {"analytics": "1", "marketing": "0"})
    client.get(entry)
    client.get(entry)
    assert seen() == (3, 1, 0)                                        # accepted, but there is nobody to tell


def test_a_sale_without_consent_is_ours_alone_and_the_admin_says_so(client, monkeypatch):
    MarketingSettings.objects.update_or_create(pk=1, defaults=IDS)
    for name in conversions.SECRETS:
        monkeypatch.setenv(name, "s3cret")
    sent = []
    monkeypatch.setattr(conversions.httpx, "post", lambda url, json, headers, timeout: sent.append(url) or type("R", (), {"raise_for_status": lambda self: None})())
    client.get("/?utm_source=meta&utm_campaign=wedding-2027&fbclid=abc")
    client.post("/consent/", {"analytics": "0", "marketing": "0"})
    alone = Issue.objects.get(pk=start(client))
    conversions.send(paid(alone).pk)
    conversions.step(alone, "view_preview")
    conversions.send_step(alone.pk, "view_preview")
    assert not sent and not Conversion.objects.exists() and not Event.objects.exists()
    today = timezone.localdate()
    (row,) = report.funnel(today, today)
    assert (row["source"], row["made"], row["paid"], dict(row["out"]["paid"])) == ("meta", 1, 1, {})
    boss(client)
    shown = html(client, "/marketing/visit/", **ADMIN)
    assert "Only this site</span>" in shown and "mgf-tag is-out" not in shown.split("</style>")[1] and "also shared</span>" not in shown
    Issue.objects.filter(pk=alone.pk).update(came_from=alone.came_from | {"shared": ["analytics", "marketing"], "clicks": {"fbclid": "abc"}})
    conversions.send(paid(Issue.objects.get(pk=alone.pk)).pk)
    assert len(sent) == 2
    shown = html(client, "/marketing/visit/", **ADMIN)
    assert 'is-out">Google Analytics</span>' in shown and 'is-out">Meta</span>' in shown and "1 also shared</span>" in shown


def test_the_marketing_page_shows_a_large_card_with_its_figure_for_each_section(client, monkeypatch):
    for name in conversions.SECRETS:
        monkeypatch.delenv(name, raising=False)
    boss(client)
    Campaign.objects.create(name="Wedding 2027", utm_campaign="wedding-2027")
    Campaign.objects.create(name="Over", utm_campaign="over", ends=timezone.localdate() - timedelta(days=1))
    Visit.objects.create(day=timezone.localdate(), source="google", medium="cpc", landing="/", count=12)
    shown = html(client, "/marketing/", **ADMIN)
    assert shown.count("mgd-kpi-big") == 4 and "/marketing/campaign/add/" in shown and "/marketing/discount/add/" in shown
    for words in ("Campaigns", "Discounts", "Services &amp; keys", "Sources", "2 in all", "12<small>visits</small>", "1<small>running</small>"):
        assert words in shown, words
    assert "0<small>of " in shown and "to do" in shown


def test_the_services_tab_lists_every_key_and_never_shows_one(client, monkeypatch):
    for name in conversions.SECRETS:
        monkeypatch.setenv(name, f"very-secret-{name}")
    monkeypatch.delenv("TIKTOK_EVENTS_TOKEN")
    boss(client)
    assert client.get("/marketing/marketingsettings/", **ADMIN).url == "/marketing/marketingsettings/1/change/"
    shown = html(client, "/marketing/marketingsettings/1/change/", **ADMIN)
    assert "very-secret" not in shown
    for words in (*conversions.SECRETS, "GA4 measurement ID", "Microsoft Clarity project ID", "TikTok pixel ID", "How they fit together"):
        assert words in shown, words
    assert "TIKTOK_EVENTS_TOKEN, in the .env file on the server" in shown


def paid(issue, simulated=False, amount=1999, product="standard", fmt="pdf"):
    user = User.objects.get_or_create(username="buyer@example.com", defaults={"email": "buyer@example.com"})[0]
    payment = Payment.objects.create(issue=issue, title=issue.title, user=user, product=product, format=fmt, country="GB", amount_pence=amount,
                                     state=Payment.PAID, paid_at=timezone.now(), simulated=simulated, fee_pence=50,
                                     came_from={k: v for k, v in issue.came_from.items() if k != "clicks"})
    return payment


def test_a_purchase_is_told_from_the_server_once_with_nothing_about_the_person(client, monkeypatch):
    MarketingSettings.objects.update_or_create(pk=1, defaults=IDS)
    for name in conversions.SECRETS:
        monkeypatch.setenv(name, "s3cret")
    sent = []
    monkeypatch.setattr(conversions.httpx, "post", lambda url, json, headers, timeout: sent.append((url, json)) or type("R", (), {"raise_for_status": lambda self: None})())
    pk = start(client)
    Issue.objects.filter(pk=pk).update(title="Ana and Radu", came_from={"source": "meta", "medium": "paid_social", "campaign": "wedding-2027", "clicks": {"fbclid": "abc"}})
    issue = Issue.objects.get(pk=pk)
    conversions.send(paid(issue, simulated=True).pk)
    assert not sent                                                   # a simulation is never told
    payment = paid(issue)
    conversions.send(payment.pk)
    conversions.send(payment.pk)
    assert sorted(Conversion.objects.values_list("service", flat=True)) == ["ga4", "meta"]     # Pinterest and TikTok: not their click
    assert len(sent) == 2
    words = str(sent)
    for private in ("buyer@example.com", "Ana and Radu", "Ana", "SW1A", str(issue.pk)):
        assert private not in words, private
    assert f"pay-{payment.pk}" in words and "19.99" in words and "GBP" in words


def test_a_campaign_is_judged_by_what_remains(client, settings):
    settings.USD_TO_GBP, settings.PRINT_VAT_PERCENT = 0.8, "20"
    wedding = Campaign.objects.create(name="Wedding", utm_campaign="wedding-2027", channel="Meta")
    AdSpend.objects.create(campaign=wedding, day=timezone.localdate(), amount_pence=1000)
    came = {"source": "meta", "medium": "paid_social", "campaign": "wedding-2027"}
    sold, unsold = start(client), start(client)
    Issue.objects.filter(pk__in=[sold, unsold]).update(came_from=came)
    paid(Issue.objects.get(pk=sold), amount=999)
    paid(Issue.objects.get(pk=sold), simulated=True)                 # never counted
    AICost.objects.create(issue=Issue.objects.get(pk=unsold), purpose="photo", micro_usd=2_500_000, model="m", campaign="wedding-2027", state=AICost.SETTLED)
    c = report.contribution(wedding)
    vat = round(999 * 20 / 120)
    assert c == {"orders": 1, "income": 999, "refunded": 0, "left": 999 - 50 - vat, "spend": 1000, "ai": 200, "contribution": 999 - 50 - vat - 1000 - 200}
    rows = report.funnel(timezone.localdate(), timezone.localdate())
    meta = next(r for r in rows if r["campaign"] == "wedding-2027")
    assert (meta["made"], meta["checkouts"], meta["paid"], meta["income"]) == (2, 1, 1, 999)
    back = paid(Issue.objects.get(pk=sold), amount=500)               # given back in full: no income, and Stripe keeps its fee
    Payment.objects.filter(pk=back.pk).update(state=Payment.REFUNDED, refunded_pence=500)
    after = report.contribution(wedding)
    assert (after["orders"], after["income"], after["refunded"], after["left"]) == (1, 999, 500, c["left"] - 50)
    assert report.overall()["contribution"] == after["contribution"]       # nothing else was sold or spent
    boss(client)
    assert "Wedding" in html(client, "/marketing/campaign/", **ADMIN) and "Contribution" in html(client, f"/marketing/campaign/{wedding.pk}/change/", **ADMIN)
    assert "Checkouts started" in html(client, "/marketing/visit/", **ADMIN)
