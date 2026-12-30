"""After the first order: a new password, the address confirmed, pages that are not there, the two steps told to GA4, several copies,
codes, gifts, something wrong, delivered, the one reminder and the invoice."""
import re
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.core import mail as outbox
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.utils import timezone

from apps.access import letters
from apps.access.models import Payment, Profile, Reminder
from apps.magazines.models import Issue
from apps.marketing import conversions
from apps.marketing.models import Campaign, Discount, Event
from apps.orders import offers
from apps.orders.models import Invoice, Order, PrintRates, Report

from .conftest import make_image
from .test_acceptance import boss
from .test_orders import ADMIN, HOME, order_it, page, pay, reader  # noqa: F401  (reader is a fixture)

pytestmark = pytest.mark.django_db


@pytest.fixture
def mailing(settings):
    settings.EMAIL_READY, settings.PUBLIC_SITE_URL = True, "https://shelf.example"
    return settings


def link_in(message):
    return re.search(r"https://shelf\.example(/\S+)", message.body).group(1)


# --- 1, 9: the account ------------------------------------------------------------------------------

def test_a_new_password_by_email_and_the_link_works_once(client, mailing):
    User.objects.create_user("ana@example.com", "ana@example.com", "old-password-77")
    for email in ("ana@example.com", "nobody@example.com"):
        reply = client.post("/forgot/", {"email": email})
        assert reply.status_code == 200
    assert len(outbox.outbox) == 1 and outbox.outbox[0].to == ["ana@example.com"]       # the same answer either way, one email
    path = link_in(outbox.outbox[0])
    assert client.post(path, {"password": "a-new-password-88"}).status_code == 302
    assert client.login(username="ana@example.com", password="a-new-password-88")
    assert client.get(path).status_code == 400                                         # used once
    assert Profile.objects.get(user__email="ana@example.com").email_confirmed_at


def test_the_address_is_confirmed_by_its_link(client, mailing):
    client.post("/sign-up/", {"email": "eva@example.com", "password": "correct-horse-9"})
    (message,) = outbox.outbox
    assert "eva@example.com" in page(client, "/account/orders/")                     # the account says it is not confirmed yet
    client.get(link_in(message))
    assert letters.is_confirmed(User.objects.get())
    assert client.get("/confirm/not-a-token/").status_code == 302 and Profile.objects.count() == 1


# --- 2: pages that are not there -------------------------------------------------------------------

def test_a_missing_page_is_our_own_page(client, settings):
    settings.DEBUG = False
    reply = client.get("/no-such-page/")
    assert reply.status_code == 404 and "Chique Magazine" in reply.content.decode()


# --- 3: two steps told to GA4, only with consent ---------------------------------------------------

def test_the_two_steps_are_told_once_and_only_with_consent(issue):
    conversions.step(issue, "view_preview")
    assert not Event.objects.exists()                                                 # no consent, nothing known, nothing told
    Issue.objects.filter(pk=issue.pk).update(came_from={"source": "meta", "medium": "paid_social", "campaign": "wedding-2027", "clicks": {}})
    issue.refresh_from_db()
    conversions.step(issue, "view_preview")
    conversions.step(issue, "view_preview")
    Payment.objects.create(issue=issue, product=issue.product, amount_pence=999)
    assert sorted(Event.objects.values_list("name", flat=True)) == ["begin_checkout", "view_preview"]
    conversions.send_step(issue.pk, "view_preview")                                   # no measurement ID and no secret: nothing leaves
    assert Event.objects.get(name="view_preview").state == "skipped"


# --- 5: several copies ----------------------------------------------------------------------------

def test_several_copies_in_one_parcel_are_paid_and_printed_together(reader, issue):
    order = order_it(reader, issue, copies="3")
    assert (order.copies, order.price_pence, order.payment.amount_pence) == (3, 8970, 8970)
    shown = page(reader, f"/order/{order.reference}/")
    assert "3 copies at £29.90" in shown and shown.count("£89.70") >= 2
    assert reader.post(f"/magazine/{issue.pk}/print/", HOME | {"copies": "9"}).status_code == 422
    with pytest.raises(offers.Blocked):
        offers.for_sale(issue.product, issue.page_count, "SW1A 1AA", 6)


# --- 6: codes -------------------------------------------------------------------------------------

def test_a_code_lowers_the_price_counts_its_use_and_its_campaign(reader, issue):
    wedding = Campaign.objects.create(name="Wedding", utm_campaign="wedding-2027")
    Discount.objects.create(code="WEDDING15", percent=15, campaign=wedding, most_uses=1)
    Discount.objects.create(code="PDFONLY", pence=300, applies=Discount.PDF)
    order = order_it(reader, issue)
    for code, words in (("nope", "do not know this code"), ("PDFONLY", "for the PDF only")):
        reply = reader.post(f"/order/{order.reference}/", {"action": "code", "code": code}, follow=True).content.decode()
        assert words in reply
    reader.post(f"/order/{order.reference}/", {"action": "code", "code": "wedding15"})
    order.refresh_from_db()
    assert (order.payment.discount_code, order.payment.discount_pence, order.payment.amount_pence, order.price_pence) == ("WEDDING15", 448, 2542, 2542)
    assert "Code WEDDING15" in page(reader, f"/order/{order.reference}/")
    order = pay(reader, order)
    payment = Payment.objects.get(pk=order.payment_id)
    assert payment.state == "paid" and payment.came_from.get("campaign") == "wedding-2027" and Discount.objects.get(code="WEDDING15").used == 1


def test_a_code_never_goes_under_the_least_profit(reader, issue):
    Discount.objects.create(code="HALF", percent=90)
    order = order_it(reader, issue)
    said = reader.post(f"/order/{order.reference}/", {"action": "code", "code": "HALF"}, follow=True).content.decode()
    order.refresh_from_db()
    assert "cannot be used on this order" in said and order.payment.amount_pence == 2990 and not order.payment.discount_code


def test_a_code_that_ran_out_is_taken_off_before_paying(reader, issue):
    Discount.objects.create(code="ONCE", pence=200, most_uses=1)
    order = order_it(reader, issue)
    reader.post(f"/order/{order.reference}/", {"action": "code", "code": "ONCE"})
    Discount.objects.update(used=1)
    said = reader.post(f"/order/{order.reference}/", {"action": "pay", "agree": "1"}, follow=True).content.decode()
    order.refresh_from_db()
    assert "no longer works" in said and order.payment.state == "pending" and order.payment.amount_pence == 2990



def test_an_open_checkout_holds_the_last_use_of_a_code_and_lets_it_go_when_it_closes(reader, issue, monkeypatch):
    from types import SimpleNamespace

    from apps.orders import discounts, payments

    Discount.objects.create(code="ONCE", pence=200, most_uses=1)
    order = order_it(reader, issue)
    reader.post(f"/order/{order.reference}/", {"action": "code", "code": "ONCE"})
    first = Payment.objects.get(pk=order.payment_id)
    sessions = SimpleNamespace(create=lambda *a, **k: SimpleNamespace(id="cs_1", url="https://pay.example/1", livemode=False), expire=lambda *a: None)
    monkeypatch.setattr(payments, "client", lambda: SimpleNamespace(v1=SimpleNamespace(checkout=SimpleNamespace(sessions=sessions))))
    payments.open_checkout(first, "http://testserver")
    second = Payment.objects.create(user=first.user, issue=issue, product=first.product, format=first.format, amount_pence=2790,
                                    discount_code="ONCE", discount_pence=200)
    with pytest.raises(offers.Blocked, match="ONCE no longer works"):
        payments.open_checkout(second, "http://testserver")        # both pressed Pay: only one may take the last use
    second.refresh_from_db()
    assert (second.discount_code, second.amount_pence, second.session_until) == ("", 2990, None)
    with pytest.raises(offers.Blocked, match="used as often"):
        discounts.find("ONCE", first.format, second)
    assert discounts.find("ONCE", first.format, first)              # its own hold does not count against it
    Payment.objects.filter(pk=first.pk).update(state=Payment.EXPIRED)
    assert discounts.find("ONCE", first.format, second)             # the checkout closed: the use is free again

# --- 7: a gift -------------------------------------------------------------------------------------

def test_a_gift_goes_to_them_and_a_note_only_once_the_printer_takes_one(reader, issue):
    assert 'name="gift_note"' not in page(reader, f"/magazine/{issue.pk}/print/")
    order = order_it(reader, issue, gift="1", gift_note="Happy birthday")
    assert order.gift and order.gift_note == ""
    PrintRates.objects.update_or_create(pk=1, defaults={"gift_notes_open": True})
    assert 'name="gift_note"' in page(reader, f"/magazine/{issue.pk}/print/")
    order = order_it(reader, issue, gift="1", gift_note="Happy birthday")
    assert order.gift_note == "Happy birthday" and "with your note" in page(reader, f"/order/{order.reference}/")


# --- 8, 10: something wrong, delivered ------------------------------------------------------------

def photo(tmp_path):
    path = tmp_path / "broken.jpg"
    make_image(path, size=(800, 600))
    return SimpleUploadedFile("broken.jpg", path.read_bytes(), "image/jpeg")


def test_something_wrong_is_said_with_a_photo_and_seen_in_the_admin(reader, issue, tmp_path):
    order = order_it(reader, issue)
    assert reader.get(f"/order/{order.reference}/problem/").status_code == 302          # not paid: nothing to report
    order = pay(reader, order)
    reader.post(f"/order/{order.reference}/problem/", {"kind": "damaged", "text": "The cover is torn.", "photo": photo(tmp_path)})
    (report,) = Report.objects.all()
    assert report.photo_path.exists() and report.state == "open"
    other = Client()
    assert other.get(f"/order/{order.reference}/problem/").status_code == 302
    admin = Client()
    boss(admin)
    assert admin.get(f"/orders/report/{report.pk}/photo/", **ADMIN).status_code == 200
    assert "customer report" in admin.get("/", **ADMIN).content.decode()
    report.delete()
    assert not report.photo_path.exists()


def test_delivered_by_the_customer_or_the_admin(reader, issue):
    order = pay(reader, order_it(reader, issue))
    assert reader.post(f"/order/{order.reference}/arrived/").status_code == 302
    order.refresh_from_db()
    assert not order.delivered_at                                                      # not shipped yet
    Order.objects.filter(pk=order.pk).update(shipped_at=timezone.now())
    assert "It has arrived" in page(reader, "/account/orders/")
    reader.post(f"/order/{order.reference}/arrived/")
    order.refresh_from_db()
    assert order.delivered_at and order.delivered_by == "the customer" and order.steps[-1]["state"] == "now"



def test_after_sending_the_date_stays_and_nothing_asks_whether_it_has_come(reader, issue):
    order = pay(reader, order_it(reader, issue))
    Order.objects.filter(pk=order.pk).update(shipped_at=timezone.now())
    order.refresh_from_db()
    main = page(reader, "/account/orders/")
    assert f"Sent on {timezone.localtime(order.shipped_at):%a} " in main and "Usually arrives " in main
    Order.objects.filter(pk=order.pk).update(arrives_by=timezone.localdate() - timedelta(days=1))
    main = page(reader, "/account/orders/")
    assert "Not arrived yet?" not in main and "?kind=missing" not in main            # only the general form, which can say it too
    assert f"/order/{order.reference}/problem/" in main and "Tell us how it went" in main
    assert re.search(r'value="missing"[^>]*checked', page(reader, f"/order/{order.reference}/problem/?kind=missing"))
    order.refresh_from_db()
    assert not order.delivered_at                                   # nothing is marked delivered or lost by itself


def test_sent_late_the_customer_gets_royal_mails_days_from_that_day_and_never_fewer(reader, issue):
    from apps.orders import delays
    from apps.orders.templatetags.arrival import arrives, moved
    from apps.orders.workdays import move

    order = pay(reader, order_it(reader, issue))
    said = (order.arrives_from, order.arrives_by)
    sent_on_time = move(order.arrives_by, -10)
    order.ship_from, order.ship_by = delays.after_shipping(sent_on_time)
    assert delays.window(order) == said and not moved(order)                       # sent in time: what was said stays
    rates = PrintRates.objects.get(pk=1)
    late = timezone.make_aware(timezone.datetime.combine(order.arrives_by, timezone.datetime.min.time())) + timedelta(hours=12)
    order.ship_from, order.ship_by = delays.after_shipping(late)
    assert order.ship_by == move(order.arrives_by, rates.post_to) and delays.window(order) == (order.ship_from, order.ship_by)
    assert moved(order) and delays.promised(order) == order.ship_by and arrives(order)
    order.new_estimate = order.ship_by + timedelta(days=5)                         # a person said a later day: it stays
    assert delays.promised(order) == order.new_estimate


def test_the_printers_word_that_it_left_keeps_the_days_and_the_email_says_them(reader, issue, mailing):
    from apps.orders import delays, production
    from apps.orders.printer import Simulated

    order = pay(reader, order_it(reader, issue))
    placed = Simulated.put(order.reference, stage="Dispatched", shipped_at=timezone.now().isoformat(), carrier="Royal Mail Tracked 48", tracking_number="T1")
    Order.objects.filter(pk=order.pk).update(production=Order.PRINTING, provider_id=placed.id, arrives_from=timezone.localdate() - timedelta(days=9),
                                             arrives_by=timezone.localdate() - timedelta(days=6))
    production.sync(order.pk)
    order.refresh_from_db()
    assert order.shipped_at and (order.ship_from, order.ship_by) == delays.after_shipping(order.shipped_at)
    assert "Now expected" in page(reader, "/account/orders/")


def shipped_long_enough(reader, issue, **change):
    order = pay(reader, order_it(reader, issue))
    Order.objects.filter(pk=order.pk).update(shipped_at=timezone.now() - timedelta(days=8), simulated=False,
                                             arrives_from=timezone.localdate() - timedelta(days=6), arrives_by=timezone.localdate() - timedelta(days=4), **change)
    return Order.objects.get(pk=order.pk)


def at_ten():
    return timezone.localtime().replace(hour=10)


def test_one_email_three_days_after_the_last_day_with_its_three_ways(reader, issue, mailing):
    from apps.orders import followups
    from apps.orders.models import Mail

    order = shipped_long_enough(reader, issue)
    assert followups.due(timezone.localtime().replace(hour=7)) == []               # not at night
    assert followups.due(at_ten()) == [order]
    followups.look_after(at_ten())
    followups.look_after(at_ten())
    assert Mail.objects.filter(key=f"followup-{order.reference}").count() == 1 and followups.due(at_ten()) == []


@pytest.mark.parametrize("change", ["refund", "report", "reprint", "too_soon", "no_more", "simulated"])
def test_no_email_after_a_refund_a_report_a_reprint_too_soon_or_when_refused(reader, issue, change):
    from apps.orders import followups

    order = shipped_long_enough(reader, issue)
    if change == "refund":
        Payment.objects.filter(pk=order.payment_id).update(refunded_pence=100)
    elif change == "report":
        Report.objects.create(order=order, kind=Report.PRINTING, text="Smudged", state=Report.CLOSED)
    elif change == "reprint":
        order = Order.objects.create(**{f.name: getattr(order, f.name) for f in Order._meta.concrete_fields
                                        if f.name not in ("id", "reference", "cover_token", "reprint_of")}, reprint_of=order)   # the reprint itself
    elif change == "too_soon":
        Order.objects.filter(pk=order.pk).update(arrives_by=timezone.localdate() - timedelta(days=2))
    elif change == "no_more":
        from urllib.parse import urlparse

        Client().get(urlparse(followups.no_more_link(order.payment.user)).path)
        assert Profile.objects.get(user=order.payment.user).followups is False
    elif change == "simulated":
        Order.objects.filter(pk=order.pk).update(simulated=True)
    assert order.pk not in [o.pk for o in followups.due(at_ten())]


def test_the_customer_says_how_it_went_once(reader, issue):
    from apps.orders.models import Feedback

    order = shipped_long_enough(reader, issue)
    assert "How was it?" in page(reader, f"/order/{order.reference}/how-was-it/")
    assert reader.post(f"/order/{order.reference}/how-was-it/", {"stars": "5", "text": "Lovely"}).status_code == 302
    reader.post(f"/order/{order.reference}/how-was-it/", {"stars": "1"})
    assert Feedback.objects.get().stars == 5 and "Tell us how it went" not in page(reader, "/account/orders/")
    assert "Recommend Chique" in Client().get("/recommend/").content.decode()


def test_a_preview_counts_as_opened_only_when_its_owner_sees_it_once(reader, issue):
    from apps.marketing import report

    Issue.objects.update(origin="upload", came_from={"source": "google", "medium": "cpc", "campaign": "x"})
    today = timezone.localdate()
    (row,) = report.funnel(today, today)
    assert (row["made"], row["built"], row["previews"]) == (1, 1, 0)           # made by the worker, not yet seen
    assert f'data-opened="/magazine/{issue.pk}/opened/"' in page(reader, f"/magazine/{issue.pk}/")
    (row,) = report.funnel(today, today)
    assert row["previews"] == 0                                                   # the page was prepared, its cover not seen yet
    reader.post(f"/magazine/{issue.pk}/opened/")                                  # the browser says the cover is on the screen
    reader.post(f"/magazine/{issue.pk}/opened/")
    (row,) = report.funnel(today, today)
    assert row["previews"] == 1 and Issue.objects.get().opened_at
    assert "data-opened" not in page(reader, f"/magazine/{issue.pk}/")
    assert list(Event.objects.values_list("name", flat=True)) == ["view_preview"]


def test_before_paying_places_without_words_are_said_once_and_nothing_is_held_up(reader, issue):
    from apps.magazines.services import empty_places

    empty = empty_places(issue)
    assert empty and empty["count"] > 0 and "?page=" in empty["href"]           # sample text: no story was written here
    said = f"{empty['count']} place"
    assert said in page(reader, f"/magazine/{issue.pk}/unlock/?country=GB") and empty["href"] in page(reader, f"/magazine/{issue.pk}/unlock/?country=GB")
    order = order_it(reader, issue)
    assert "will be empty in print" in page(reader, f"/order/{order.reference}/")
    for u in issue.units.all():                                                # written everywhere, or emptied on purpose
        u.content = u.content | {"edited": [*u.content.get("edited", []), *u.content.get("placeholder", {})]}
        u.save(update_fields=["content"])
    assert empty_places(issue) is None and "will be empty in print" not in page(reader, f"/order/{order.reference}/")
    order = pay(reader, order)
    assert order.payment.state == "paid"                                        # nothing was held up


def test_before_paying_the_list_of_the_editor_is_said_in_short_and_a_missing_name_is_on_it(reader, issue):
    from html import unescape

    from apps.magazines.views import to_check

    for u in issue.units.all():                                                # nothing empty: only what is told below
        u.content = u.content | {"edited": [*u.content.get("edited", []), *u.content.get("placeholder", {})]}
        u.save(update_fields=["content"])
    Issue.objects.filter(pk=issue.pk).update(brief={"details": "Zebulon, 24 September, Galați"})
    issue.refresh_from_db()
    assert not any("Not mentioned" in line for line in (to_check(issue) or {"lines": []})["lines"])       # not written by us yet: nothing could be
    Issue.objects.filter(pk=issue.pk).update(story="1")
    issue.refresh_from_db()
    found = to_check(issue)
    assert "Not mentioned in any text: Zebulon, 24 September, Galați" in found["lines"] and found["href"].endswith("&check=1")
    paying = unescape(page(reader, f"/magazine/{issue.pk}/unlock/?country=GB"))
    assert all(line in paying for line in found["lines"]) and found["href"] in paying
    editor = unescape(page(reader, f"/magazine/{issue.pk}/"))
    assert "\"root\": \"gala" in editor
    unit = next(u for u in issue.units.order_by("first_page")[1:] if u.content["texts"])
    slot = next(s for s in unit.content["texts"])
    unit.content = unit.content | {"texts": unit.content["texts"] | {slot: "Zebulon în Galațiul lui, 24 septembrie"}}
    unit.instance = unit.instance | {"elements": [e | ({"sample": False} if e.get("slot") == slot else {}) for e in unit.instance["elements"]], "crowded": [slot]}
    unit.save(update_fields=["content", "instance"])
    lines = to_check(issue)["lines"]
    assert not any("Not mentioned" in line for line in lines) and any("too close" in line for line in lines)      # named now; and too close to another
    order = order_it(reader, issue)
    assert "too close" in unescape(page(reader, f"/order/{order.reference}/"))
    assert pay(reader, order).payment.state == "paid"                           # nothing is held up


# --- 11: the one reminder --------------------------------------------------------------------------

def test_one_reminder_only_when_asked_for_and_confirmed(client, issue, mailing):
    client.post("/sign-up/", {"email": "mia@example.com", "password": "correct-horse-9", "news": "1"})
    user = User.objects.get()
    Issue.objects.filter(pk=issue.pk).update(owner=user, updated_at=timezone.now() - timedelta(days=3))
    outbox.outbox.clear()
    assert letters.remind() == 0                                                      # the address is not confirmed yet
    letters.mark_confirmed(user)
    assert letters.remind() == 1 and letters.remind() == 0 and Reminder.objects.count() == 1
    (message,) = outbox.outbox
    assert message.to == ["mia@example.com"] and f"/magazine/{issue.pk}/" in message.body
    client.get(re.search(r"https://shelf\.example(/no-reminders/\S+)", message.body).group(1))
    assert not Profile.objects.get(user=user).news


def test_no_reminder_without_the_tick(client, issue, mailing):
    client.post("/sign-up/", {"email": "mia@example.com", "password": "correct-horse-9"})
    user = User.objects.get()
    letters.mark_confirmed(user)
    Issue.objects.filter(pk=issue.pk).update(owner=user, updated_at=timezone.now() - timedelta(days=3))
    assert letters.remind() == 0


# --- 12: the invoice -------------------------------------------------------------------------------

def test_an_invoice_once_with_numbers_one_after_the_other(reader, issue, monkeypatch):
    from apps.orders import invoices

    us = {"name": "Ola Technologies Ltd", "address": "1 Fleet Street", "city": "London", "country": "United Kingdom", "vat_number": "", "email": "a@b.c"}
    monkeypatch.setattr(invoices, "company", lambda: us)
    order = pay(reader, order_it(reader, issue))
    assert "An invoice for a business" in page(reader, "/account/orders/")
    reader.post(f"/invoice/{order.payment_id}/", {"buyer": "Acme Ltd", "buyer_address": "2 Main Road\nLeeds", "buyer_vat": "GB123456789"})
    shown = page(reader, f"/invoice/{order.payment_id}/")
    assert "SE-000001" in shown and "Acme Ltd" in shown and "No VAT is charged" in shown and "£29.90" in shown
    reader.post(f"/invoice/{order.payment_id}/", {"buyer": "Other", "buyer_address": "x"})
    assert Invoice.objects.get().buyer == "Acme Ltd"                                  # never changed afterwards
    assert Client().get(f"/invoice/{order.payment_id}/").status_code == 302


def test_with_a_vat_number_the_invoice_shows_vat(reader, issue, monkeypatch, settings):
    from apps.orders import invoices

    monkeypatch.setattr(invoices, "company", lambda: {"name": "Us", "address": "1 Fleet Street", "city": "London", "vat_number": "GB999"})
    monkeypatch.setattr(invoices, "vat_rate", lambda: __import__("decimal").Decimal(20))
    order = pay(reader, order_it(reader, issue))
    made = invoices.make(order.payment, "Acme", "Leeds")
    assert (made.net_pence, made.vat_pence, made.total_pence) == (2492, 498, 2990)


def test_signed_in_my_magazines_and_its_number_are_under_the_name(reader, issue):
    main = page(reader, "/")
    assert 'class="my-icon"' not in main and 'aria-controls="my-menu"' not in main
    assert re.search(r'id="me-list"><ul><li><a class="mine" href="/account/">My Magazines <span class="count"', main)
    assert re.search(r'aria-controls="me-list"><span>[^<]*</span><b class="count" aria-hidden="true">\d+</b>', main)
    assert 'class="my-icon"' in Client().get("/").content.decode()                  # signed out it stays as it was


def test_the_editor_has_what_to_check_before_printing(reader, issue):
    from apps.magazines.services import empty_places

    main = page(reader, f"/magazine/{issue.pk}/")
    assert 'id="issues"' in main and "Leave it empty" in main and 'data-ppi="' in main
    assert 'class="spot words' in main and " sample" in main                   # places with sample text are marked in the pages
    before = empty_places(issue)["count"]
    unit = issue.units.order_by("first_page").first()
    slot = next(s for s in unit.content.get("placeholder", {}) if not unit.content.get("texts", {}).get(s))
    owner = next(u for u in issue.units.order_by("first_page") if slot in u.content.get("placeholder", {}))
    assert reader.post(f"/magazine/{issue.pk}/text/{owner.pk}/", {"slot": slot, "value": ""}).status_code == 200      # Leave it empty
    assert (empty_places(issue) or {"count": 0})["count"] == before - 1          # neither counted in the pages nor before paying
