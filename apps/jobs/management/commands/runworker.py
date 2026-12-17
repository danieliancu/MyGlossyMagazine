import time

from django.core.management.base import BaseCommand

from apps.jobs.runner import claim, run
from apps.library.expiry import purge
from apps.library.watcher import Watcher


class Command(BaseCommand):
    help = "Watch the photo folders, compose magazines and make PDFs."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Empty the queue, then stop.")

    def handle(self, *args, **options):
        self.stdout.write("Worker ready.")
        watcher, last, purged = Watcher(), 0, 0
        try:
            while True:
                if not options["once"] and time.monotonic() - last > 2.5:
                    watcher.look()
                    last = time.monotonic()
                if time.monotonic() - purged > 3600 or not purged:
                    purge()
                    purged = time.monotonic()
                job = claim()
                if job:
                    self.stdout.write(f"{job.kind} {job.pk} started")
                    job = run(job)
                    self.stdout.write(f"{job.kind} {job.pk} {job.status} {job.error}")
                elif options["once"]:
                    return
                else:
                    time.sleep(0.7)
        except KeyboardInterrupt:
            self.stdout.write("Worker stopped.")
