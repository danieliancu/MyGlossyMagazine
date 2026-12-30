"""Telling a customer about a real delay, and only that. An order is at risk when it has not been sent and the post could no longer bring it
by the date we said, or when the printer reports trouble with it. Approving by hand within the window is not a delay. Each date said is
told about once: the first time it is at risk, and again only when a person gives a new estimate (which is a date said in its turn)."""
from django.db import transaction
from django.utils import timezone

from apps.access.models import Payment

from .models import Mail, Order, PrintRates
from .workdays import move


def window(order):
    """(first, last) day the customer has now, or None. Before it is sent: the new estimate when one was given, else what was said at payment.
    Once it is sent, the days Royal Mail needs from the day it left, when they end later: a promise is never made shorter."""
    said = (order.new_estimate, order.new_estimate) if order.new_estimate else (order.arrives_from, order.arrives_by) if order.arrives_by else None
    if order.ship_by and (not said or order.ship_by > said[1]):
        return order.ship_from, order.ship_by
    return said


def promised(order):
    """The last day the customer has now."""
    return (window(order) or (None, None))[1]


def after_shipping(sent):
    """(first, last) day a copy sent on `sent` usually arrives: Royal Mail's working days only."""
    row = PrintRates.objects.get_or_create(pk=1)[0]
    day = timezone.localdate(sent) if hasattr(sent, "hour") else sent
    return move(day, row.post_from), move(day, max(row.post_to, row.post_from))


def why(order, today=None):
    """Why it is at risk, in words for the admin, or ''."""
    if order.shipped_at or order.production == Order.CANCELLED or not order.received_at or not promised(order):
        return ""
    if order.payment.state != Payment.PAID or order.payment.disputed:          # the money went back: there is no copy to wait for
        return ""
    if order.production in Order.AT_PRINTER and order.review and not order.payment.refunded_pence:
        return f"The printer reports trouble: {order.review}"
    today = today or timezone.localdate()
    post = max(PrintRates.objects.get_or_create(pk=1)[0].post_to, 0)
    latest = move(promised(order), -post)
    if today > latest:
        return f"Not sent yet, and Royal Mail needs up to {post} working days: it would have had to leave by {latest:%a %d %b}."
    return ""


def at_risk():
    """Paid and not sent, at risk now: for the dashboard and the list."""
    rows = Order.objects.filter(shipped_at=None, reprint_of=None).exclude(received_at=None).exclude(production=Order.CANCELLED).exclude(arrives_by=None)
    return [o for o in rows.select_related("payment") if why(o)]


def tell(order, by=""):
    """One message in the account and one email, for the date at risk or the new one. Nothing when a person said to stay quiet."""
    from . import mail

    date = promised(order)
    if order.delay_quiet or not date:
        return False
    with transaction.atomic():
        fresh = Order.objects.select_for_update().get(pk=order.pk)
        if fresh.delay_told_for == date:            # this date was told about already
            return False
        fresh.delays += 1
        fresh.delay_told_at, fresh.delay_told_for = timezone.now(), date
        fresh.save(update_fields=["delays", "delay_told_at", "delay_told_for"])
        fresh.tell(f"The customer was told about a delay ({fresh.delays})" + (f", now expected {date:%a %d %b}" if fresh.new_estimate else "") + ".",
                   "warn", by)
    mail.announce(fresh.payment, "delayed", fresh, key=f"delayed-{fresh.reference}-{fresh.delays}")
    order.refresh_from_db()
    return True


def estimate(order, day, note, by):
    """A person gives a new date and, if they want, a few words: told to the customer once."""
    Order.objects.filter(pk=order.pk).update(new_estimate=day, delay_note=note[:400], delay_quiet=False)
    order.refresh_from_db()
    order.tell(f"New estimate: {day:%a %d %b %Y}" + (f". “{note[:200]}”" if note else ""), by=by)
    tell(order, by)


def quiet(order, by):
    Order.objects.filter(pk=order.pk).update(delay_quiet=True)
    order.tell("Nothing more is said to the customer about a delay.", by=by)


def look_after(today=None):
    """In the routine of the worker: the orders at risk are told, once for each date."""
    for order in at_risk():
        if not order.delay_quiet and order.delay_told_for != promised(order) and why(order, today):
            tell(order)
