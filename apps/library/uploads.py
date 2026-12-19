"""Photographs sent from the browser. Everything is checked here, whatever the page has already checked."""
import hashlib
import os
import shutil
import uuid

from django.conf import settings
from django.db import transaction
from PIL import Image

from apps.magazines.models import AdmittedPhoto, Issue
from apps.magazines.products import get_product, photo_limit

from .importer import HEIC, capture_date, derived_path, ingest
from .models import Photo

FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp", "MPO": "jpg"} | ({"HEIF": "heic"} if HEIC else {})


class UploadError(Exception):
    def __init__(self, message, limit=False):
        super().__init__(message)
        self.limit = limit


def admit(issue, digests):
    """Give places to distinct photographs, up to the limit. Returns the set that may be used.

    The magazine's row is locked, so simultaneous requests are counted one after the other.
    """
    with transaction.atomic():
        issue = Issue.objects.select_for_update().get(pk=issue.pk)
        Issue.objects.filter(pk=issue.pk).update(title=issue.title)   # takes the write lock on SQLite as well
        known = set(issue.admitted.values_list("sha256", flat=True))
        room = photo_limit(issue) - len(known)
        fresh = [d for d in dict.fromkeys(digests) if d not in known][:max(room, 0)]
        AdmittedPhoto.objects.bulk_create([AdmittedPhoto(issue=issue, sha256=d) for d in fresh])
        return known | set(fresh)


def limit_message(issue):
    if issue.access == Issue.UNLOCKED:
        return f"Your {get_product(issue.unlocked_product).name} magazine can use at most {photo_limit(issue)} photos."
    return f"A magazine can use at most {photo_limit(issue)} photos."


def receive(issue, upload, words="", taken=""):
    """Store one uploaded photograph, with what the user wrote for it. The same picture sent twice is stored once.
    `taken`: when the browser made the photo smaller it lost its EXIF, so the moment of capture comes beside it."""
    if upload.size > settings.MAX_PHOTO_BYTES:
        raise UploadError(f"This photo is larger than {settings.MAX_PHOTO_BYTES // 2**20} MB.")
    digest = hashlib.sha256()
    for chunk in upload.chunks():
        digest.update(chunk)
    digest = digest.hexdigest()
    existing = Photo.objects.filter(origin=Photo.UPLOAD, folder=str(issue.pk), sha256=digest, missing=False).first()
    if existing:
        return existing
    used = issue.admitted.count()
    if used >= photo_limit(issue) and not issue.admitted.filter(sha256=digest).exists():
        raise UploadError(limit_message(issue), limit=True)       # before any decoding

    upload.seek(0)
    try:
        with Image.open(upload) as image:
            kind, (w, h) = image.format, image.size
            if kind not in FORMATS:
                raise UploadError("Please use JPEG, PNG or WebP photos.")
            if w * h > settings.MAX_PHOTO_PIXELS:
                raise UploadError("This photo has too many pixels.")
            if min(w, h) < settings.MIN_PHOTO_PIXELS:
                raise UploadError(f"This photo is only {w} × {h} pixels, too small for a magazine.")
            image.verify()
    except UploadError:
        raise
    except Exception as exc:        # any decoder failure means the file is not a usable picture
        raise UploadError("This file is not a photo that can be read.") from exc

    photo = Photo(id=uuid.uuid4(), caption=words.strip()[:4000], origin=Photo.UPLOAD, folder=str(issue.pk), sha256=digest, file_size=upload.size,
                  original_name=os.path.basename(upload.name or "")[-200:])
    photo.rel_path = f"{issue.pk}/{photo.id}.{FORMATS[kind]}"
    path = settings.UPLOAD_ROOT / photo.rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        upload.seek(0)
        with open(path, "xb") as target:
            shutil.copyfileobj(upload, target)
        photo.file_mtime = path.stat().st_mtime
        try:
            ingest(photo, path)
        except Exception as exc:
            raise UploadError("This photo is damaged and cannot be read.") from exc
        photo.captured_at = photo.captured_at or capture_date(taken[:40])
        with transaction.atomic():
            if digest not in admit(issue, [digest]):
                raise UploadError(limit_message(issue), limit=True)
            twin = Photo.objects.filter(origin=Photo.UPLOAD, folder=str(issue.pk), sha256=digest, missing=False).first()
            if twin:                # the same file arrived twice at the same moment
                remove_files(photo)
                return twin
            photo.save(force_insert=True)
    except BaseException:
        remove_files(photo)
        raise
    return photo


def remove_files(photo):
    """Only ever removes an upload and the small copies made from it, never a file from a folder of the user."""
    if photo.origin == Photo.UPLOAD:
        (settings.UPLOAD_ROOT / photo.rel_path).unlink(missing_ok=True)
        proxy = derived_path(photo.id, "proxy")
        for path in (proxy, proxy.with_suffix(".jpg"), derived_path(photo.id, "thumb")):
            path.unlink(missing_ok=True)
