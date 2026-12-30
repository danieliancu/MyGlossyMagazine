import logging
import time

from django.core.management.base import BaseCommand

from apps.jobs.runner import claim, run
from apps.library.expiry import purge
from apps.library.watcher import Watcher
from apps.magazines.redraw import Redraw
from apps.orders.production import routine

log = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Watch the photo folders, compose magazines and make PDFs."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Empty the queue, then stop.")

    def handle(self, *args, **options):
        self.stdout.write("Worker ready.")
        watcher, redraw, last, purged, looked = Watcher(), Redraw(), 0, 0, 0
        try:
            while True:
                if not options["once"] and time.monotonic() - last > 2.5:
                    watcher.look()
                    last = time.monotonic()
                if time.monotonic() - purged > 3600 or not purged:
                    purged = time.monotonic()
                    try:
                        purge()
                    except Exception:               # magazines are still made; it is tried again in an hour
                        log.exception("Old magazines could not be cleaned up")
                if time.monotonic() - looked > 60 or not looked:
                    looked = time.monotonic()
                    try:
                        routine()
                    except Exception:
                        log.exception("The printed orders could not be looked after")
                job = claim()
                if job:
                    self.stdout.write(f"{job.kind} {job.pk} started")
                    job = run(job)
                    self.stdout.write(f"{job.kind} {job.pk} {job.status} {job.error}")
                elif options["once"]:
                    return
                elif not redraw.step():         # nothing to make: a saved page the new drawing code has not drawn yet
                    time.sleep(0.7)
        except KeyboardInterrupt:
            self.stdout.write("Worker stopped.")
