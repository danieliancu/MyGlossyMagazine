"""The two emails about an order: after it is paid, and when it is on its way. Each goes out once; only the email is tried again."""
import logging
from datetime import timedelta

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db.models import F, Q
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from apps.jobs.runner import enqueue
from apps.magazines.products import get_product

from .models import Mail

log = logging.getLogger(__name__)
TRIES, FORGET_DAYS = 6, 3
SAID = {"shipped": "on its way", "delayed": "taking longer", "followup": "how was it"}


def announce(payment, what, order=None, key=""):
    """`what`: paid, shipped, delayed or followup. Nothing goes out for a purchase that was only simulated here."""
    order = order or payment.orders.filter(reprint_of=None).first()
    key = key or (f"{what}-{order.reference}" if order else f"{what}-{payment.pk}")
    made = payment.simulated and not payment.session_id
    mail, fresh = Mail.objects.get_or_create(key=key, defaults={
        "payment": payment, "order": order, **({"state": Mail.FAILED, "error": "Not sent: the purchase was a simulation."} if made else {})})
    if fresh and not made:
        enqueue("send_email", mail=mail.pk)
    return mail


def send(mail_id):
    """Claims the email first, so that two workers do not send it twice."""
    now = timezone.now()
    if not settings.EMAIL_READY or not Mail.objects.filter(Q(next_at=None) | Q(next_at__lte=now), pk=mail_id, state=Mail.WAITING).update(
            attempts=F("attempts") + 1, next_at=now + timedelta(minutes=10)):
        return
    mail = Mail.objects.select_related("payment__user", "order").get(pk=mail_id)
    payment, order = mail.payment, mail.order
    to = (order.email if order else "") or (payment.user.email if payment.user else "")
    if not to:
        Mail.objects.filter(pk=mail.pk).update(state=Mail.FAILED, error="There is no address to send it to.")
        return
    what = mail.key.split("-")[0]
    site = settings.PUBLIC_SITE_URL
    about = {"what": what, "payment": payment, "order": order, "title": order.title if order else payment.about, "edition": get_product(payment.product).name,
             "orders": site + reverse("orders"), "help": site + reverse("contact"), "amount": f"£{payment.amount_pence / 100:.2f}"}
    if what == "followup":
        from .followups import no_more_link

        about |= {"feedback": site + reverse("feedback", args=[order.reference]), "recommend": site + reverse("recommend"),
                  "problem": site + reverse("problem", args=[order.reference]), "no_more": no_more_link(payment.user) if payment.user else ""}
    subject = {"shipped": f"Your magazine is on its way: {about['title']}", "delayed": f"Your magazine is taking longer: {about['title']}",
               "followup": f"How was it? {about['title']}"}.get(what, f"Thank you for your order: {about['title']}")
    message = EmailMultiAlternatives(subject, render_to_string("mail/order.txt", about).strip() + "\n", None, [to], headers={"Idempotency-Key": mail.key})
    message.attach_alternative(render_to_string("mail/order.html", about), "text/html")
    try:
        message.send()
    except OSError as exc:                  # every SMTP error too
        over = mail.attempts >= TRIES
        Mail.objects.filter(pk=mail.pk).update(state=Mail.FAILED if over else Mail.WAITING, error=str(exc)[:300], next_at=now + timedelta(minutes=5 * 3 ** mail.attempts))
        log.warning("The email %s was not sent", mail.key)
        return
    Mail.objects.filter(pk=mail.pk).update(state=Mail.SENT, sent_at=timezone.now(), error="")
    if order:
        order.tell(f"Email sent: {SAID.get(what, 'order received')}.")


def look_after():
    now = timezone.now()
    Mail.objects.filter(state=Mail.WAITING, payment__paid_at__lt=now - timedelta(days=FORGET_DAYS), order=None).update(state=Mail.FAILED, error="Too old to be of use.")
    if settings.EMAIL_READY:
        for mail in Mail.objects.filter(Q(next_at=None) | Q(next_at__lte=now), state=Mail.WAITING)[:50]:
            enqueue("send_email", mail=mail.pk)
