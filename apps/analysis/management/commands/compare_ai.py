"""Compare AI services and image sizes on the same material, before anything changes in the application.

    manage.py compare_ai photos <folder> --run openai:gpt-5.4-nano:1024 --run openai:gpt-6-luna:640 --run qwen:qwen3.7-flash:640
    manage.py compare_ai texts <magazine id> --run openai:gpt-6-luna --run qwen:qwen3.7-flash

Nothing is saved and the application's budget is not used: the cost comes from the tokens each service reports. Use your
own authorised photographs or test pictures, never a customer's, until the service's region and data terms are checked.
"""
import io
import time
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.test import override_settings
from PIL import Image, ImageOps
from pydantic import ValidationError

from apps.access import budget
from apps.analysis import photos as analysis, writer
from apps.analysis.providers import PROVIDERS, ProviderError, get_provider
from apps.analysis.schema import PhotoReport
from apps.library.importer import SUPPORTED

# USD per million tokens (input, output[, cached input]). Public list prices of 17 December 2026; change them with --price.
# Without a cached price the cached input is counted at the full input price: never less than was spent.
PRICES = {"gpt-6-luna": (0.10, 0.50, 0.01), "gpt-5.4-nano": (0.20, 1.25), "qwen3.7-flash": (0.028, 0.110)}


def cost(model, prices, input_tokens, output_tokens, cached_tokens=0):
    """USD, as the application bills it (budget.micro_usd): the input a service kept from an earlier request at its lower price."""
    price_in, price_out, *rest = prices.get(model, (0, 0))
    cached = min(cached_tokens, input_tokens)
    return ((input_tokens - cached) * price_in + cached * (rest[0] if rest else price_in) + output_tokens * price_out) / 1e6


def prepared(path, px):
    """The same copy the application sends: reduced, upright, without metadata."""
    with Image.open(path) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((px, px), Image.Resampling.LANCZOS)
    clean = Image.new("RGB", image.size)
    clean.paste(image)
    buffer = io.BytesIO()
    clean.save(buffer, "JPEG", quality=82)
    return buffer.getvalue()


class Meter:
    """Stands in for the budget: counts what each request used, saves nothing."""
    BudgetExhausted = budget.BudgetExhausted

    charged_to = staticmethod(budget.charged_to)        # the role at work, as the writer names it: nothing is kept

    def __init__(self):
        self.calls, self.input, self.output, self.cached = 0, 0, 0, 0

    def reserve(self, *args, **kwargs):
        self.calls += 1
        return None

    def settle(self, entry, input_tokens, output_tokens, cached_tokens=0):
        self.input += input_tokens
        self.output += output_tokens
        self.cached += cached_tokens

    def release(self, entry):
        pass

    def uncertain(self, entry):
        pass


def sentences(text):
    return len([s for s in writer.re.split(r"(?<=[.!?…])\s+", str(text).strip()) if s])


class Rollback(Exception):
    pass


class Command(BaseCommand):
    help = "Compare AI services and image sizes on the same photographs or the same magazine. Nothing is saved."

    def add_arguments(self, parser):
        parser.add_argument("what", choices=["photos", "texts"])
        parser.add_argument("target", help="A folder of photographs, or the id of a magazine.")
        parser.add_argument("--run", action="append", required=True,
                            help="service:model[:px], for example openai:gpt-6-luna:640. The first run is the reference.")
        parser.add_argument("--price", action="append", default=[], help="model=input,output[,cached] in USD per million tokens.")
        parser.add_argument("--languages", default="ro,en", help="For texts.")
        parser.add_argument("--limit", type=int, default=50, help="Photographs at most.")

    def handle(self, *args, what, target, run, price, languages, limit, **options):
        prices = dict(PRICES)
        for item in price:
            model, _, values = item.partition("=")
            prices[model] = tuple(float(v) for v in values.split(","))
        runs = []
        for spec in run:
            service, model, *px = spec.split(":")
            if service not in PROVIDERS:
                raise CommandError(f"Unknown service {service}. Known: {', '.join(PROVIDERS)}.")
            if model not in prices and service != "simulated":
                self.stderr.write(f"No price for {model}: its cost shows as 0. Add --price {model}=input,output.")
            runs.append((service, model, int(px[0]) if px else settings.AI["image_px"]))
        if any(service == "qwen" for service, *_ in runs):
            self.stderr.write("Qwen: only your own authorised or test pictures, until the region and data terms are checked.")
        if what == "photos":
            self.photos(Path(target), runs, prices, limit)
        else:
            self.texts(target, runs, prices, languages.split(","))

    def photos(self, folder, runs, prices, limit):
        files = sorted(p for p in folder.iterdir() if p.suffix.lower() in SUPPORTED)[:limit] if folder.is_dir() else []
        if not files:
            raise CommandError(f"No photographs in {folder}.")
        totals = {r: {"usd": 0.0, "seconds": 0.0, "valid": 0, "faces": 0, "fewer_faces": 0, "retry": 0} for r in runs}
        reference = {}
        self.stdout.write("photo\trun\tinput\toutput\tusd\tseconds\tvalid\tfaces\tcover\tretry at 1024")
        for path in files:
            for r in runs:
                service, model, px = r
                provider, started = get_provider(service), time.monotonic()
                try:
                    reply = provider.complete(analysis.SYSTEM, "Report on this photograph.", PhotoReport, analysis.MAX_OUTPUT,
                                              image=prepared(path, px), model=model)
                except ProviderError as exc:
                    self.stdout.write(f"{path.name}\t{':'.join(map(str, r))}\terror: {exc}")
                    continue
                seconds, usd = time.monotonic() - started, cost(model, prices, reply.input_tokens, reply.output_tokens, reply.cached_tokens)
                try:
                    report = PhotoReport.model_validate_json(reply.text)
                except ValidationError:
                    report = None
                faces = sum(z.kind == "face" for z in report.protect) if report else 0
                row = totals[r]
                row["usd"] += usd
                row["seconds"] += seconds
                row["valid"] += report is not None
                row["faces"] += faces
                row["retry"] += analysis.needs_detail(report)
                if r == runs[0]:
                    reference[path] = faces
                elif faces < reference.get(path, 0):
                    row["fewer_faces"] += 1
                self.stdout.write(f"{path.name}\t{':'.join(map(str, r))}\t{reply.input_tokens}\t{reply.output_tokens}\t{usd:.6f}\t"
                                  f"{seconds:.1f}\t{'yes' if report else 'NO'}\t{faces}{' (fewer)' if faces < reference.get(path, 0) else ''}\t"
                                  f"{report.cover_score if report else '-'}\t{'yes' if analysis.needs_detail(report) else ''}")
        self.stdout.write(f"\n{len(files)} photographs\nrun\tusd\tusd/photo\tseconds\tvalid\tfaces\tphotos with fewer faces\twould retry at 1024")
        for r, t in totals.items():
            self.stdout.write(f"{':'.join(map(str, r))}\t{t['usd']:.4f}\t{t['usd'] / len(files):.6f}\t{t['seconds']:.0f}\t"
                              f"{t['valid']}\t{t['faces']}\t{t['fewer_faces']}\t{t['retry']}")

    def texts(self, pk, runs, prices, languages):
        from apps.layouts.schema import Content
        from apps.magazines import services, story
        from apps.magazines.composer import Page, pics_from, setting_from
        from apps.magazines.models import Issue

        try:
            issue = Issue.objects.get(pk=pk)
        except (Issue.DoesNotExist, ValueError, ValidationError) as exc:
            raise CommandError(f"No magazine {pk}.") from exc
        photos = services.admitted_photos(issue) or list(services.issue_photos(issue))
        captions = {str(p.pk): p.caption for p in photos if p.caption}
        self.stdout.write("run\tlanguage\trequests\tinput\toutput\tusd\tseconds\tplaces filled\tsentences refused")
        for service, model, _ in runs:
            for language in languages:
                meter, refused = Meter(), [0]
                real_verified = writer.verified

                def counting(text, sources, language="en"):
                    kept = real_verified(text, sources, language)
                    refused[0] += max(sentences(text) - sentences(kept), 0)
                    return kept

                started = time.monotonic()
                try:
                    with transaction.atomic(), override_settings(AI=settings.AI | {"provider": service, "model": model},
                                                                 QWEN=settings.QWEN | {"model": model}), \
                            mock.patch.object(writer, "budget", meter), mock.patch.object(writer, "verified", counting):
                        issue.refresh_from_db()
                        issue.language, issue.copy = language, {}
                        pages = []
                        for unit in issue.units.all():
                            content = Content.model_validate(unit.content)
                            content.texts = {k: v for k, v in content.texts.items()
                                             if k in content.edited or k not in content.placeholder}
                            pages.append(Page(unit.first_page, unit.span, content))
                        pics = pics_from(photos, analysis.ai_reports(issue))
                        setting = setting_from(issue.style_id, issue.bleed_mm, issue.title, pics, captions, issue.edits,
                                               language=language, look=issue.look)
                        wanted = [(page, e) for page, e, _ in story.places(
                            pages, issue.style_id, pics, story.own_words(captions, issue.edits), language)]
                        problem = story.tell(issue, pages, issue.style_id, pics, setting, captions, again=True)
                        filled = sum(bool(page.content.texts.get(e.slot)) for page, e in wanted)
                        raise Rollback
                except Rollback:
                    pass
                seconds = time.monotonic() - started
                usd = cost(model, prices, meter.input, meter.output, meter.cached)
                self.stdout.write(f"{service}:{model}\t{language}\t{meter.calls}\t{meter.input}\t{meter.output}\t{usd:.5f}\t"
                                  f"{seconds:.0f}\t{filled} of {len(wanted)}{' (' + problem + ')' if problem else ''}\t{refused[0]}")
