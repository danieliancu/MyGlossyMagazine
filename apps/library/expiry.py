"""Deletes the uploaded magazines that nobody came back to. Unlocked ones, and folders in data/input, are never touched.

Without an account: a day after they were last used. With one: six months after the last change, and only if the owner got
an email about it a month before. While no email can be sent, nothing that belongs to an account is deleted.
"""
import logging
import shutil
import time
from datetime import timedelta
from importlib import import_module
from smtplib import SMTPRecipientsRefused

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone

from apps.access.limits import forget_old

from .models import Photo
from .uploads import remove_files

log = logging.getLogger(__name__)


def delete_magazine(issue):
    """A magazine made in the browser, with its photographs and print files. The record of AI costs stays."""
    from apps.magazines.models import Export
    from apps.orders.production import holding

    if issue.origin != "upload":
        raise ValueError("Only magazines made in the browser can be deleted.")
    if holding(issue=issue):
        raise ValueError("A printed copy of this magazine is being made.")
    photos = Photo.objects.filter(origin=Photo.UPLOAD, folder=str(issue.pk))
    for photo in photos:
        remove_files(photo)
    for export in issue.exports.all():
        if not Export.objects.filter(filename=export.filename).exclude(issue=issue).exists():     # older names could meet
            (settings.OUTPUT_DIR / export.filename).unlink(missing_ok=True)
    forget_runs(f"write:{pk}" for pk in issue.jobs.values_list("pk", flat=True))
    issue.payments.update(title=issue.title)
    issue.ai_costs.update(magazine=str(issue.pk), look=issue.look)
    photos.delete()
    shutil.rmtree(settings.UPLOAD_ROOT / str(issue.pk), ignore_errors=True)
    issue.delete()


def forget_runs(threads):
    """What the newsroom kept of its runs: the words written, which belong to the magazine and go with it."""
    from apps.newsroom.models import Checkpoint, Write

    threads = list(threads)
    for model in (Checkpoint, Write):
        for k in range(0, len(threads), 500):
            model.objects.filter(thread__in=threads[k:k + 500]).delete()


def left_runs():
    """The runs whose magazine is gone already."""
    from apps.jobs.models import Job
    from apps.newsroom.models import Checkpoint, Write

    kept = {t for model in (Checkpoint, Write) for t in model.objects.filter(thread__startswith="write:").order_by().values_list("thread", flat=True).distinct()}
    return kept - {f"write:{pk}" for pk in Job.objects.filter(kind="build").values_list("pk", flat=True)} if kept else kept


def _free():
    from apps.magazines.models import Issue

    return Issue.objects.filter(origin="upload").exclude(access=Issue.UNLOCKED)


def abandoned(now):
    """Magazines to delete now."""
    guest = Q(owner=None, seen_at__lt=now - timedelta(hours=settings.GUEST_PROJECT_HOURS))
    older = Q(owner=None, seen_at=None, updated_at__lt=now - timedelta(days=settings.FREE_PROJECT_DAYS))
    warned = Q(owner__isnull=False, updated_at__lt=now - timedelta(days=settings.ACCOUNT_PROJECT_MONTHS * 30.5),
               warned_at__lt=now - timedelta(days=settings.DELETE_WARNING_DAYS), warned_at__gt=F("updated_at"))
    return _free().filter(guest | older | warned if settings.EMAIL_READY else guest | older)


def warn(now):
    """One email to each owner about the magazines that are deleted in a month. What was not sent is tried again next time."""
    if not settings.EMAIL_READY:
        return
    start = now - timedelta(days=settings.ACCOUNT_PROJECT_MONTHS * 30.5 - settings.DELETE_WARNING_DAYS)
    owners = {}
    for issue in _free().filter(Q(warned_at=None) | Q(warned_at__lte=F("updated_at")), updated_at__lt=start).exclude(
            owner=None).exclude(owner__email="").select_related("owner"):
        owners.setdefault(issue.owner, []).append(issue)
    failed = 0
    for owner, issues in owners.items():
        lines = []
        for issue in issues:
            issue.warned_at = now
            lines.append(f"{issue.title}: {timezone.localtime(issue.deletes_on):%d %B %Y}\n{settings.PUBLIC_SITE_URL}{reverse('magazine', args=[issue.pk])}")
        one = len(issues) == 1
        try:
            send_mail("Your magazine will be deleted soon" if one else "Your magazines will be deleted soon",
                      f"Hello,\n\nYou have not changed {'this magazine' if one else 'these magazines'} for a while, so we will delete "
                      f"{'it' if one else 'them'}, with the photos, on the date below:\n\n" + "\n\n".join(lines) +
                      f"\n\nTo keep {'it' if one else 'one'}, sign in, open it and change something in it, for example a word or a photo. "
                      "Unlocked magazines are never deleted.\n", None, [owner.email])
        except SMTPRecipientsRefused:
            log.warning("The warning about a deletion was refused for account %s", owner.pk)
            continue
        except OSError:                             # every other SMTP error too
            log.exception("The warning about a deletion could not be sent to account %s", owner.pk)
            failed += 1
            if failed == 3:                         # the server does not answer: not now, then
                return
            continue
        for issue in issues:                        # not for one that was changed in the meantime
            _free().filter(pk=issue.pk, updated_at=issue.updated_at).update(warned_at=now)


def purge():
    from apps.jobs.models import Job
    from apps.magazines.search import forget_old as forget_searches
    from apps.orders.production import holding

    now, removed = timezone.now(), 0
    warn(now)
    for pk in list(abandoned(now).values_list("pk", flat=True)):
        with transaction.atomic():                  # looked at again: it may have been opened or changed a moment ago
            issue = abandoned(now).select_for_update(of=("self",)).filter(pk=pk).first()
            if issue and not issue.jobs.filter(status__in=[Job.QUEUED, Job.RUNNING]).exists() and not holding(issue=issue):
                delete_magazine(issue)
                removed += 1
    # Page previews are made again when needed.
    old = time.time() - settings.FREE_PROJECT_DAYS * 86400
    for path in (settings.WORKING_DIR / "previews").glob("*/*"):
        if path.is_file() and path.stat().st_mtime < old:
            path.unlink(missing_ok=True)
    forget_old()
    forget_searches()
    import_module(settings.SESSION_ENGINE).SessionStore.clear_expired()         # visits long over
    forget_runs(left_runs())
    return removed
