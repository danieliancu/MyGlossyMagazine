"""Deletes free projects that nobody came back to. Folders in data/input are never touched."""
import shutil
import time
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from apps.access.limits import forget_old

from .models import Photo
from .uploads import remove_files


def delete_magazine(issue):
    """A magazine made in the browser, with its photographs and print files. The record of AI costs stays."""
    if issue.origin != "upload":
        raise ValueError("Only magazines made in the browser can be deleted.")
    photos = Photo.objects.filter(origin=Photo.UPLOAD, folder=str(issue.pk))
    for photo in photos:
        remove_files(photo)
    for export in issue.exports.all():
        (settings.OUTPUT_DIR / export.filename).unlink(missing_ok=True)
    photos.delete()
    shutil.rmtree(settings.UPLOAD_ROOT / str(issue.pk), ignore_errors=True)
    issue.delete()


def purge():
    from apps.magazines.models import Issue

    limit = timezone.now() - timedelta(days=settings.FREE_PROJECT_DAYS)
    expired = Issue.objects.filter(origin="upload", updated_at__lt=limit).exclude(access=Issue.UNLOCKED)
    removed = 0
    for issue in expired:
        delete_magazine(issue)
        removed += 1
    # Page previews are made again when needed.
    old = time.time() - settings.FREE_PROJECT_DAYS * 86400
    for path in (settings.WORKING_DIR / "previews").glob("*/*"):
        if path.is_file() and path.stat().st_mtime < old:
            path.unlink(missing_ok=True)
    forget_old()
    return removed
