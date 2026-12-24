"""One email after a printed copy should have arrived, three days after the last day the customer had. It does not say the magazine
arrived: we do not know that. Not for a reprint, a refund, a simulation, an order with anything reported about it, or for someone
who said no more of these. Orders whose day passed long ago are left alone, so that starting this does not write to old customers."""
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.urls import reverse
from django.utils import timezone

from apps.access.models import Payment

from .delays import promised
from .models import Order

AFTER, UNTIL, FROM_HOUR = 3, 14, 9          # days after the last day said; at most this many; not before 9 in the morning


def due(now=None):
    now = timezone.localtime(now or timezone.now())
    if now.hour < FROM_HOUR:
        return []
    today = now.date()
    rows = (Order.objects.filter(reprint_of=None, simulated=False, payment__state=Payment.PAID, payment__refunded_pence=0,
                                 shipped_at__gt=now - timedelta(days=90), reports=None)
            .exclude(production=Order.CANCELLED).exclude(payment__user=None).exclude(payment__user__profile__followups=False)
            .exclude(mails__key__startswith="followup-").select_related("payment"))
    return [o for o in rows if (day := promised(o)) and day + timedelta(days=AFTER) <= today <= day + timedelta(days=UNTIL)]


def look_after(now=None):
    """In the routine of the worker."""
    from . import mail

    for order in due(now):
        mail.announce(order.payment, "followup", order)


def no_more_link(user):
    return settings.PUBLIC_SITE_URL + reverse("no_followups", args=[signing.dumps(user.pk, salt="no-followups")])


def no_more_user(token):
    from django.contrib.auth.models import User

    try:
        return User.objects.filter(pk=signing.loads(token, salt="no-followups")).first()
    except signing.BadSignature:
        return None
