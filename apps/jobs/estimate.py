"""How long a job still has to go, for the customer and for admin: from how long such jobs took before, for as many
photographs, then corrected by how far this one has come. Counted on the server, without any AI."""
from statistics import median

from django.core.cache import cache
from django.utils import timezone

PER_PHOTO = 4.0         # seconds a photograph, until enough magazines were made to know better
FLOOR = 40.0            # seconds a magazine takes whatever its photographs (writing, laying out, saving)
KNOWN = 5               # finished jobs needed before they are trusted
RECENT = 30             # finished jobs looked at


def _photos(job):
    if not job.issue_id:
        return 0
    from apps.magazines.services import issue_photos
    return issue_photos(job.issue).count()


def _rate(kind):
    """(seconds a photograph, seconds whatever the photographs) of the jobs of this kind finished lately."""
    def measured():
        from .models import Job
        done = Job.objects.filter(kind=kind, status=Job.DONE, finished_at__isnull=False, issue__isnull=False).order_by("-created_at")[:RECENT]
        rates = [((j.finished_at - j.created_at).total_seconds() - FLOOR) / n for j in done if (n := _photos(j))]
        rates = [r for r in rates if 0 < r < 60]
        return median(rates) if len(rates) >= KNOWN else PER_PHOTO
    return cache.get_or_set(f"job-rate:{kind}", measured, 300), FLOOR


def seconds_left(job):
    if not job.active:
        return None
    rate, floor = _rate(job.kind)
    total = floor + rate * _photos(job)
    gone = (timezone.now() - job.created_at).total_seconds()
    left = total - gone
    if job.progress >= 0.15:             # how far it has come says the rest, once it has come far enough
        by_progress = gone * (1 - job.progress) / job.progress
        left = by_progress if left < 10 else (left + by_progress) / 2 if gone > total / 2 else left
    return max(left, 5)


def words(seconds):
    """"About 2 min left", in round figures: never a precision we do not have."""
    if seconds is None:
        return ""
    if seconds < 50:
        return "Less than a minute left"
    minutes = max(round(seconds / 60), 1)
    return f"About {minutes} min left"


def left(job):
    return words(seconds_left(job))
