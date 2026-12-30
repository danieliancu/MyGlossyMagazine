"""Printed copies: the address and the offer, paying, the two files, sending them once, what the printer says, and the emails."""
import base64
import hashlib
import hmac
import io
import json
import threading
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace as Thing
from urllib.parse import urlsplit

import httpx
import pytest
import stripe
from django.contrib.auth.models import User
from django.core import mail as outbox
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError, connection
from django.test import Client
from django.utils import timezone
from PIL import Image
from pypdf import PdfReader

from apps.access.models import Payment
from apps.jobs.models import Job
from apps.library.expiry import delete_magazine, purge
from apps.library.models import Photo
from apps.magazines import services
from apps.magazines.models import Issue, Unit
from apps.magazines.products import get_product
from apps.orders import mail, offers, payments, production
from apps.orders.models import Hook, Mail, Order, OrderFile, PrintSetup, setup_of
from apps.orders.printer import Bookvault, NotSetUp, Placed, PrinterDown, PrinterError, Service, Simulated

from .conftest import work
from .test_acceptance import boss, make, start, tiny

pytestmark = pytest.mark.django_db
HOME = {"name": "Ana Popescu", "line1": "1 High Street", "line2": "", "town": "London", "county": "", "postcode": "sw1a1aa", "phone": ""}
ADMIN = {"HTTP_HOST": "admin.localhost"}


@pytest.fixture
def reader(client, issue):
    """Signed in, and looking at a magazine of 12 pages."""
    client.post("/sign-up/", {"email": "reader@example.com", "password": "correct-horse-9"})
    Issue.objects.update(owner=User.objects.get())
    return client


def order_it(client, issue, **where):
    reply = client.post(f"/magazine/{issue.pk}/print/", HOME | where)
    assert reply.status_code == 302, reply.content.decode()[:3000]
    return Order.objects.get(reference=reply.url.strip("/").split("/")[-1])


def pay(client, order):
    client.post(f"/order/{order.reference}/", {"action": "pay", "agree": "1"})
    order.refresh_from_db()
    return order


def bought(client, issue, run=True):
    order = pay(client, order_it(client, issue))
    if run:
        work()
        order.refresh_from_db()
    return order


def said(order):
    return " | ".join(order.events.values_list("text", flat=True))


def page(client, path, **more):
    return client.get(path, **more).content.decode()


# --- what is sold ---------------------------------------------------------------------------------

def test_the_editions_are_what_the_printer_can_make():
    standard, premium = get_product("standard"), get_product("premium")
    assert [(n, standard.inside(n)) for n in standard.pages] == [(12, 8), (16, 12), (20, 16), (24, 20), (28, 24), (32, 28), (36, 32)]
    assert [(n, premium.inside(n)) for n in premium.pages] == [(40, 36), (48, 44), (64, 60)]
    for wrong in (8, 13, 30, 34, 40, 44):
        with pytest.raises(ValueError):
            standard.inside(wrong)
    assert (standard.price_pence, premium.price_pence) == (2990, 3990)
    assert (standard.print.binding, standard.print.text_gsm, premium.print.binding, premium.print.text_gsm) == ("SaddleStitch", 115, "PerfectBound", 150)


def test_a_printed_copy_from_the_address_to_the_files(reader, issue):
    asked = page(reader, f"/magazine/{issue.pk}/unlock/?country=GB")
    assert "Standard delivery: FREE" in asked and "£29.90" in asked and "Order Standard" in asked
    order = order_it(reader, issue)
    assert (order.postcode, order.pages, order.price_pence, order.delivery_charged_pence, order.production) == ("SW1A 1AA", 12, 2990, 0, "waiting")
    assert order.service_name.startswith("Royal Mail") and order.service_tracked
    shown = page(reader, f"/order/{order.reference}/")
    assert shown.count("£29.90") >= 2 and "Standard delivery<small>Usually arrives" in shown and "</small></th><td>FREE" in shown and "worldwide" not in shown
    assert reader.get(f"/order/{order.reference}/page-12.jpg").status_code == 200 and reader.get(f"/order/{order.reference}/page-13.jpg").status_code == 404
    reader.post(f"/order/{order.reference}/", {"action": "pay"})
    assert Payment.objects.get().state == "pending"                         # nothing agreed to
    order = pay(reader, order)
    payment = order.payment
    assert (payment.state, payment.amount_pence, payment.format, payment.simulated) == ("paid", 2990, "print", True) and order.received_at
    work()
    order.refresh_from_db()
    issue.refresh_from_db()
    assert order.production == "ready" and not order.review and issue.access == "unlocked"
    assert not Simulated.placed()                                           # manual: nothing goes to the printer by itself
    assert order.files.count() == 2 and "order " + order.reference in page(reader, "/account/orders/")
    assert page(Client(), "/account/orders/") == ""                        # nobody else's business


def test_a_stranger_sees_no_order(reader, issue):
    order, other = order_it(reader, issue), Client()
    other.post("/sign-up/", {"email": "eva@example.com", "password": "correct-horse-9"})
    for path in (f"/order/{order.reference}/", f"/order/{order.reference}/page-1.jpg", f"/payment/{order.payment_id}/"):
        assert other.get(path).status_code == 404 and Client().get(path).status_code == 302


def test_the_pdf_alone_needs_no_address_and_no_printer(reader, issue, settings):
    settings.BOOKVAULT = settings.BOOKVAULT | {"provider": "off"}
    reader.post(f"/magazine/{issue.pk}/unlock/", {"action": "start", "product": "pdf"})
    assert "delivery" not in page(reader, f"/magazine/{issue.pk}/unlock/").split("<main>")[1].split("</main>")[0].lower()
    reader.post(f"/magazine/{issue.pk}/unlock/", {"action": "pay", "agree": "1"})
    payment = Payment.objects.get()
    assert (payment.state, payment.format, payment.amount_pence) == ("paid", "pdf", 990) and not Order.objects.exists() and not Job.objects.filter(kind="prepare_order").exists()
    assert Mail.objects.get().key == f"paid-{payment.pk}"


def test_only_the_edition_it_was_made_as_can_be_ordered(reader, issue):
    reply = reader.post(f"/magazine/{issue.pk}/unlock/", {"action": "start", "product": "premium", "country": "GB"}, follow=True)
    assert "Make it as Premium first" in reply.content.decode()
    Issue.objects.update(product="premium")                                 # 12 pages cannot be bound like this
    reply = reader.get(f"/magazine/{issue.pk}/print/", follow=True).content.decode()
    assert "this magazine has 12" in reply and not Order.objects.exists()


@pytest.mark.parametrize("postcode,good", [("BT1 5GS", True), ("iv2 3pp", True), ("ZE1 0HB", True), ("HS1 2BW", True), ("TR21 0JJ", True),
                                           ("JE2 3AB", False), ("GY1 1AA", False), ("IM1 1AA", False), ("75001", False), ("", False)])
def test_the_whole_kingdom_and_nothing_beyond(postcode, good):
    if good:
        assert offers.postcode_of(postcode).replace(" ", "") == postcode.upper().replace(" ", "")
        assert offers.for_sale("standard", 12, postcode).service.royal_mail
    else:
        with pytest.raises(offers.Blocked):
            offers.postcode_of(postcode)


def test_without_royal_mail_nothing_is_sold_and_no_other_carrier_takes_its_place(reader, issue, monkeypatch):
    monkeypatch.setattr(Simulated, "services", [Service(3, "DPD Next Day", True, 100)])
    reply = reader.post(f"/magazine/{issue.pk}/print/", HOME | {"postcode": "ZE1 0HB"})
    assert reply.status_code == 422 and "cannot deliver a printed copy to this postcode" in reply.content.decode()
    assert not Order.objects.exists() and not Payment.objects.exists()


def test_the_postcode_comes_first_and_says_one_of_three_things(reader, issue, monkeypatch):
    check = lambda code: reader.get(f"/magazine/{issue.pk}/print/postcode/", {"postcode": code}).json()
    form = page(reader, f"/magazine/{issue.pk}/print/")
    assert form.index('name="postcode"') < form.index('name="name"') and 'id="check"' in form
    good = check("sw1a1aa")
    assert good["ok"] and good["postcode"] == "SW1A 1AA" and " – " in good["arrival"]
    islands = check("JE2 3AB")
    assert not islands["ok"] and "Channel Islands" in islands["said"] and islands["pdf"] == f"/magazine/{issue.pk}/unlock/"
    monkeypatch.setattr(Simulated, "services", [Service(3, "DPD Next Day", True, 100)])
    assert check("ZE1 0HB") == {"ok": False, "said": offers.NOWHERE, "pdf": f"/magazine/{issue.pk}/unlock/", "later": False}
    monkeypatch.setattr(Simulated, "down", "deliveries")
    down = check("SW1A 1AA")
    assert down["said"] == "We cannot confirm delivery to this postcode just now. Nothing was charged. Try again in a few minutes, or take the PDF."
    assert down["later"] and not Order.objects.exists() and not Payment.objects.exists()
    assert "Get the PDF instead" in reader.post(f"/magazine/{issue.pk}/print/", HOME).content.decode()    # without the script, the same


def test_the_arrival_is_an_estimate_in_working_days_kept_with_the_order(reader, issue, monkeypatch):
    from apps.orders.models import PrintRates

    friday = timezone.make_aware(timezone.datetime(2027, 1, 1, 12))
    assert offers.arrival(friday) == (timezone.datetime(2027, 1, 8).date(), timezone.datetime(2027, 1, 13).date())    # 5 and 8 working days
    assert offers.arrival_words(offers.arrival(friday)) == "Fri 8 – Wed 13 January"
    assert offers.arrival_words((timezone.datetime(2026, 12, 30).date(), timezone.datetime(2027, 1, 2).date())) == "Wed 30 December – Sat 2 January"
    assert "Usually arrives " in page(reader, f"/magazine/{issue.pk}/print/")
    order = bought(reader, issue)
    assert (order.arrives_from, order.arrives_by) == offers.arrival(order.payment.paid_at)
    words = offers.arrival_words((order.arrives_from, order.arrives_by))
    assert f"Usually arrives {words}" in page(reader, "/account/orders/")
    PrintRates.objects.update(making_to=9)                  # changed later: what was said to this order stays
    order.refresh_from_db()
    assert offers.arrival_words((order.arrives_from, order.arrives_by)) == words


def test_only_a_real_delay_is_told_and_each_date_once(reader, issue):
    from apps.orders import delays

    order = bought(reader, issue)
    delays.look_after()
    assert not delays.why(order) and not Mail.objects.filter(key__startswith="delayed").exists()     # waiting within the window is no delay
    Order.objects.filter(pk=order.pk).update(arrives_by=timezone.localdate() + timedelta(days=1))
    order.refresh_from_db()
    assert "Royal Mail" in delays.why(order)
    for _ in range(3):
        delays.look_after()
    assert list(Mail.objects.filter(key__startswith="delayed").values_list("key", flat=True)) == [f"delayed-{order.reference}-1"]
    assert "It is taking longer than we said." in page(reader, "/account/orders/")
    assert [o.pk for o in delays.at_risk()] == [order.pk]

    client = Client()                                                                # the reader stays signed in as the reader
    boss(client)
    seen = page(client, f"/orders/order/{order.pk}/change/", **ADMIN)
    assert "At risk of arriving late" in seen and "Give a new estimate" in seen
    later = timezone.localdate() + timedelta(days=21)
    client.post(f"/orders/order/{order.pk}/do/estimate/", {"date": later.isoformat(), "note": "The printer had a machine down."}, **ADMIN)
    order.refresh_from_db()
    assert (order.new_estimate, order.delays) == (later, 2) and Mail.objects.filter(key=f"delayed-{order.reference}-2").exists()
    mine = page(reader, "/account/orders/")
    assert f"Now expected {offers.said_day(later)}" in mine and "The printer had a machine down." in mine
    delays.look_after()
    assert Mail.objects.filter(key__startswith="delayed").count() == 2 and not delays.why(order)        # the new date is not at risk
    client.post(f"/orders/order/{order.pk}/do/quiet/", **ADMIN)
    assert "taking longer" not in page(reader, "/account/orders/")
    assert "taking longer" in mail.render_to_string("mail/order.txt", {"what": "delayed", "order": order, "title": "T", "edition": "Standard"})


def test_tracking_only_while_enough_is_left(monkeypatch):
    with_it, without = Service(2, "Royal Mail Tracked 48", True, 900), Service(1, "Royal Mail 2nd Class", False, 310)
    monkeypatch.setattr(Simulated, "services", [with_it, without])
    assert offers.for_sale("standard", 12, "SW1A 1AA").service == with_it
    setup_of("standard")
    PrintSetup.objects.update(min_margin_pence=2000)
    assert offers.for_sale("standard", 12, "SW1A 1AA").service == without
    PrintSetup.objects.update(min_margin_pence=2400)
    with pytest.raises(offers.Blocked) as caught:
        offers.for_sale("standard", 12, "SW1A 1AA")
    assert "would be left" in caught.value.reason and "£" not in str(caught.value)          # our costs are nobody else's business


def test_the_margin_is_reckoned_in_whole_pence(settings):
    settings.STRIPE = settings.STRIPE | {"fee_percent": "1.5", "fee_fixed_pence": 20}
    settings.PRINT_VAT_PERCENT, settings.PRINT_COST_VAT_PERCENT, settings.PRINT_MIN_MARGIN_PENCE = "20", "20", 100
    found = offers.offer("standard", 12, "SW1A 1AA")
    assert (found.production, found.delivery, found.tax, found.vat, found.fee) == (314, 390, 141, 499, 65)
    assert found.margin == 2990 - 314 - 390 - 141 - 499 - 65
    assert all(type(v) is int for v in (found.tax, found.vat, found.fee, found.margin))


def test_nothing_is_sold_while_a_rate_or_a_confirmation_is_missing(settings, reader, issue):
    settings.STRIPE = settings.STRIPE | {"key": "sk_test_x", "webhook_secret": "whsec_x"}
    lost = offers.missing("standard")
    for name in ("STRIPE_FEE_PERCENT", "PRINT_VAT_PERCENT", "PRINT_COST_VAT_PERCENT", "STRIPE_FEE_FIXED_PENCE", "PRINT_MIN_MARGIN_PENCE"):
        assert name in lost
    assert any("inside of the cover" in t for t in lost) and any("proof" in t for t in lost) and not offers.on_sale("standard")
    assert reader.get(f"/magazine/{issue.pk}/print/").status_code == 302 and not Order.objects.exists()
    with pytest.raises(NotSetUp):
        offers.rates()


def test_an_old_offer_is_asked_for_again_before_paying(reader, issue, monkeypatch):
    order = order_it(reader, issue)
    Order.objects.update(quoted_at=timezone.now() - timedelta(hours=2))
    monkeypatch.setattr(Simulated, "services", [Service(7, "Royal Mail Tracked 24", True, 450)])
    order = pay(reader, order)
    assert (order.service_id, order.delivery_pence, order.price_pence, order.payment.state) == (7, 450, 2990, "paid")


def test_an_old_offer_that_cannot_be_renewed_is_not_paid(reader, issue, monkeypatch):
    order = order_it(reader, issue)
    Order.objects.update(quoted_at=timezone.now() - timedelta(hours=2))
    monkeypatch.setattr(Simulated, "down", "deliveries")
    assert pay(reader, order).payment.state == "pending" and order.received_at is None


# --- the originals --------------------------------------------------------------------------------

def big(seed, size=(3000, 2333)):
    return tiny(seed, size)


def smaller(data, size=(900, 700)):
    buffer = io.BytesIO()
    Image.open(io.BytesIO(data)).resize(size, Image.Resampling.LANCZOS).save(buffer, "JPEG", quality=85)
    return buffer.getvalue()


def test_no_printed_copy_before_every_original_has_arrived(client):
    client.post("/sign-up/", {"email": "reader@example.com", "password": "correct-horse-9"})
    pk, whole = start(client), [big(i) for i in range(9)]
    rows = [client.post(f"/magazine/{pk}/upload/", {"photo": SimpleUploadedFile(f"p{i}.jpg", smaller(data), "image/jpeg"), "shrunk": "1"}).json() for i, data in enumerate(whole)]
    assert all(r["original"] == f"/magazine/{pk}/originals/" for r in rows)
    client.post(f"/magazine/{pk}/build/")
    (job,) = work()
    assert client.get(f"/job/{job.pk}/")["Location"] == f"/magazine/{pk}/?cover=1"     # it opens at its cover at once
    waiting = page(client, f"/magazine/{pk}/?cover=1")
    assert "Saving your original photos" in waiting and "0 of 9" in waiting                # and says that they are still arriving
    crops = [u.content["photos"] for u in Unit.objects.all()]
    refused = client.post(f"/magazine/{pk}/print/", HOME, follow=True).content.decode()
    assert "still saving your original photos" in refused and not Order.objects.exists()
    choosing = page(client, f"/magazine/{pk}/unlock/?country=GB")
    assert "<button disabled>Order Standard</button>" in choosing and ">Get the PDF</button>" in choosing
    wrong = client.post(f"/magazine/{pk}/originals/", {"photo": SimpleUploadedFile("x.jpg", big(99), "image/jpeg"), "id": rows[0]["id"]})
    assert wrong.status_code == 422 and wrong.json()["left"] == 9                # another picture never takes its place
    for i, data in enumerate(whole):
        more = {"id": rows[i]["id"]} if i % 2 else {}                            # the others were chosen again: we find out which they are
        reply = client.post(f"/magazine/{pk}/originals/", {"photo": SimpleUploadedFile(f"p{i}.jpg", data, "image/jpeg")} | more)
        assert reply.json()["left"] == 8 - i, reply.json()
    assert "Saving your original photos" not in page(client, f"/magazine/{pk}/")              # nothing left to wait for
    photo = Photo.objects.get(pk=rows[0]["id"])
    assert (photo.width, photo.height) == (3000, 2333) and not photo.waits
    assert [u.content["photos"] for u in Unit.objects.all()] == crops
    order = bought(client, Issue.objects.get())
    assert order.production == "ready", order.review
    widest = max(image.image.width for p in PdfReader(order.files.get(kind="inside").path).pages for image in p.images)
    assert widest > 900                                                          # printed from the originals


# --- the files -------------------------------------------------------------------------------------

mm = lambda v: round(float(v) / 72 * 25.4, 1)


def sizes(pdf):
    return {(mm(p.mediabox.width), mm(p.mediabox.height), mm(p.trimbox.width), mm(p.trimbox.height)) for p in pdf.pages}


def test_two_files_the_inside_and_the_cover_printed_on_both_sides(reader, issue):
    order = bought(reader, issue)
    inside, cover = (PdfReader(order.files.get(kind=k).path) for k in ("inside", "cover"))
    assert len(inside.pages) == 8 and sizes(inside) == {(216, 303, 210, 297)}
    assert len(cover.pages) == 2 and sizes(cover) == {(426, 303, 420, 297)}
    # a word of the cover other than the magazine's title, which also stands at the top of every page inside
    words = lambda unit: next((e["text"].split()[0] for e in unit.instance["elements"] if e["type"] == "text" and e["text"]
                               and e["text"].split()[0].lower() not in issue.title.lower()), "")
    units = list(issue.units.all())
    outside = cover.pages[0].extract_text()
    assert words(units[0]).lower() in outside.lower()
    assert words(units[0]).lower() not in inside.pages[0].extract_text().lower() or len(words(units[0])) < 4
    for file in order.files.all():
        assert not file.report["blocked"] and file.sha256 == hashlib.sha256(file.path.read_bytes()).hexdigest() and order.reference in file.filename


def test_premium_has_a_spine_and_room_for_the_glue(client):
    import numpy as np

    from apps.rendering.pdf import rasterise

    client.post("/sign-up/", {"email": "reader@example.com", "password": "correct-horse-9"})
    issue = make(client, 34, product="premium")
    assert issue.page_count == 40
    order = bought(client, issue)
    assert order.production == "ready", order.review
    spine = order.made["spine_mm"]
    assert len(PdfReader(order.files.get(kind="inside").path).pages) == 36
    cover = PdfReader(order.files.get(kind="cover").path)
    assert len(cover.pages) == 2 and sizes(cover) == {(round(426 + spine, 1), 303, round(420 + spine, 1), 297)}
    dpi = 50
    back = np.asarray(rasterise(order.files.get(kind="cover").path, 1, dpi))
    at = lambda x: int(x / 25.4 * dpi)
    assert (back[:, at(205) + 2:at(215 + spine) - 2] >= 250).all()               # white beside the spine, on both inner faces
    glue = [(u.first_page, e) for u in issue.units.all() for e in u.instance["elements"] if e["id"] == "glue"]
    assert [first for first, _ in glue] == [2, 39] or len(glue) == 2             # and the preview shows the same
    front = np.asarray(rasterise(order.files.get(kind="cover").path, 0, dpi))
    middle = front[:, at(210):at(210 + spine)]
    assert middle.std() > 0                                                      # the pictures go on over the spine


def test_what_is_changed_afterwards_does_not_touch_the_order(reader, issue):
    order = order_it(reader, issue)
    unit = next(u for u in issue.units.all() if u.content["role"] == "story")
    reader.post(f"/magazine/{issue.pk}/text/{unit.pk}/", {"slot": "headline", "value": "Zanzibar"})
    assert "You changed the magazine" in page(reader, f"/order/{order.reference}/")
    pay(reader, order)
    work()
    text = " ".join(p.extract_text() for p in PdfReader(order.files.get(kind="inside").path).pages)
    assert "zanzibar" not in text.lower()


def test_a_photo_that_disappeared_stops_the_order_and_not_another(reader, issue, settings):
    first = pay(reader, order_it(reader, issue))
    used = Photo.objects.get(pk=next(iter(issue.units.first().content["photos"].values()))["asset_id"])
    (settings.IMPORT_ROOT / used.rel_path).unlink()
    production.prepare(first.pk)
    first.refresh_from_db()
    assert first.production == "preparing" and "no longer in the folder" in first.review and not first.files.exists()
    admin = boss(reader)
    listed = page(reader, "/orders/order/?review=1", **ADMIN)
    assert first.reference in listed and "Needs manual review" in listed


# --- Stripe ---------------------------------------------------------------------------------------

class FakeStripe:
    """Remembers what it was asked, and answers with what the test says is true at Stripe."""

    def __init__(self):
        self.made, self.expired, self.sessions, self.intents = {}, [], {}, {}
        self.v1 = Thing(checkout=Thing(sessions=Thing(create=self.create, retrieve=self.retrieve, expire=lambda sid: self.expired.append(sid))),
                        payment_intents=Thing(retrieve=lambda iid, options=None: self.intents[iid]))

    def create(self, params, options):
        key = options["idempotency_key"]
        if key not in self.made:
            sid = f"cs_test_{len(self.made) + 1}"
            self.made[key] = Thing(id=sid, url=f"https://checkout.stripe.com/{sid}", livemode=False, params=params)
            self.sessions[sid] = Thing(id=sid, client_reference_id=params["client_reference_id"], payment_status="unpaid", status="open", livemode=False,
                                       amount_total=params["line_items"][0]["price_data"]["unit_amount"], currency="gbp", payment_intent=None)
        return self.made[key]

    def retrieve(self, sid, options=None):
        if sid not in self.sessions:
            raise stripe.APIConnectionError("no answer")
        return self.sessions[sid]

    def paid(self, sid, **wrong):
        row = self.sessions[sid]
        row.payment_status, row.status = "paid", "complete"
        row.payment_intent = Thing(id=f"pi_{sid}", latest_charge=Thing(balance_transaction=Thing(fee=50, currency="gbp")))
        for name, value in wrong.items():
            setattr(row, name, value)


@pytest.fixture
def till(settings, monkeypatch):
    """Stripe in its test mode, without the network. The printer stays simulated."""
    settings.STRIPE = {"key": "sk_test_x", "webhook_secret": "whsec_x", "fee_percent": "1.5", "fee_fixed_pence": 20}
    settings.PRINT_VAT_PERCENT, settings.PRINT_COST_VAT_PERCENT, settings.PRINT_MIN_MARGIN_PENCE = "0", "0", 100
    settings.EMAIL_READY, settings.PUBLIC_SITE_URL = True, "https://www.example.com"
    for product in ("standard", "premium"):
        setup_of(product)
    PrintSetup.objects.update(selling=True, cover_confirmed=True, duplex_confirmed=True, proof_approved=True)
    fake = FakeStripe()
    monkeypatch.setattr(payments, "client", lambda: fake)
    return fake


def tell(client, kind, thing, event="evt_1", secret="whsec_x"):
    body = json.dumps({"id": event, "object": "event", "type": kind, "api_version": "2026-01-01", "data": {"object": thing}})
    at = int(timezone.now().timestamp())
    sign = hmac.new(secret.encode(), f"{at}.{body}".encode(), hashlib.sha256).hexdigest()
    return Client().post("/hooks/stripe/", body, content_type="application/json", headers={"Stripe-Signature": f"t={at},v1={sign}"})


def at_the_till(client, issue, till):
    order = order_it(client, issue)
    reply = client.post(f"/order/{order.reference}/", {"action": "pay", "agree": "1"})
    assert reply.url.startswith("https://checkout.stripe.com/"), reply.url
    order.refresh_from_db()
    return order, order.payment.session_id


def test_only_stripe_itself_says_that_it_is_paid(reader, issue, till):
    order, sid = at_the_till(reader, issue, till)
    asked = next(iter(till.made.values())).params
    assert asked["line_items"][0]["price_data"]["unit_amount"] == 2990 and asked["metadata"]["order"] == order.reference
    assert "FREE" in asked["line_items"][0]["price_data"]["product_data"]["description"]
    back = reader.get(f"/payment/{order.payment_id}/")                           # coming back proves nothing
    assert "checking your payment" in back.content.decode() and "If you have already paid, do not pay again." in back.content.decode()
    thing = {"id": sid, "object": "checkout.session"}
    assert tell(reader, "checkout.session.completed", thing, secret="whsec_wrong").status_code == 400
    assert tell(reader, "checkout.session.completed", thing, "evt_0").status_code == 200       # signed, but Stripe says it is unpaid
    order.refresh_from_db()
    assert order.payment.state == "pending" and order.received_at is None and not Job.objects.filter(kind="prepare_order").exists()
    till.paid(sid)
    for event in ("evt_1", "evt_1", "evt_2"):                                    # sent twice, and once more under another number
        assert tell(reader, "checkout.session.completed", thing, event).status_code == 200
    order.refresh_from_db()
    assert (order.payment.state, order.payment.fee_pence, order.payment.intent_id, order.production) == ("paid", 50, f"pi_{sid}", "preparing")
    assert order.simulated and Job.objects.filter(kind="prepare_order").count() == 1 == Mail.objects.count() and Hook.objects.count() == 3
    assert order.events.filter(text__startswith="Paid").count() == 1
    assert reader.get(f"/payment/{order.payment_id}/").url == "/account/orders/"


@pytest.mark.parametrize("wrong", [{"amount_total": 1}, {"currency": "eur"}, {"livemode": True}])
def test_another_sum_currency_or_mode_stops_the_order(reader, issue, till, wrong):
    order, sid = at_the_till(reader, issue, till)
    till.paid(sid, **wrong)
    tell(reader, "checkout.session.completed", {"id": sid, "object": "checkout.session"})
    order.refresh_from_db()
    assert order.payment.state == "pending" and "do not match" in order.review and order.payment.note and not Job.objects.filter(kind="prepare_order").exists()


def test_stripe_is_asked_again_when_it_does_not_answer_or_says_nothing(reader, issue, till):
    order, sid = at_the_till(reader, issue, till)
    kept = till.sessions.pop(sid)
    assert tell(reader, "checkout.session.completed", {"id": sid, "object": "checkout.session"}).status_code == 503 and not Hook.objects.get().done
    till.sessions[sid] = kept
    till.paid(sid)
    Payment.objects.update(created_at=timezone.now() - timedelta(minutes=5))
    production.routine()                                                        # the message was lost: we look ourselves
    order.refresh_from_db()
    assert order.payment.state == "paid"


def test_pressed_twice_it_is_one_checkout_and_a_new_order_closes_the_old_one(reader, issue, till):
    order, sid = at_the_till(reader, issue, till)
    assert reader.post(f"/order/{order.reference}/", {"action": "pay", "agree": "1"}).url.endswith(sid) and len(till.made) == 1
    second = order_it(reader, issue, postcode="BT1 5GS")
    order.refresh_from_db()
    assert (order.production, order.payment.state, till.expired) == ("cancelled", "cancelled", [sid]) and second.payment.state == "pending"
    till.paid(sid)                                                              # it was paid in the same moment
    tell(reader, "checkout.session.completed", {"id": sid, "object": "checkout.session"})
    order.refresh_from_db()
    assert order.payment.state == "paid" and "after it had been cancelled" in order.review


def test_an_expired_checkout_frees_the_magazine(reader, issue, till):
    order, sid = at_the_till(reader, issue, till)
    till.sessions[sid].status = "expired"
    tell(reader, "checkout.session.expired", {"id": sid, "object": "checkout.session"})
    order.refresh_from_db()
    issue.refresh_from_db()
    assert (order.payment.state, order.production, issue.access) == ("expired", "cancelled", "preview")


def test_money_given_back_stops_what_was_not_sent(reader, issue, till):
    order, sid = at_the_till(reader, issue, till)
    till.paid(sid)
    tell(reader, "checkout.session.completed", {"id": sid, "object": "checkout.session"})
    work()
    till.intents[f"pi_{sid}"] = Thing(latest_charge=Thing(amount_refunded=2990, disputed=False))
    tell(reader, "charge.refunded", {"id": "ch_1", "object": "charge", "payment_intent": f"pi_{sid}"}, "evt_9")
    order.refresh_from_db()
    assert order.payment.state == "refunded" and order.production == "cancelled" and "all the money was given back" in said(order)
    back = page(reader, f"/payment/{order.payment_id}/")                         # its own words: not a thank-you, not a wait
    assert "This payment was refunded. Nothing more will be charged." in back and "Thank you" not in back and "checking" not in back
    production.approve(order, User.objects.get())
    work()
    order.refresh_from_db()
    assert not Simulated.placed() and order.production == "cancelled" and "refunded" in page(reader, "/account/orders/")


def test_a_live_key_is_refused_until_printing_is_live(settings):
    settings.STRIPE = settings.STRIPE | {"key": "sk_live_x", "webhook_secret": "whsec_x"}
    assert payments.provider() == "" and "PRINT_LIVE" in payments.why_not()
    settings.PRINT_LIVE = True
    assert payments.provider() == "stripe"


# --- sending ---------------------------------------------------------------------------------------

def test_approved_by_hand_it_is_sent_once(reader, issue):
    order = bought(reader, issue)
    boss(reader)
    shown = page(reader, f"/orders/order/{order.pk}/change/", **ADMIN)
    assert "Approve &amp; send to print" in shown and "Order received" in shown and "Profit" in shown
    for _ in range(3):
        reader.post(f"/orders/order/{order.pk}/do/approve/", **ADMIN)
    work()
    order.refresh_from_db()
    assert order.production == "sent" and order.attempts == 1 and len(Simulated.placed()) == 1 and order.provider_id == "900001"
    assert order.production_at is None and [s["state"] for s in order.steps] == ["now", "later", "later", "later"]      # accepted is not yet in production
    assert reader.post(f"/orders/order/{order.pk}/do/approve/", follow=True, **ADMIN).status_code == 200 and not Job.objects.filter(status="queued").exists()


def automatic(product="standard", **more):
    setup_of(product)
    PrintSetup.objects.filter(pk=product).update(automatic=True, **more)


def test_automatic_sends_what_is_right(reader, issue):
    automatic()
    order = bought(reader, issue)
    assert order.production == "sent" and not order.review and order.approved_by is None


@pytest.mark.parametrize("change,why", [
    (lambda o: Simulated.problems.append("The Text file has 9 pages"), "would not accept it: The Text file has 9 pages"),
    (lambda o: Order.objects.update(pages=30), "30 pages cannot be printed"),
    (lambda o: Order.objects.update(production_pence=100), "now asks £7.04"),
    (lambda o: PrintSetup.objects.update(min_margin_pence=2500), "would be left, less than"),
    (lambda o: Payment.objects.update(state="pending"), "payment is not confirmed"),
    (lambda o: Payment.objects.update(amount_pence=1), "not for the price"),
    (lambda o: Payment.objects.update(disputed=True), "asked their bank"),
    (lambda o: Order.objects.update(made={**o.made, "cover_width_mm": 999}), "another size for the cover"),
    (lambda o: o.files.first().path.write_bytes(b"x"), "has changed"),
])
def test_what_does_not_add_up_waits_for_a_person(reader, issue, change, why):
    order = bought(reader, issue)
    change(order)
    automatic()
    production.offer_to_send(order.pk)
    work()
    order.refresh_from_db()
    assert why in order.review and order.production == "ready" and not Simulated.placed(), order.review
    production.routine()
    work()
    assert not Simulated.placed()                                               # and it is not tried behind their back


def test_a_higher_cost_can_be_approved_but_not_a_wrong_number_of_pages(reader, issue):
    order, user = bought(reader, issue), User.objects.get()
    Order.objects.update(production_pence=100)
    automatic()
    production.send(order.pk)
    order.refresh_from_db()
    assert "now asks" in order.review
    Order.objects.update(pages=30)
    production.approve(order, user)
    work()
    order.refresh_from_db()
    assert "30 pages" in order.review and not Simulated.placed()
    Order.objects.update(pages=12)
    production.approve(order, user)
    work()
    order.refresh_from_db()
    assert order.production == "sent" and order.approved_by == user


def test_without_an_answer_it_is_looked_for_before_anything_is_sent_again(reader, issue, monkeypatch):
    order = bought(reader, issue)
    monkeypatch.setattr(Simulated, "down", "place, but it arrives")
    production.approve(order, User.objects.get())
    work()
    order.refresh_from_db()
    assert order.production == "sending" and len(Simulated.placed()) == 1
    monkeypatch.setattr(Simulated, "down", "")
    Order.objects.update(retry_at=timezone.now())
    production.routine()
    work()
    order.refresh_from_db()
    assert order.production == "sent" and order.attempts == 1 and len(Simulated.placed()) == 1


def test_an_order_that_never_arrived_is_sent_again_only_by_a_person(reader, issue, monkeypatch):
    order = bought(reader, issue)
    monkeypatch.setattr(Simulated, "down", "place")
    production.approve(order, User.objects.get())
    work()
    monkeypatch.setattr(Simulated, "down", "")
    for _ in range(4):
        Order.objects.update(retry_at=timezone.now())
        production.routine()
        work()
    order.refresh_from_db()
    assert order.production == "sending" and order.lookups == 3 and "no clear answer" in order.review and not Simulated.placed()
    production.approve(order, User.objects.get())
    work()
    order.refresh_from_db()
    assert order.production == "sent" and order.attempts == 2 and len(Simulated.placed()) == 1


def test_errors_in_a_row_stop_automatic_sending_until_it_is_switched_on_again(reader, issue, monkeypatch):
    order = bought(reader, issue)
    automatic(stop_after=2)
    monkeypatch.setattr(Simulated, "down", "deliveries")
    for _ in range(3):
        Order.objects.update(retry_at=None)
        production.routine()
        work()
    setup = setup_of("standard")
    assert setup.failures == 2 and "2 errors in a row" in setup.stopped and setup.automatic
    monkeypatch.setattr(Simulated, "down", "")
    Order.objects.update(retry_at=None)
    production.routine()
    work()
    assert not Simulated.placed()                                               # the printer is back, but nobody has said go on
    boss(reader)
    assert "Automatic sending has stopped" in page(reader, "/orders/printsetup/standard/change/", **ADMIN)
    reader.post("/orders/printsetup/standard/go-on/", **ADMIN)
    production.routine()
    work()
    order.refresh_from_db()
    assert order.production == "sent" and setup_of("standard").failures == 0


@pytest.mark.django_db(transaction=True)
def test_two_workers_send_one_order_once(reader, issue, monkeypatch):
    order, calls, both = bought(reader, issue), [], threading.Barrier(2, timeout=20)

    def validate(self, job):
        both.wait()                                                             # both have passed every check
        return []

    def place(self, job):
        calls.append(job.reference)
        return "900001"

    monkeypatch.setattr(Simulated, "validate", validate)
    monkeypatch.setattr(Simulated, "place", place)

    def worker():
        try:
            production.send(order.pk, approved=True)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    order.refresh_from_db()
    assert calls == [order.reference] and order.production == "sent" and order.attempts == 1


def test_one_payment_has_one_order(reader, issue):
    order = order_it(reader, issue)
    with pytest.raises(IntegrityError):
        Order.objects.create(payment=order.payment, title="x", product="standard", pages=12, revision=1, frozen={}, price_pence=1999)


def test_a_paid_simulation_never_reaches_a_real_printer(reader, issue, settings, monkeypatch):
    order = bought(reader, issue)
    settings.BOOKVAULT = settings.BOOKVAULT | {"provider": "bookvault", "key": "x"}
    monkeypatch.setattr(Bookvault, "_ask", lambda *a, **k: pytest.fail("the printer was asked"))
    production.approve(order, User.objects.get())
    work()
    order.refresh_from_db()
    assert "No real printer gets it" in order.review and "PRINT_LIVE" in order.review


def test_a_reprint_is_an_order_of_its_own_with_the_same_files(reader, issue):
    order = bought(reader, issue)
    production.approve(order, User.objects.get())
    work()
    order.refresh_from_db()
    automatic()
    copy = production.reprint(order, User.objects.get())
    work()
    copy.refresh_from_db()
    assert copy.reference != order.reference and copy.production == "ready" and len(Simulated.placed()) == 1      # it waits, also when others go by themselves
    assert {f.sha256 for f in copy.files.all()} == {f.sha256 for f in order.files.all()}
    production.approve(copy, User.objects.get())
    work()
    copy.refresh_from_db()
    assert copy.production == "sent" and len(Simulated.placed()) == 2 and copy.income_pence == 0 and copy.margin_pence < 0
    assert Payment.objects.count() == 1 and "Printed again for you" in page(reader, "/account/orders/")


def test_another_copy_is_the_same_pages_paid_again_and_not_a_reprint(reader, sent):
    from apps.orders.models import PrintRates

    assert "Order another copy" not in page(reader, "/account/orders/")                # not before we allow it
    assert reader.get(f"/order/{sent.reference}/another/").url == "/account/orders/"
    PrintRates.objects.update_or_create(pk=1, defaults={"copies_open": True})
    assert "Order another copy" in page(reader, "/account/orders/")
    form = page(reader, f"/order/{sent.reference}/another/")
    assert "Where should we send this copy?" in form and "Get the PDF instead" not in form
    assert reader.get(f"/order/{sent.reference}/another/postcode/", {"postcode": "BT1 5GS"}).json()["ok"]
    reply = reader.post(f"/order/{sent.reference}/another/", HOME | {"name": "Ioana Pop", "postcode": "BT1 5GS"})
    copy = Order.objects.get(reference=reply.url.strip("/").split("/")[-1])
    assert (copy.copy_of, copy.reprint_of, copy.frozen, copy.made, copy.postcode) == (sent, None, sent.frozen, sent.made, "BT1 5GS")
    assert copy.payment != sent.payment and copy.payment.amount_pence == get_product(sent.product).price_pence
    pay(reader, copy)
    work()
    copy.refresh_from_db()
    assert copy.received_at and {f.sha256 for f in copy.files.all()} == {f.sha256 for f in sent.files.all()}       # nothing drawn anew
    assert not Job.objects.filter(kind__in=["build", "story"]).exclude(created_at__lt=copy.created_at).exists()
    for file in sent.files.all():
        file.path.unlink()
    mine = page(reader, "/account/orders/")
    assert "We no longer keep the approved pages of this copy." in mine
    assert reader.get(f"/order/{sent.reference}/another/").url == "/account/orders/"


# --- what the printer says --------------------------------------------------------------------------

@pytest.fixture
def sent(reader, issue):
    order = bought(reader, issue)
    production.approve(order, User.objects.get())
    work()
    order.refresh_from_db()
    return order


def look(order):
    production.sync(order.pk)
    order.refresh_from_db()
    return [s["state"] for s in order.steps]


def test_the_timeline_shows_only_what_was_confirmed(reader, sent):
    assert look(sent) == ["now", "later", "later", "later"]
    Simulated.put(sent.reference, stage="SentToPrint", print_at="2026-12-19T10:00:00Z")
    assert look(sent) == ["done", "now", "later", "later"] and sent.production == "printing"
    Simulated.put(sent.reference, stage="Printed")
    assert look(sent) == ["done", "now", "later", "later"] and sent.production == "printed"              # printed is not shipped
    Simulated.put(sent.reference, stage="Dispatched", shipped_at="2026-12-20T09:00:00Z", carrier="Royal Mail Tracked 48",
                  tracking_number="AB1", tracking_url="https://track.example/AB1", production_pence=500, delivery_pence=390, tax_pence=0)
    assert look(sent) == ["done", "done", "now", "later"]
    shown = page(reader, "/account/orders/")
    assert 'href="https://track.example/AB1"' in shown and "Royal Mail Tracked 48" in shown and shown.index("Order received") < shown.index("In production") < shown.index("Shipped")
    main = shown.split("<main>")[1].split("</main>")[0]
    assert '<b>Delivered</b><span class="unseen">not yet' in main and "It has arrived" in main      # only the customer or we say it arrived
    assert sent.real_production_pence == 500 and sent.margin_pence == 2990 - 890 and not sent.cost()[1]
    when = sent.shipped_at
    Simulated.put(sent.reference, stage="Acknowledged")                                        # late and out of order
    assert look(sent) == ["done", "done", "now", "later"] and sent.production == "printed" and sent.shipped_at == when
    assert Mail.objects.filter(key__startswith="shipped").count() == 1


def test_no_link_without_tracking_and_no_strange_one(reader, sent):
    Simulated.put(sent.reference, stage="Dispatched", tracking_url="javascript:alert(1)")
    look(sent)
    shown = page(reader, "/account/orders/")
    assert sent.tracking_url == "" and "Follow your parcel" not in shown and "Shipped" in shown


def test_trouble_at_the_printer_asks_for_a_person(sent):
    Simulated.put(sent.reference, gone=True)
    look(sent)
    assert "deleted at the printer" in sent.review
    Simulated.put(sent.reference, gone=False, draft=True)
    look(sent)
    assert "not enough credit" in sent.review


def test_messages_of_the_printer_only_count_with_its_signature(sent, settings):
    settings.BOOKVAULT = settings.BOOKVAULT | {"webhook_secrets": ["one", "two"]}
    Simulated.put(sent.reference, stage="SentToPrint")
    body = json.dumps({"eventId": "e1", "topic": "ORDER_SHIPPED", "timestamp": timezone.now().isoformat(), "data": {"podRef": sent.provider_id, "trackingUrl": "https://evil.example"}})

    def post(secret):
        sign = base64.b64encode(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()).decode()
        return Client().post("/hooks/printer/", body, content_type="application/json", headers={"X-Webhook-Signature": sign}).status_code

    assert post("three") == 400 and Client().post("/hooks/printer/", body, content_type="application/json").status_code == 400
    assert not Job.objects.filter(kind="sync_order", status="queued").exists()
    assert post("two") == post("two") == 200 and Hook.objects.count() == 1 and Job.objects.filter(kind="sync_order", status="queued").count() == 1
    work()
    sent.refresh_from_db()
    assert sent.production_at and not sent.shipped_at and not sent.tracking_url                 # it says shipped, the printer itself does not


def test_the_printer_fetches_the_files_with_a_link_that_ends(reader, issue, sent):
    file, stranger = sent.files.first(), Client()
    path = f"/print-file/{file.token}.pdf"
    reply = stranger.get(path)
    assert reply.status_code == 200 and b"".join(reply.streaming_content)[:5] == b"%PDF-" and "no-store" in reply["Cache-Control"] and len(file.token) > 40
    file.refresh_from_db()
    assert file.fetched_at
    OrderFile.objects.update(open_until=timezone.now())
    assert stranger.get(path).status_code == 404 and stranger.get("/print-file/x.pdf").status_code == 404
    OrderFile.objects.update(open_until=timezone.now() + timedelta(days=1))
    Order.objects.update(production="ready")
    assert stranger.get(path).status_code == 404                                                # nothing to fetch before it is sent


def test_a_sample_is_shown_to_the_printer_without_an_order(sent, monkeypatch, client):
    from apps.orders.management.commands import validate_sample
    from apps.orders.models import SampleCheck

    monkeypatch.setattr(validate_sample, "WAIT", 0)
    fetched = []

    def validate(self, job):                       # a printer that fetches both files while it validates
        for url in (job.inside_url, job.cover_url):
            reply = Client().get(urlsplit(url).path)
            fetched.append(reply.status_code)
        return [] if all(code == 200 for code in fetched[-2:]) else ["The file could not be fetched."]

    monkeypatch.setattr(Simulated, "validate", validate)
    orders, placed = Order.objects.count(), Simulated.placed()
    call_command("validate_sample", stdout=io.StringIO())
    open_run = SampleCheck.objects.get()
    assert fetched == [200, 200] and open_run.problems == [] and open_run.answer.startswith("Accepted.") and "fetched cover and inside" in open_run.answer
    assert {f["kind"] for f in open_run.fetches} == {"inside", "cover"}
    call_command("validate_sample", "--closed", stdout=io.StringIO())
    closed = SampleCheck.objects.first()
    assert fetched[-2:] == [404, 404] and closed.problems and closed.answer.startswith("Refused") and not closed.fetches and closed.open_until is None
    assert Order.objects.count() == orders and Simulated.placed() == placed                 # never an order, never placed
    SampleCheck.objects.update(open_until=timezone.now())
    assert Client().get(f"/sample-file/{open_run.inside_token}.pdf").status_code == 404      # the link ends
    boss(client)
    assert "Validate with the files open" in page(client, "/orders/printrates/1/change/", **ADMIN) and "Accepted." in page(client, "/orders/printrates/1/change/", **ADMIN)


# --- nothing disappears while it is needed ----------------------------------------------------------

def test_an_order_keeps_its_magazine_its_files_and_its_account(client):
    client.post("/sign-up/", {"email": "reader@example.com", "password": "correct-horse-9"})
    issue = make(client, 12)
    order = bought(client, issue)
    client.post(f"/magazine/{issue.pk}/delete/")
    with pytest.raises(ValueError):
        delete_magazine(issue)
    told = client.post("/account/settings/delete/", {"sure": "1", "current": "correct-horse-9"}, follow=True).content.decode()
    assert "A printed magazine is on order" in told and Issue.objects.exists() and User.objects.exists()
    Issue.objects.update(access="preview", owner=None, seen_at=timezone.now() - timedelta(days=99))
    purge()
    assert Issue.objects.exists()
    Issue.objects.update(access="unlocked", owner=User.objects.get())
    Order.objects.update(shipped_at=timezone.now(), production="printed")
    paths = [f.path for f in order.files.all()]
    client.post(f"/magazine/{issue.pk}/delete/")
    assert not Issue.objects.exists() and all(p.exists() for p in paths) and "This magazine was deleted." in page(client, "/account/orders/")
    client.post("/account/settings/delete/", {"sure": "1", "current": "correct-horse-9"})
    order.refresh_from_db()
    assert not User.objects.exists() and not any(p.exists() for p in paths) and order.address == [] and order.email == "" == order.title and order.price_pence == 2990


def test_files_go_some_time_after_shipping(sent, settings):
    paths = [f.path for f in sent.files.all()]
    Order.objects.update(shipped_at=timezone.now() - timedelta(days=settings.PRINT_FILE_DAYS + 1), real_production_pence=1)
    production.routine()
    assert not OrderFile.objects.exists() and not any(p.exists() for p in paths)


# --- emails ----------------------------------------------------------------------------------------

@pytest.fixture
def post(settings):
    settings.EMAIL_READY, settings.PUBLIC_SITE_URL = True, "https://www.example.com"


def real(order):
    """As if it was paid through Stripe."""
    Payment.objects.filter(pk=order.payment_id).update(session_id="cs_test_1")
    return Payment.objects.get(pk=order.payment_id)


def test_nothing_is_emailed_about_a_simulation(reader, issue, post):
    bought(reader, issue)
    assert not outbox.outbox and "simulation" in Mail.objects.get().error


def test_two_emails_each_of_them_once(reader, sent, post):
    Mail.objects.all().delete()
    payment = real(sent)
    for _ in range(3):
        mail.announce(payment, "paid")
    work()
    Simulated.put(sent.reference, stage="Dispatched", carrier="Royal Mail", tracking_number="AB1", tracking_url="https://track.example/AB1")
    for _ in range(2):
        production.sync(sent.pk)
        work()
    first, second = outbox.outbox
    assert first.to == ["reader@example.com"] and "Standard delivery: FREE" in first.body and "£29.90" in first.body and sent.reference in first.body
    assert "https://track.example/AB1" in second.body and "on its way" in second.subject and "elivered" not in second.body
    assert second.extra_headers["Idempotency-Key"] == f"shipped-{sent.reference}"


def test_only_the_email_is_tried_again(reader, sent, post, monkeypatch):
    from django.core.mail import EmailMultiAlternatives

    def broken(self, *args, **kwargs):
        raise OSError("no server")

    Mail.objects.all().delete()
    was = EmailMultiAlternatives.send
    monkeypatch.setattr(EmailMultiAlternatives, "send", broken)
    row = mail.announce(real(sent), "paid")
    work()
    row.refresh_from_db()
    assert (row.state, row.attempts, row.error) == ("waiting", 1, "no server") and row.next_at > timezone.now()
    monkeypatch.setattr(EmailMultiAlternatives, "send", was)
    Mail.objects.update(next_at=timezone.now())
    mail.look_after()
    work()
    row.refresh_from_db()
    sent.refresh_from_db()
    assert row.state == "sent" and len(outbox.outbox) == 1 and sent.attempts == 1 and len(Simulated.placed()) == 1


def test_resend_gets_the_email_with_its_key(settings):
    from django.core.mail import EmailMessage

    from apps.orders.resend import Backend

    seen = []

    def answer(request):
        seen.append(request)
        return httpx.Response(200 if len(seen) == 1 else 500, json={"id": "x"})

    settings.RESEND_API_KEY = "re_test"
    backend = Backend()
    backend.transport = httpx.MockTransport(answer)
    message = EmailMessage("Hello", "Words", "a@example.com", ["b@example.com"], headers={"Idempotency-Key": "paid-1"})
    assert backend.send_messages([message]) == 1
    assert seen[0].headers["Idempotency-Key"] == "paid-1" and seen[0].headers["Authorization"] == "Bearer re_test" and json.loads(seen[0].content)["to"] == ["b@example.com"]
    with pytest.raises(OSError):
        backend.send_messages([message])


# --- Bookvault itself, as its documentation describes it ---------------------------------------------

class Fake:
    """Answers like version 4 of the API."""

    def __init__(self, **change):
        self.asked, self.change = [], change

    def __call__(self, request):
        path, body = request.url.path, json.loads(request.content) if request.content else {}
        self.asked.append((request.method, path, dict(request.url.params), body, dict(request.headers)))
        if path in self.change:
            answer = self.change[path]
            if isinstance(answer, Exception):
                raise answer
            return answer
        if path == "/v4/codelist":
            return httpx.Response(200, json=[{"id": 4, "value": "115gsm Coated"}, {"id": 5, "value": "150gsm Coated"}, {"id": 9, "value": "Cover Board"}])
        if path == "/v4/title/calculate":
            glued = body["specifications"]["binding"] == "PerfectBound"
            spine = 3.4 if glued else 0
            return httpx.Response(200, json={"specifications": {"colourPages": body["specifications"]["colourPages"], "spine": spine, "weight": 190,
                                                                "coverSizing": {"expectedWidth": 426 + round(spine), "expectedHeight": 303, "hasBleed": True, "requiredBleed": 3}},
                                             "pricing": [{"partner": {"originCountry": {"isoCode": "GB"}, "currencyID": "GBP"}, "canPrint": True, "price": 3.145},
                                                         {"partner": {"originCountry": {"isoCode": "US"}, "currencyID": "USD"}, "canPrint": True, "price": 1}]})
        if path == "/v4/order/transientsku":
            return httpx.Response(200, json={"sku": "SKU1"})
        if path == "/v4/dispatch":
            return httpx.Response(200, json={"services": [{"servID": 3, "serviceName": "Royal Mail", "serviceDetail": "Tracked 48", "tracked": True, "deliveryTotal": 3.9}]})
        if path == "/v4/order/validate":
            return httpx.Response(200, json={"valid": True, "messages": []})
        if path == "/v4/order" and request.method == "POST":
            return httpx.Response(200, json={"podRef": 123})
        return httpx.Response(404, json={})


@pytest.fixture
def vault(settings):
    settings.BOOKVAULT = settings.BOOKVAULT | {"key": "secret", "provider": "bookvault"}
    return lambda **change: (lambda fake: (Bookvault(httpx.MockTransport(fake)), fake))(Fake(**change))


def test_bookvault_is_asked_for_exactly_our_paper_and_pages(vault):
    ask, fake = vault()
    for product, pages, inside, binding, stock in (("standard", 28, 24, "SaddleStitch", 4), ("premium", 64, 60, "PerfectBound", 5)):
        made = ask.made(product, pages)
        body = [b for _, path, _, b, _ in fake.asked if path == "/v4/title/calculate"][-1]["specifications"]
        assert (body["colourPages"], body["monoPages"], body["binding"], body["lamination"], body["stocks"]) == (inside, 0, binding, "Gloss", {"textStock": stock, "coverStock": 9})
        assert made.production_pence == 315 and made.sku == "SKU1"
    assert fake.asked[0][4]["x-bookvault-api-key"] == "secret"
    assert ask.deliveries("standard", 28, "ZE1 0HB", "SKU1") == [Service(3, "Royal Mail Tracked 48", True, 390)]


@pytest.mark.parametrize("answer,error", [
    ({"/v4/codelist": httpx.Response(200, json=[])}, NotSetUp), ({"/v4/codelist": httpx.Response(401)}, NotSetUp), ({"/v4/title/calculate": httpx.Response(503)}, PrinterDown),
    ({"/v4/title/calculate": httpx.ReadTimeout("slow")}, PrinterDown), ({"/v4/title/calculate": httpx.Response(400, json={"message": "no"})}, PrinterError),
    ({"/v4/title/calculate": httpx.Response(200, json={"pricing": []})}, PrinterError)])
def test_bookvault_errors_are_told_apart(vault, answer, error):
    with pytest.raises(error):
        vault(**answer)[0].made("standard", 12)


def test_a_cover_of_another_size_is_refused(vault):
    size = {"specifications": {"colourPages": 8, "spine": 0, "coverSizing": {"expectedWidth": 500, "expectedHeight": 303}},
            "pricing": [{"partner": {"originCountry": {"isoCode": "GB"}, "currencyID": "GBP"}, "canPrint": True, "price": 3}]}
    with pytest.raises(PrinterError, match="500 × 303"):
        vault(**{"/v4/title/calculate": httpx.Response(200, json=size)})[0].made("standard", 12)


def test_a_stapled_cover_is_as_wide_as_bookvault_says_its_pages_are_thick(vault):
    """Bookvault (December 2026): 12 pages 426 mm, 16 to 28 pages 427 mm, 32 and 36 pages 428 mm, with bleed."""
    for width, spine in ((426, 0), (427, 1), (428, 2)):
        size = {"specifications": {"colourPages": 8, "spine": 0, "weight": 58, "coverSizing": {"expectedWidth": width, "expectedHeight": 303, "hasBleed": True, "requiredBleed": 3}},
                "pricing": [{"partner": {"originCountry": {"isoCode": "GB"}, "currencyID": "GBP"}, "canPrint": True, "price": 1}]}
        made = vault(**{"/v4/title/calculate": httpx.Response(200, json=size)})[0].made("standard", 12)
        assert (made.spine_mm, made.cover_width_mm) == (spine, width)


def test_when_bookvaults_estimate_by_order_lines_fails_the_services_come_by_weight(settings):
    settings.BOOKVAULT = settings.BOOKVAULT | {"key": "secret", "provider": "bookvault"}
    fake = Fake()

    def answer(request):
        if request.url.path == "/v4/dispatch" and request.method == "POST":
            fake.asked.append(("POST", "/v4/dispatch", {}, {}, {}))
            return httpx.Response(500, json={"code": "UNEXPECTED_ERROR"})
        return fake(request)
    ask = Bookvault(httpx.MockTransport(answer))
    assert ask.deliveries("standard", 28, "ZE1 0HB", "SKU1", copies=2) == [Service(3, "Royal Mail Tracked 48", True, 390)]
    method, path, params, _, _ = fake.asked[-1]
    assert (method, path) == ("GET", "/v4/dispatch") and params == {"countryCode": "GB", "areaCode": "ZE1 0HB", "weight": "380", "partner": "Bookvault_UK"}


def test_an_order_goes_to_bookvault_with_our_number_and_one_service(request, reader, issue):
    order = bought(reader, issue)
    ask, fake = request.getfixturevalue("vault")()                        # only now: the order itself is made with the simulated printer
    job = production._job(order)
    assert ask.validate(job) == [] and ask.place(job) == "123" and ask.find("SE-NONE") is None
    method, path, params, body, _ = next(a for a in fake.asked if a[0] == "POST" and a[1] == "/v4/order")
    assert params == {"payMethod": "Credit"} and body["docRef"] == order.reference and body["dispatchRequest"] == {"requestedService": "Specified", "requestedServID": [order.service_id]}
    line = body["orderLines"][0]
    assert line["quantity"] == 1 and "isbn" not in json.dumps(body).lower() and line["transient"]["colourPages"] == 8
    files = {f.kind: f.token for f in order.files.all()}
    assert files["cover"] in line["transient"]["files"]["Cover"] and files["inside"] in line["transient"]["files"]["Text"]


def test_bookvaults_answer_about_an_order_is_read(vault):
    said_ = {"identification": {"podRef": 123, "docRef": "SE-X"}, "metadata": {"status": "Live"},
             "fulfillment": {"progress": {"status": "Dispatched", "isPrintSent": True, "printSent": "2026-12-19T10:00:00", "isDispatched": True, "dispatched": "2026-12-20T10:00:00"},
                             "trackingDetails": {"servName": "Royal Mail Tracked 48", "tracked": True, "trackingNumber": "AB1", "combinedURL": "https://t.example/AB1"}},
             "financials": {"orderCost": {"productionCost": 3.15, "dispatchCost": 3.9, "tax": 0, "surcharges": 0.1, "grandTotal": 7.15}}}
    found = vault(**{"/v4/order": httpx.Response(200, json=said_)})[0].find("SE-X")
    assert isinstance(found, Placed) and (found.id, found.stage, found.production_pence, found.delivery_pence, found.tracking_number) == ("123", "Dispatched", 325, 390, "AB1")
    assert Decimal(found.production_pence) == 325


def test_every_combination_can_be_checked_without_ordering(capsys):
    call_command("check_bookvault")
    told = capsys.readouterr().out
    assert told.count(" inside): ") == 10 and "made up" in told and not Simulated.placed()
    assert len(setup_of("standard").checked["rows"]) == 7 and len(setup_of("premium").checked["rows"]) == 3


def test_the_admin_shows_what_is_left_of_every_edition(reader, sent):
    boss(reader)
    listed = page(reader, "/orders/order/", **ADMIN)
    assert "Last 30 days" in listed and "Profit" in listed and sent.reference in listed and "estimated" in listed
    Simulated.next_step(sent.reference)
    reader.post(f"/orders/order/{sent.pk}/do/step/", **ADMIN)
    sent.refresh_from_db()
    assert sent.shipped_at and not sent.cost()[1]
    shown = page(reader, f"/orders/order/{sent.pk}/change/", **ADMIN)
    assert "Shipped" in shown and "£20.70" in shown                              # 29.90 - 5.30 - 3.90
    for path in ("/orders/printsetup/", "/orders/printsetup/premium/change/", "/orders/mail/", "/orders/hook/", "/"):
        assert reader.get(path, **ADMIN).status_code == 200, path
    assert reader.get(f"/orders/order/{sent.pk}/file/cover.pdf", **ADMIN).status_code == 200
    assert Client().get(f"/orders/order/{sent.pk}/file/cover.pdf", **ADMIN).status_code == 302
    assert services.current_revision(sent.issue) == sent.revision


def test_a_page_asked_for_twice_at_once_is_written_all_the_same(tmp_path, monkeypatch):
    """Windows refuses to replace a file while another request has it open."""
    import os

    from apps.rendering import pdf

    real, refused, path = os.replace, [], tmp_path / "pages" / "page.jpg"

    def busy(a, b):
        if len(refused) < 2:
            refused.append(b)
            raise PermissionError("in use")
        real(a, b)

    monkeypatch.setattr(pdf.os, "replace", busy)
    pdf.write_atomic(path, b"page")
    assert path.read_bytes() == b"page" and len(refused) == 2

    def never(a, b):
        raise PermissionError("in use")

    monkeypatch.setattr(pdf.os, "replace", never)
    pdf.write_atomic(path, b"page")                       # the other request wrote it: good enough
    with pytest.raises(PermissionError):
        pdf.write_atomic(path.with_name("other.jpg"), b"page")
    assert [p.name for p in path.parent.iterdir()] == ["page.jpg"]


def test_the_set_up_page_lists_everything_and_never_shows_a_key(client, settings):
    from apps.jobs.models import Job
    from apps.orders.models import PrintRates

    boss(client)
    settings.STRIPE = settings.STRIPE | {"key": "sk_test_very-secret", "webhook_secret": "whsec_very-secret"}
    assert client.get("/orders/printrates/", **ADMIN).url == "/orders/printrates/1/change/"
    shown = page(client, "/orders/printrates/1/change/", **ADMIN)
    assert "very-secret" not in shown and "whsec" not in shown
    for words in ("Stripe key", "BOOKVAULT_API_KEY", "PUBLIC_SITE_URL", "PRINT_LIVE=1", "VAT in our price", "Standard: printed proof checked", "The United Kingdom is ticked",
                  "/hooks/stripe/", "/hooks/printer/", "checkout.session.completed", "Questions for Bookvault", "to do"):
        assert words in shown, words
    client.post("/orders/printrates/ask/", **ADMIN)
    client.post("/orders/printrates/ask/", **ADMIN)
    assert Job.objects.filter(kind="ask_printer").count() == 1
    assert "We are asking now" in page(client, "/orders/printrates/1/change/", **ADMIN)
    assert PrintRates.objects.count() == 1


def test_the_printer_is_asked_from_the_admin(client):
    boss(client)
    client.post("/orders/printrates/ask/", **ADMIN)
    work()
    assert len(setup_of("standard").checked["rows"]) == 7 and len(setup_of("premium").checked["rows"]) == 3 and not Simulated.placed()
    assert "Last asked" in page(client, "/orders/printrates/1/change/", **ADMIN)


def test_the_rates_of_the_admin_come_before_the_file(client, settings):
    boss(client)
    settings.STRIPE = settings.STRIPE | {"fee_percent": "9", "fee_fixed_pence": 99}
    settings.PRINT_VAT_PERCENT = "20"
    client.get("/orders/printrates/", **ADMIN)
    reply = client.post("/orders/printrates/1/change/", {"fee_percent": "1.5", "fee_fixed": "20", "vat": "", "cost_vat": "0", "least": "250",
                                                                "making_from": "3", "making_to": "5", "post_from": "2", "post_to": "3"}, **ADMIN)
    assert reply.status_code == 302
    found = offers.rates()
    assert (found.fee_percent, found.fee_fixed, found.vat, found.cost_vat, found.least) == (Decimal("1.5"), 20, Decimal(20), Decimal(0), 250)      # 0 is a rate, empty is not
    assert client.post("/orders/printrates/1/change/", {"fee_percent": "150"}, **ADMIN).status_code == 200 and offers.rates().fee_fixed == 20


def test_only_staff_with_the_right_sets_printing_up(client):
    User.objects.create_user("helper", password="correct-horse-9", is_staff=True)
    client.force_login(User.objects.get())
    assert client.get("/orders/printrates/", **ADMIN).status_code == client.post("/orders/printrates/ask/", **ADMIN).status_code == 403


def test_working_days_leave_out_weekends_and_the_bank_holidays_of_england_and_wales():
    from datetime import date

    from apps.orders.workdays import move

    assert move(date(2026, 12, 24), 1) == date(2026, 12, 29)       # Christmas, Boxing Day on a Saturday, its Monday in lieu
    assert move(date(2026, 12, 29), -1) == date(2026, 12, 24)
    assert move(date(2027, 3, 25), 1) == date(2027, 3, 30)         # Good Friday and Easter Monday
    assert move(date(2027, 3, 30), -2) == date(2027, 3, 24)
    assert move(date(2026, 12, 23), 0) == date(2026, 12, 23)
