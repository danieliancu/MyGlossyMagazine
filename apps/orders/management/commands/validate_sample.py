"""Shows two print files to the printer's Full validation, without placing anything, and says whether it accepted them and whether
it fetched the files while it validated. Run it against the printer's test environment (BOOKVAULT_API_URL and BOOKVAULT_API_KEY of
staging), once with the files open and once with --closed: if only the open run passes, the printer needs the files while it validates.

  manage.py validate_sample                       the files of the latest order that has both
  manage.py validate_sample --order SE-1234       the files of that order
  manage.py validate_sample --inside a.pdf --cover b.pdf --product standard --pages 20
"""
import shutil
import time
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse
from django.utils import timezone

from apps.orders.models import Order, OrderFile, SampleCheck
from apps.orders.offers import Blocked, offer
from apps.orders.printer import Job, NotSetUp, PrinterDown, PrinterError, printer

WAIT = 20                       # seconds we keep listening after the answer, for a printer that fetches a little later
ADDRESS = {"name": "TEST ONLY - DO NOT PRINT", "line1": "10 Downing Street", "line2": "", "town": "London", "county": "", "postcode": "SW1A 2AA",
           "phone": "02000000000"}


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("--order", help="the reference of an order whose two files are used")
        parser.add_argument("--inside", help="a PDF of the inside pages")
        parser.add_argument("--cover", help="a PDF of the cover")
        parser.add_argument("--product", help="the edition of those two files, standard or premium")
        parser.add_argument("--pages", type=int, help="the number of pages of those two files")
        parser.add_argument("--closed", action="store_true", help="the printer cannot fetch the files while it validates")
        parser.add_argument("--by", default="", help="who asked, for the admin")

    def handle(self, *args, **options):
        inside, cover, product, pages = self._files(options)
        check = SampleCheck.objects.create(by=options["by"][:150], open=not options["closed"], product=product, pages=pages,
                                           inside_name="-", cover_name="-", printer_url=settings.BOOKVAULT["url"][:200])
        folder = settings.ORDERS_DIR / "samples"
        folder.mkdir(parents=True, exist_ok=True)
        check.inside_name, check.cover_name = f"sample-{check.pk}-inside.pdf", f"sample-{check.pk}-cover.pdf"
        shutil.copyfile(inside, folder / check.inside_name)
        shutil.copyfile(cover, folder / check.cover_name)
        if check.open:
            check.open_until = timezone.now() + timedelta(minutes=SampleCheck.OPEN_MINUTES)
        check.save()
        link = lambda token: settings.PUBLIC_SITE_URL + reverse("sample_file", args=[token])
        try:
            ask = printer()
            found = offer(product, pages, ADDRESS["postcode"], income=0, least=-10**9)
            job = Job(f"SAMPLE-{check.pk}-{check.at:%H%M%S}", product, pages, found.made.sku, "Sample - do not print", found.service.id,
                      ADDRESS, link(check.cover_token), link(check.inside_token))
            problems = [str(p) for p in ask.validate(job)]
        except (Blocked, NotSetUp, PrinterError, PrinterDown) as exc:
            check.answer, check.done = (getattr(exc, "reason", "") or str(exc))[:500], timezone.now()
            check.save(update_fields=["answer", "done"])
            raise CommandError(check.answer) from exc
        if check.open:
            time.sleep(WAIT)
        check.refresh_from_db(fields=["fetches"])
        fetched = sorted({f["kind"] for f in check.fetches})
        check.problems, check.done = problems, timezone.now()
        check.answer = (("Accepted. " if not problems else "Refused: " + " ".join(problems)[:300] + ". ")
                        + (f"The printer fetched {' and '.join(fetched)} while it validated." if fetched else "The printer fetched no file.")
                        + ("" if check.open else " The files were closed."))[:500]
        check.save(update_fields=["problems", "done", "answer"])
        self.stdout.write(f"{check}: {check.answer}")

    def _files(self, options):
        if options["inside"] or options["cover"]:
            if not (options["inside"] and options["cover"] and options["product"] and options["pages"]):
                raise CommandError("Give --inside, --cover, --product and --pages together.")
            paths = Path(options["inside"]), Path(options["cover"])
            if not all(p.exists() for p in paths):
                raise CommandError("One of the two files is not there.")
            return *paths, options["product"], options["pages"]
        orders = Order.objects.filter(reference=options["order"]) if options["order"] else Order.objects.order_by("-pk")
        for order in orders:
            files = {f.kind: f.path for f in order.files.all()}
            if len(files) == 2 and all(p.exists() for p in files.values()):
                return files[OrderFile.INSIDE], files[OrderFile.COVER], order.product, order.pages
        raise CommandError("No order has both print files. Make them for one, or give --inside and --cover.")
