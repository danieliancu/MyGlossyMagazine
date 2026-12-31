"""Persistent job queue on the database. One or more `runworker` processes consume it."""
import logging
import threading
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.models import F
from django.utils import timezone

from .models import Job

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 3


class Cancelled(Exception):
    pass


class UserFacingError(Exception):
    """An expected problem whose message is safe and useful to show."""


class Context:
    def __init__(self, job):
        self.job = job
        self._last = None
        self._top = job.progress or 0       # the bar never goes back: not for a text written again, nor for a job taken up again

    def check(self):
        if Job.objects.filter(pk=self.job.pk, cancel_requested=True).exists():
            raise Cancelled

    def stage(self, name, fraction=0.0, message=""):
        self.check()
        fraction = self._top = max(self._top, min(max(fraction, 0), 1))
        state = (name, round(fraction, 2), message[:400])
        if state != self._last:
            self._last = state
            Job.objects.filter(pk=self.job.pk).update(
                stage=name, progress=fraction, message=message[:400], heartbeat=timezone.now())


def enqueue(kind, issue=None, **params):
    """Reuse an identical active job, so a double click does not run the work twice."""
    for job in Job.objects.filter(kind=kind, issue=issue, status__in=[Job.QUEUED, Job.RUNNING]):
        if job.params == params and not job.cancel_requested:
            return job
    return Job.objects.create(kind=kind, issue=issue, params=params)


def cancel(job):
    if not Job.objects.filter(pk=job.pk, status=Job.QUEUED).update(
            status=Job.CANCELLED, finished_at=timezone.now(), cancel_requested=True):
        Job.objects.filter(pk=job.pk, status=Job.RUNNING).update(cancel_requested=True)


def recover_stale():
    limit = timezone.now() - timedelta(seconds=settings.JOB_STALE_SECONDS)
    stale = Job.objects.filter(status=Job.RUNNING, heartbeat__lt=limit)
    stale.filter(cancel_requested=True).update(status=Job.CANCELLED, finished_at=timezone.now())
    stale.filter(attempts__gte=MAX_ATTEMPTS).update(
        status=Job.FAILED, finished_at=timezone.now(), error="The worker stopped repeatedly while running this job.")
    return stale.update(status=Job.QUEUED, stage="Restarting after interruption")


def claim():
    """The next job, for this worker alone. Two workers can pick jobs of the same magazine at the same moment: the database
    lets only one of them start, and the other looks further."""
    recover_stale()
    busy = Job.objects.filter(status=Job.RUNNING, issue__isnull=False).values("issue")    # one job at a time for a magazine
    for job in Job.objects.filter(status=Job.QUEUED).exclude(issue__in=busy).order_by("created_at")[:5]:
        try:
            with transaction.atomic():
                taken = Job.objects.filter(pk=job.pk, status=Job.QUEUED).update(
                    status=Job.RUNNING, heartbeat=timezone.now(), attempts=F("attempts") + 1)
        except IntegrityError:
            continue
        if taken:
            job.refresh_from_db()
            return job
    return None


def _beat(job_id, stop):
    try:
        while not stop.wait(10):
            Job.objects.filter(pk=job_id).update(heartbeat=timezone.now())
    finally:
        connection.close()


def run(job, heartbeat=True):
    from .handlers import HANDLERS

    stop = threading.Event()
    if heartbeat:
        threading.Thread(target=_beat, args=(job.pk, stop), daemon=True).start()
    fields = {}
    try:
        result = HANDLERS[job.kind](Context(job)) or {}
        fields = {"status": Job.DONE, "progress": 1, "result": result, "stage": "Finished", "message": ""}
    except Cancelled:
        fields = {"status": Job.CANCELLED, "stage": "Cancelled"}
    except UserFacingError as exc:
        fields = {"status": Job.FAILED, "error": str(exc)}
    except Exception as exc:
        log.exception("Job %s failed", job.pk)
        fields = {"status": Job.FAILED, "error": f"Unexpected error: {type(exc).__name__}. Details are in the worker window."}
    finally:
        stop.set()
        if fields:
            Job.objects.filter(pk=job.pk).update(finished_at=timezone.now(), **fields)
    try:
        job.refresh_from_db()
    except Job.DoesNotExist:            # its magazine was deleted meanwhile: the worker goes on with the next one
        job.status = fields.get("status", Job.CANCELLED)
    return job
