"""Emails about the account itself: a new password, and confirming the address. Until email is set up nothing leaves: on this computer
(DEBUG) the link is written to the log and shown on the page instead, so the way can still be tried."""
import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.core.mail import EmailMultiAlternatives
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

log = logging.getLogger(__name__)
CONFIRM_DAYS = 7
AGAIN_AFTER = timedelta(minutes=30)


def site(request=None):
    return settings.PUBLIC_SITE_URL or f"{request.scheme}://{request.get_host()}"


def send(to, subject, text):
    """True when it went out; False when email is not set up (then the caller may show the link on this computer), or when the
    service did not take it: nothing that a visitor does waits for an email."""
    if not settings.EMAIL_READY:
        log.warning("Email is not set up. To %s: %s\n%s", to, subject, text)
        return False
    try:
        EmailMultiAlternatives(subject, text + "\n\nChique Magazine\n", None, [to]).send()
    except OSError:                 # every SMTP error too
        log.exception("An email was not sent: %s", subject)
        return False
    return True


def reset_link(request, user):
    return site(request) + reverse("reset", args=[urlsafe_base64_encode(force_bytes(user.pk)), default_token_generator.make_token(user)])


def confirm_link(request, user):
    return site(request) + reverse("confirm", args=[signing.dumps({"u": user.pk, "e": user.email}, salt="confirm-email")])


def ask_to_confirm(request, user):
    """The link that confirms an address. When it does not go out, the worker tries again (confirm_later)."""
    from .models import Profile

    link = confirm_link(request, user)
    sent = send(user.email, "Confirm your email address", f"Please confirm that this is your address, so that the news about your "
                f"orders reaches you:\n\n{link}\n\nThe link works for {CONFIRM_DAYS} days. If you did not create an account, ignore this email.")
    if settings.EMAIL_READY:
        Profile.objects.update_or_create(user=user, defaults={"confirm_again_at": None if sent else timezone.now() + AGAIN_AFTER})
    return sent, link


def confirm_later(most=20):
    """In the routine of the worker: the links that could not be sent, every half an hour for three days."""
    from .models import Profile

    if not settings.EMAIL_READY or not settings.PUBLIC_SITE_URL:
        return
    now, due = timezone.now(), Profile.objects.exclude(confirm_again_at=None)
    due.filter(Q(user__date_joined__lt=now - timedelta(days=3)) | ~Q(email_confirmed_at=None)).update(confirm_again_at=None)
    for row in due.filter(confirm_again_at__lte=now).select_related("user")[:most]:
        if not ask_to_confirm(None, row.user)[0]:
            return                      # the service does not answer: not now, then


def confirmed_user(token):
    """The user whose address this link confirms, or None when it is wrong, too old, or for an address changed since."""
    from django.contrib.auth.models import User

    try:
        data = signing.loads(token, salt="confirm-email", max_age=CONFIRM_DAYS * 86400)
    except signing.BadSignature:
        return None
    return User.objects.filter(pk=data.get("u"), email=data.get("e"), is_active=True).first()


def mark_confirmed(user):
    from .models import Profile

    Profile.objects.update_or_create(user=user, defaults={"email_confirmed_at": timezone.now()})


def is_confirmed(user):
    from .models import Profile

    return Profile.objects.filter(user=user).exclude(email_confirmed_at=None).exists()


# --- the one reminder about a magazine not ordered ------------------------------------------------------------------

REMIND_AFTER, REMIND_UNTIL = timedelta(days=2), timedelta(days=30)


def no_reminders_link(user):
    return settings.PUBLIC_SITE_URL + reverse("no_reminders", args=[signing.dumps(user.pk, salt="no-reminders")])


def no_reminders_user(token):
    from django.contrib.auth.models import User

    try:
        return User.objects.filter(pk=signing.loads(token, salt="no-reminders")).first()
    except signing.BadSignature:
        return None


def remind(most=50):
    """Once for each magazine, two days after it was last changed: only for an account that asked for it and confirmed its
    address, only while nothing was ordered. Nothing happens until email is set up."""
    from apps.magazines.models import Issue

    from .models import Reminder

    if not settings.EMAIL_READY:
        return 0
    now, sent = timezone.now(), 0
    due = (Issue.objects.filter(access=Issue.PREVIEW, owner__is_active=True, owner__profile__news=True, updated_at__lt=now - REMIND_AFTER,
                                updated_at__gt=now - REMIND_UNTIL, reminder=None)
           .exclude(owner__profile__email_confirmed_at=None).filter(units__isnull=False).distinct().select_related("owner")[:most])
    for issue in due:
        reminder, made = Reminder.objects.get_or_create(issue=issue)
        if not made:
            continue
        link = settings.PUBLIC_SITE_URL + reverse("magazine", args=[issue.pk])
        if send(issue.owner.email, f"“{issue.title}” is waiting for you",
                f"Your magazine “{issue.title}” is made and waits for you, just as you left it:\n\n{link}\n\n"
                f"You can order it printed or take the PDF. We write about it only this once.\n\n"
                f"No more reminders: {no_reminders_link(issue.owner)}"):
            sent += 1
        else:                               # tried again at the next round
            reminder.delete()
    return sent
