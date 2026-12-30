"""Taking money: Stripe's own page, or a simulation while there is no key. settle() is the only place that says something is paid.

The customer coming back from Stripe proves nothing. Stripe tells us with a signed message, or we ask ourselves when none came, and
every time the checkout is read from Stripe before it counts: which one, how much, in which currency and whether it is paid.
"""
import logging
from datetime import timedelta

import stripe
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from apps.access.models import Payment
from apps.jobs.runner import enqueue
from apps.magazines.models import Issue
from apps.magazines.products import get_product, product_ids

from .models import Order

log = logging.getLogger(__name__)
LEFT = timedelta(days=1)    # an address given and nothing paid: after this nobody is paying any more
OPEN_MINUTES = 31           # Stripe keeps a checkout open for at least 30
LATE = "This was paid after it had been cancelled or had expired. Send it, or give the money back in Stripe."


def live():
    return settings.STRIPE["key"].startswith(("sk_live_", "rk_live_"))


def why_not():
    """Why no money can be taken, or nothing."""
    if not settings.STRIPE["key"]:
        return "STRIPE_SECRET_KEY"
    if live() and not settings.PRINT_LIVE:
        return "PRINT_LIVE=1: a live Stripe key is refused without it"
    if not settings.STRIPE["webhook_secret"]:
        return "STRIPE_WEBHOOK_SECRET"
    return ""


def provider():
    """stripe, simulated or nothing. A key that cannot be used is never replaced by a simulation."""
    if settings.STRIPE["key"]:
        return "" if why_not() else "stripe"
    return "simulated" if settings.SIMULATED_PAYMENTS else ""


def client():
    return stripe.StripeClient(settings.STRIPE["key"], max_network_retries=2)


def order_of(payment):
    return payment.orders.filter(reprint_of=None).first()


# --- before paying ---------------------------------------------------------------------------------

def cancel(payment):
    """The customer left it, or started another. Its page at Stripe is closed too; if that fails and it is paid, settle() says so."""
    if not Payment.objects.filter(pk=payment.pk, state=Payment.PENDING).update(state=Payment.CANCELLED):
        return
    Order.objects.filter(payment=payment, production=Order.WAITING).update(production=Order.CANCELLED)
    if payment.session_id and provider() == "stripe":
        try:
            client().v1.checkout.sessions.expire(payment.session_id)
        except stripe.StripeError:
            log.warning("The checkout of payment %s could not be closed", payment.pk)


def leave(**where):
    """Before a magazine or an account goes: nobody can pay any more for what is not there."""
    for payment in Payment.objects.filter(**where, state=Payment.PENDING):
        cancel(payment)


def open_checkout(payment, site):
    """The address of the page where this is paid. Pressed twice it is the same checkout. Raises stripe.StripeError, or Blocked
    when the last use of its code was taken by another checkout a moment before: then the code comes off and the full price is shown."""
    from . import discounts, offers

    try:
        with transaction.atomic():
            row = Payment.objects.select_for_update().get(pk=payment.pk)
            discounts.hold(row)                 # before session_until: the open checkout is what holds the use
            now = timezone.now()
            if not row.session_until or row.session_until < now + timedelta(minutes=2):
                row.session_until = (now + timedelta(minutes=OPEN_MINUTES)).replace(microsecond=0)
                row.save(update_fields=["session_until"])
    except offers.Blocked as exc:
        discounts.gone(payment, order_of(payment), exc)
    order, until = order_of(row), int(row.session_until.timestamp())
    name = get_product(row.product).name
    about = {"payment": str(row.pk), **({"order": order.reference} if order else {})}
    session = client().v1.checkout.sessions.create({
        "mode": "payment", "payment_method_types": ["card"], "client_reference_id": str(row.pk), "metadata": about,
        "payment_intent_data": {"metadata": about}, "customer_email": row.user.email or None, "expires_at": until,
        "line_items": [{"quantity": 1, "price_data": {"currency": row.currency, "unit_amount": row.amount_pence, "product_data": {
            "name": f"{name} magazine, printed" if order else "Magazine, PDF",
            "description": f"“{row.about}”. " + ((f"{order.copies} copies, in one parcel. " if order.copies > 1 else "") + "With the PDF. Standard delivery: FREE" if order else "The print-ready file")}}}],
        "success_url": f"{site}{reverse('payment', args=[row.pk])}",
        "cancel_url": f"{site}{reverse('order', args=[order.reference]) if order else reverse('unlock', args=[row.issue_id])}",
    }, {"idempotency_key": f"checkout-{row.pk}-{until}"})
    Payment.objects.filter(pk=row.pk).update(session_id=session.id, simulated=not session.livemode)
    return session.url


# --- what Stripe says ------------------------------------------------------------------------------

def check_session(session_id):
    """Read a checkout from Stripe and act on it. Raises stripe.StripeError when it cannot be read: then it is tried again."""
    session = client().v1.checkout.sessions.retrieve(session_id, {"expand": ["payment_intent.latest_charge.balance_transaction"]})
    payment = Payment.objects.filter(pk=session.client_reference_id).first() if str(session.client_reference_id or "").isdigit() else None
    if payment is None or (payment.session_id and payment.session_id != session.id and payment.state == Payment.PAID):
        log.error("The checkout %s belongs to no payment here, or to one that is paid already", session.id)
        return None
    if session.payment_status == "paid":
        wrong = [f"{what}: {got}, not {wanted}" for what, got, wanted in (
            ("amount", session.amount_total, payment.amount_pence), ("currency", session.currency, payment.currency), ("live", session.livemode, live())) if got != wanted]
        if wrong:
            _stop(payment, f"Stripe's figures do not match. {'; '.join(wrong)}.")
            return payment
        intent = session.payment_intent
        money = getattr(getattr(intent, "latest_charge", None), "balance_transaction", None)
        settle(payment.pk, session_id=session.id, intent_id=getattr(intent, "id", "") or "", simulated=not session.livemode,
               fee=money.fee if money is not None and getattr(money, "currency", "") == payment.currency else None)
    elif session.status == "expired":
        with transaction.atomic():
            if Payment.objects.filter(pk=payment.pk, session_id=session.id, state=Payment.PENDING).update(state=Payment.EXPIRED):
                Order.objects.filter(payment=payment, production=Order.WAITING).update(production=Order.CANCELLED)
                back_to_preview(payment.issue)
    return payment


def check_refund(intent_id):
    """Money given back, or asked back through the bank: what was not sent yet stops."""
    payment = Payment.objects.filter(intent_id=intent_id).first() if intent_id else None
    if payment is None:
        return None
    charge = client().v1.payment_intents.retrieve(intent_id, {"expand": ["latest_charge"]}).latest_charge
    back, disputed = charge.amount_refunded or 0, bool(charge.disputed)
    with transaction.atomic():
        payment = Payment.objects.select_for_update().get(pk=payment.pk)
        if (payment.refunded_pence, payment.disputed) == (back, disputed):
            return payment
        payment.refunded_pence, payment.disputed = back, disputed
        payment.state = Payment.REFUNDED if back >= (payment.amount_pence or 0) else Payment.PAID
        payment.save(update_fields=["refunded_pence", "disputed", "state"])
    if payment.state == Payment.REFUNDED and not disputed:
        call_off(payment)
    _stop(payment, "The customer asked their bank for the money back." if disputed else f"£{back / 100:.2f} was given back in Stripe.", note=False)
    return payment


def call_off(payment):
    """All the money was given back: a copy that never went near the printer is not made. One that may be there already waits for a person."""
    for order in payment.orders.filter(reprint_of=None, attempts=0, provider_id=""):
        if Order.objects.filter(pk=order.pk, production__in=[Order.PREPARING, Order.READY], attempts=0).update(production=Order.CANCELLED, review="", retry_at=None):
            order.tell("Cancelled by itself: all the money was given back before it was sent to the printer.", "warn")


def _stop(payment, reason, note=True):
    if note:
        Payment.objects.filter(pk=payment.pk).update(note=reason[:300])
    for order in payment.orders.exclude(production=Order.CANCELLED):
        if not order.shipped_at:
            Order.objects.filter(pk=order.pk).update(review=reason[:400])
        order.tell(reason, "bad")


def back_to_preview(issue):
    if issue and issue.access == Issue.CHECKOUT and not issue.payments.filter(state=Payment.PENDING).exists():
        Issue.objects.filter(pk=issue.pk).update(access=Issue.PREVIEW)


def settle(payment_id, session_id="", intent_id="", simulated=True, fee=None):
    """It is paid: unlock the PDF, and begin with the printed copy. However often it is called, everything happens once."""
    from .mail import announce
    from .models import PrintSetup

    with transaction.atomic():
        payment = Payment.objects.select_for_update().get(pk=payment_id)
        Payment.objects.filter(pk=payment.pk).update(state=payment.state)       # takes the write lock on SQLite as well
        payment.refresh_from_db()
        if payment.state in (Payment.PAID, Payment.REFUNDED):
            if fee is not None and payment.fee_pence is None:
                Payment.objects.filter(pk=payment.pk).update(fee_pence=fee)
            return payment
        late, now = payment.state != Payment.PENDING, timezone.now()
        payment.state, payment.paid_at, payment.simulated, payment.fee_pence = Payment.PAID, now, simulated, 0 if simulated and not session_id else fee
        payment.session_id, payment.intent_id = session_id or payment.session_id, intent_id
        payment.save()
        if payment.issue_id:
            issue, rank = Issue.objects.select_for_update().get(pk=payment.issue_id), product_ids()
            Payment.objects.filter(pk=payment.pk).update(came_from={k: v for k, v in (issue.came_from or {}).items() if k != "clicks"})
            issue.unlocked_product = max([payment.product, issue.unlocked_product or rank[0]], key=rank.index)
            issue.access = Issue.UNLOCKED
            issue.save(update_fields=["access", "unlocked_product"])
        from .discounts import used

        used(payment)                           # counted once: a payment already paid came back above
        order = order_of(payment)
        if order:
            from .offers import arrival

            order.received_at, order.simulated, order.production = now, simulated, Order.PREPARING
            order.review = LATE if late else ""
            order.arrives_from, order.arrives_by = arrival(now)            # what we said before payment, kept for telling a delay
            order.save(update_fields=["received_at", "simulated", "production", "review", "arrives_from", "arrives_by"])
            order.tell(f"Paid £{payment.amount_pence / 100:.2f}{', as a simulation' if simulated and not session_id else ' in Stripe’s test mode' if simulated else ', confirmed by Stripe'}.", "ok")
            PrintSetup.objects.get_or_create(product=order.product)
            enqueue("prepare_order", order=order.pk)
        announce(payment, "paid")
        if not payment.simulated:               # real money only: told from the server to the services that measure it
            enqueue("send_conversions", payment=payment.pk)
    return payment


def look_after():
    """Stripe's message may not have arrived: ask about every checkout that should be over."""
    now = timezone.now()
    for payment in Payment.objects.filter(state=Payment.PENDING, session_id="", created_at__lt=now - LEFT).filter(
            Q(session_until=None) | Q(session_until__lt=now - LEFT))[:50]:          # Stripe's page was never opened, or never told us its number
        cancel(payment)
        back_to_preview(payment.issue)
    if provider() != "stripe":
        return
    open_ones = Payment.objects.filter(state=Payment.PENDING, created_at__lt=now - timedelta(minutes=2)).exclude(session_id="")
    late = Payment.objects.filter(state__in=[Payment.CANCELLED], created_at__gt=now - timedelta(days=1)).exclude(session_id="")
    unknown_fee = Payment.objects.filter(state=Payment.PAID, fee_pence=None, paid_at__gt=now - timedelta(days=3)).exclude(session_id="")
    for payment in [*open_ones[:50], *late[:20], *unknown_fee[:20]]:
        try:
            check_session(payment.session_id)
        except stripe.InvalidRequestError:          # Stripe does not know it, for example one of the test mode: the others are still asked about
            log.warning("Stripe does not know the checkout of payment %s", payment.pk)
            if payment.state == Payment.PENDING and payment.created_at < now - LEFT:
                Payment.objects.filter(pk=payment.pk).update(note="Stripe does not know this checkout.")
                cancel(payment)
                back_to_preview(payment.issue)
        except stripe.StripeError:
            log.warning("Stripe could not be asked about payment %s", payment.pk)
            return
