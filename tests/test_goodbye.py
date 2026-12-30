"""What is left behind: an order nobody pays, money given back, a magazine or an account deleted from the admin, and Undo after paying."""
from datetime import timedelta

import pytest
import stripe
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone

from apps.access.models import AICost, Payment
from apps.jobs.models import Job
from apps.library.expiry import purge
from apps.library.models import Photo
from apps.magazines import services
from apps.magazines.models import Issue
from apps.newsroom.models import Checkpoint, Write
from apps.orders import delays, payments, production
from apps.orders.models import Feedback, Order, Report

from .conftest import work
from .test_acceptance import boss as _boss, make
from .test_orders import ADMIN, bought, order_it, page, reader, said, sent, till  # noqa: F401

pytestmark = pytest.mark.django_db


def boss():
    client = Client()
    _boss(client)
    return client


def later(monkeypatch, **time):
    now = timezone.now() + timedelta(**time)
    monkeypatch.setattr(timezone, "now", lambda: now)


def test_an_order_nobody_paid_lets_the_magazine_go_after_a_day(reader, issue, monkeypatch):
    order = order_it(reader, issue)
    later(monkeypatch, hours=20)
    production.routine()
    assert production.holding(issue=issue) and Payment.objects.get().state == Payment.PENDING
    later(monkeypatch, hours=8)
    production.routine()
    order.refresh_from_db(); issue.refresh_from_db()
    assert order.production == Order.CANCELLED and Payment.objects.get().state == Payment.CANCELLED
    assert issue.access == Issue.PREVIEW and not production.holding(issue=issue)


def test_a_checkout_stripe_does_not_know_does_not_stop_the_others(reader, issue, till, monkeypatch):
    order_it(reader, issue)
    mine = Payment.objects.get()
    Payment.objects.update(session_id="cs_of_the_test_mode", created_at=timezone.now() - timedelta(days=2))
    other = Payment.objects.create(user=mine.user, product="standard", amount_pence=990, session_id="cs_other")
    Payment.objects.filter(pk=other.pk).update(created_at=timezone.now() - timedelta(minutes=5))
    asked = []

    def check(session):
        asked.append(session)
        if session == "cs_of_the_test_mode":
            raise stripe.InvalidRequestError("No such checkout.session", "id")
    monkeypatch.setattr(payments, "check_session", check)
    payments.look_after()
    mine.refresh_from_db()
    assert set(asked) == {"cs_of_the_test_mode", "cs_other"} and mine.state == Payment.CANCELLED and "does not know" in mine.note


def test_all_the_money_back_before_printing_cancels_it_and_nobody_is_told_of_a_delay(reader, issue):
    order = bought(reader, issue)
    assert order.production == Order.READY and production.holding(issue=issue)
    Payment.objects.update(state=Payment.REFUNDED, refunded_pence=2990)
    payments.call_off(Payment.objects.get())
    order.refresh_from_db()
    assert order.production == Order.CANCELLED and "Cancelled by itself" in said(order) and not production.holding(issue=issue)


def test_money_back_at_the_printer_is_no_delay(reader, sent):
    Order.objects.filter(pk=sent.pk).update(shipped_at=None, review="£2.00 was given back in Stripe.")
    Payment.objects.update(refunded_pence=200)
    sent.refresh_from_db()
    assert not delays.why(Order.objects.get(pk=sent.pk))
    Payment.objects.update(refunded_pence=0)
    assert "trouble" in delays.why(Order.objects.get(pk=sent.pk))
    Payment.objects.update(refunded_pence=2990, state=Payment.REFUNDED)
    assert not delays.why(Order.objects.get(pk=sent.pk))


def test_a_person_can_cancel_an_order(reader, issue):
    order, admin = bought(reader, issue), boss()
    assert "Cancel the order" in page(admin, f"/orders/order/{order.pk}/change/", **ADMIN)
    admin.post(f"/orders/order/{order.pk}/do/cancel/", **ADMIN)
    order.refresh_from_db()
    assert order.production == Order.CANCELLED and "Cancelled." in said(order) and not order.active
    assert not production.call_off(order, "me")
    assert "Cancel the order" not in page(admin, f"/orders/order/{order.pk}/change/", **ADMIN)


def test_the_admin_deletes_a_magazine_as_the_site_does(client, settings):
    issue, admin = make(client), boss()
    work()
    issue = Issue.objects.get(pk=issue.pk)
    AICost.objects.create(issue=issue, purpose=AICost.PHOTO, micro_usd=5)
    job = issue.jobs.first() or Job.objects.create(kind="build", issue=issue, status=Job.DONE)
    Checkpoint.objects.create(thread=f"write:{job.pk}", checkpoint_id="1", kind="k", data=b"words", meta_kind="k", meta=b"")
    Write.objects.create(thread=f"write:{job.pk}", checkpoint_id="1", task_id="t", idx=0, channel="c", kind="k", value=b"words")
    folder = settings.UPLOAD_ROOT / str(issue.pk)
    assert folder.exists() and Photo.objects.exists()
    admin.post(f"/magazines/issue/{issue.pk}/delete/", {"post": "yes"}, **ADMIN)
    assert not Issue.objects.exists() and not folder.exists() and not Photo.objects.exists() and not Checkpoint.objects.exists() and not Write.objects.exists()
    assert AICost.objects.filter(magazine=str(issue.pk)).exists()


def test_the_admin_keeps_a_magazine_that_is_on_order(reader, issue):
    bought(reader, issue)
    admin = boss()
    assert admin.post(f"/magazines/issue/{issue.pk}/delete/", {"post": "yes"}, **ADMIN).status_code == 403
    admin.post("/magazines/issue/", {"action": "delete_selected", "_selected_action": [str(issue.pk)], "post": "yes"}, **ADMIN)
    assert Issue.objects.filter(pk=issue.pk).exists()
    user = User.objects.get(email="reader@example.com")
    assert admin.post(f"/auth/user/{user.pk}/delete/", {"post": "yes"}, **ADMIN).status_code == 403


def test_the_admin_closes_an_account_as_its_owner_does(reader, sent):
    user = User.objects.get(email="reader@example.com")
    Order.objects.update(shipped_at=timezone.now(), gift_note="For Eva", delay_note="Sorry")
    Report.objects.create(order=sent, kind=Report.OTHER, text="It is about my wedding")
    Feedback.objects.create(order=sent, stars=5, text="Lovely")
    Payment.objects.create(user=user, product="standard", amount_pence=990)               # begun, never paid
    boss().post(f"/auth/user/{user.pk}/delete/", {"post": "yes"}, **ADMIN)
    order = Order.objects.get()
    assert not User.objects.filter(pk=user.pk).exists() and Payment.objects.count() == 1 and Payment.objects.get().user is None
    assert (order.name, order.postcode, order.email, order.gift_note, order.delay_note) == ("", "", "", "", "")
    assert not Report.objects.exists() and not Feedback.objects.exists() and not Photo.objects.filter(origin="upload").exists()


def test_the_words_of_magazines_gone_before_go_too(client):
    issue = make(client)
    job = Job.objects.create(kind="build", issue=issue, status=Job.DONE)
    for thread in (f"write:{job.pk}", "write:gone"):
        Checkpoint.objects.create(thread=thread, checkpoint_id="1", kind="k", data=b"words", meta_kind="k", meta=b"")
    purge()
    assert list(Checkpoint.objects.values_list("thread", flat=True)) == [f"write:{job.pk}"]


def test_undo_never_changes_the_edition_that_was_paid(client, issue):
    Issue.objects.filter(pk=issue.pk).update(product="premium")
    services.snapshot(Issue.objects.get(pk=issue.pk), "Magazine composed")
    Issue.objects.filter(pk=issue.pk).update(product="standard")
    services.snapshot(Issue.objects.get(pk=issue.pk), "Magazine composed")
    Issue.objects.filter(pk=issue.pk).update(access=Issue.UNLOCKED, unlocked_product="standard")
    with pytest.raises(services.EditError, match="Undo stops here"):
        services.undo(issue)
    assert Issue.objects.get(pk=issue.pk).product == "standard"


def test_the_help_and_the_privacy_page_say_the_same_about_cookies(client):
    told = client.get("/help/").content.decode()
    assert "no advertising" not in told and "only set if you accept them" in told and "/privacy/#cookies" in told
