"""Discount codes on a payment that is not paid yet. The price of a printed order with a code is asked of the printer again: if too
little would be left, the code is refused for that order. A code with a limit is held by a payment while its checkout is open
(PENDING, with session_until still ahead): no one else can take that use meanwhile. The hold ends by itself when the checkout
expires, is cancelled or loses the code; the use is counted once, when the payment is confirmed."""
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.access.models import Payment
from apps.magazines.products import catalogue, get_product

from . import offers
from .models import Order

NOT_THIS = "This code cannot be used on this order."


def held(code, but=None):
    """How many uses of this code open checkouts hold now, other than `but`'s."""
    rows = Payment.objects.filter(state=Payment.PENDING, discount_code=code, session_until__gt=timezone.now())
    return rows.exclude(pk=but.pk).count() if but else rows.count()


def find(code, format, payment=None):
    """The discount for this code, or Blocked in the customer's words."""
    from apps.marketing.models import Discount

    code = (code or "").strip().upper().replace(" ", "")
    found = Discount.objects.filter(code=code, active=True).first() if code else None
    today = timezone.localdate()
    if not found or found.starts and found.starts > today or found.ends and found.ends < today:
        raise offers.Blocked("We do not know this code, or it no longer works.")
    if found.most_uses is not None and found.used + held(found.code, payment) >= found.most_uses:
        raise offers.Blocked("This code has been used as often as it can be.")
    if found.applies not in (Discount.BOTH, format):
        raise offers.Blocked(f"This code is for the {'PDF' if found.applies == Discount.PDF else 'printed magazine'} only.")
    return found


def full_price(payment, order=None):
    if order:
        return get_product(order.product).price_pence * order.copies
    return payment.amount_pence + payment.discount_pence if payment.amount_pence is not None else catalogue().pdf_pence


def apply(payment, code, order=None):
    """The code on this payment, or Blocked. A Stripe page already open for the old price is closed: the next one has the new price."""
    found = find(code, payment.format, payment)
    full = full_price(payment, order)
    off = found.off(full)
    fields = {}
    if order:
        try:
            fields = offers.for_sale(order.product, order.pages, order.postcode, order.copies, income=full - off).fields() | {"quoted_at": timezone.now()}
        except offers.Blocked as exc:
            if str(exc) == offers.UNSURE:
                raise
            raise offers.Blocked(NOT_THIS, f"{found.code}: {exc.reason}") from exc
    _set(payment, order, found.code, off, full, fields)
    return found


def remove(payment, order=None):
    _set(payment, order, "", 0, full_price(payment, order), {})


def _set(payment, order, code, off, full, fields):
    from .payments import client, provider

    with transaction.atomic():
        row = Payment.objects.select_for_update().get(pk=payment.pk)
        if row.state != Payment.PENDING:
            raise offers.Blocked("This payment is already closed.")
        session = row.session_id
        Payment.objects.filter(pk=row.pk).update(discount_code=code, discount_pence=off, amount_pence=full - off, session_id="", session_until=None)
        if order:
            Order.objects.filter(pk=order.pk, production=Order.WAITING).update(price_pence=full - off, **fields)
    if session and provider() == "stripe":
        try:
            client().v1.checkout.sessions.expire(session)
        except Exception:                       # it may be closed already; settle() says so if it is paid anyway
            pass
    payment.refresh_from_db()
    if order:
        order.refresh_from_db()


def still(payment, order=None):
    """Just before paying: a code that stopped working in the meantime is taken off, and the customer sees the new total first."""
    code = payment.discount_code
    if not code:
        return
    try:
        find(code, payment.format, payment)
    except offers.Blocked as exc:
        gone(payment, order, exc)


def gone(payment, order, exc):
    code = payment.discount_code
    remove(payment, order)
    raise offers.Blocked(f"The code {code} no longer works, so the full price applies. Check the total and pay again.") from exc


def hold(payment):
    """Inside the transaction that opens a checkout: the code's row is locked, and a code with no use left is refused."""
    from apps.marketing.models import Discount

    if not payment.discount_code:
        return
    Discount.objects.filter(code=payment.discount_code).update(used=F("used"))      # takes the write lock on SQLite as well
    found = Discount.objects.select_for_update().filter(code=payment.discount_code).first()
    if found is None or found.most_uses is not None and found.used + held(found.code, payment) >= found.most_uses:
        raise offers.Blocked("This code has been used as often as it can be.")


def used(payment):
    """Paid: one more use, and the campaign of the code when nothing else says where the sale came from."""
    from apps.marketing.models import Discount
    from apps.marketing.sources import shared

    if not payment.discount_code:
        return
    Discount.objects.filter(code=payment.discount_code).update(used=F("used") + 1)
    found = Discount.objects.filter(code=payment.discount_code).select_related("campaign").first()
    came = dict(Payment.objects.get(pk=payment.pk).came_from or {})
    if found and found.campaign and not came.get("campaign"):
        known = came.get("source") not in (None, "direct")             # who came by themselves came for the code
        came |= {"campaign": found.campaign.utm_campaign, "source": came["source"] if known else "code",
                 "medium": came.get("medium") or "code" if known else "code", "shared": shared(came)}
        Payment.objects.filter(pk=payment.pk).update(came_from=came)
