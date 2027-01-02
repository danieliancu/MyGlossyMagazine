"""Set the two ways of writing side by side on the same pages: the newsroom (story.tell) and the one author (author.tell).

    manage.py compare_ways <magazine id> [<magazine id> ...] [--way now --way one] [--language fr] [--times 2] [--together 60] > out.json

`--together N`: one large magazine of up to N photographs taken from all the magazines named. Nothing is saved and the
application's budget is not used: the cost comes from the tokens the service reports. What is printed is JSON."""
import json
import threading
import time
import uuid
from copy import deepcopy
from unittest import mock

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.access import budget
from apps.analysis import photos as analysis, writer
from apps.layouts import registry
from apps.layouts.schema import Content
from apps.magazines import author, looks, services, story
from apps.magazines.composer import Order, Page, compose, own_words, pics_from, setting_from
from apps.magazines.models import Issue
from apps.magazines.products import product_ids, get_product


class Purse:
    """Stands in for the budget: what each role spent, nothing saved."""
    BudgetExhausted = budget.BudgetExhausted
    charged_to = staticmethod(budget.charged_to)

    def __init__(self):
        self.lock, self.roles, self.calls = threading.Lock(), {}, 0

    def reserve(self, *args, **kwargs):
        return budget.ROLE.get() or "Writer"

    def settle(self, role, input_tokens, output_tokens, cached_tokens=0):
        with self.lock:
            self.calls += 1
            row = self.roles.setdefault(role, {"calls": 0, "input": 0, "cached": 0, "output": 0, "gbp": 0})
            row["calls"] += 1
            row["input"] += input_tokens
            row["cached"] += cached_tokens
            row["output"] += output_tokens
            row["gbp"] += budget.micro_usd(input_tokens, output_tokens, cached_tokens) / 1e6 * settings.USD_TO_GBP

    def release(self, role):
        pass

    def uncertain(self, role):
        with self.lock:
            self.roles.setdefault(f"{role} (lost)", {"calls": 0, "input": 0, "cached": 0, "output": 0, "gbp": 0})["calls"] += 1


def material(issue):
    """The pages of a magazine without the words we wrote, and what is known about its photographs."""
    photos = list(services.issue_photos(issue))
    pages = []
    for unit in issue.units.order_by("first_page"):
        content = Content.model_validate(unit.content)
        mine = set(content.edited) - set((issue.edits or {}).get("cover_lines", {}) if content.role == "cover" else ())
        content.texts = {k: v for k, v in content.texts.items() if k in mine or k not in content.placeholder}
        content.edited = sorted(mine)
        pages.append(Page(unit.first_page, unit.span, content))
    return pages, photos, analysis.ai_reports(issue)


def together(issues, most):
    """One large magazine from the photographs of several, composed as the site composes."""
    photos, reports = {}, {}
    for issue in issues:
        reports |= analysis.ai_reports(issue)
        for p in services.issue_photos(issue):
            photos.setdefault(p.sha256, p)
    photos = [p for p in photos.values() if p.sha256 in reports][:most]
    first = issues[0]
    product = next(p for p in product_ids() if get_product(p).max_photos >= len(photos))
    issue = Issue(title=first.title, style_id=first.style_id, look=first.look, language=first.language, voice=first.voice, product=product,
                  brief=first.brief, story=True)
    pages, _ = compose(registry.get_design(issue.style_id), pics_from(photos, reports), Order(
        title=issue.title, date="January 2027", pages=get_product(product).pages, bleed=3, language=issue.language, captions={}, edits={}, cover="", look=issue.look))
    return issue, pages, photos, reports


def written(issue, way, pages, photos, reports):
    """One way of writing on a copy of these pages, as a magazine that is not in the database: nothing can be saved."""
    issue, pages, purse = deepcopy(issue), deepcopy(pages), Purse()
    issue.pk, issue.copy, issue.newsroom = uuid.uuid4(), {}, {}
    pics, captions = pics_from(photos, reports), {str(p.pk): p.caption for p in photos if p.caption}
    setting = setting_from(issue.style_id, issue.bleed_mm, issue.title, pics, captions, issue.edits, language=issue.language, look=issue.look)
    cover = next((p for p in pages if p.content.role == "cover"), None)
    lines = {}
    if cover and issue.language != "en":            # the look's own lines are English: the cover is written too
        slots = registry.get_template(cover.content.template_id).text_slots
        lines = {s: t for s, t in looks.cover_words(issue.look).items() if t and s in slots and s not in services.NOT_WRITTEN_ON_COVER and s not in cover.content.edited}
        cover.content.texts |= lines
    trace, started, problem = {}, time.monotonic(), ""
    with mock.patch.object(writer, "budget", purse):
        if way == "now":
            problem = story.tell(issue, pages, issue.style_id, pics, setting, captions, again=True)
            trace["desk"] = issue.newsroom.get("desk")
            trace["left"] = issue.writing_failures
            if lines:
                chapters = [t for p in pages if p is not cover and (t := p.content.texts.get("headline"))]
                found = story.cover_lines(issue, cover.content, setting, cover.first_page, pics, own_words(captions, issue.edits), lines, chapters, any_room=True)
                cover.content.texts |= found
        else:
            cover.content.texts = {s: t for s, t in cover.content.texts.items() if s not in lines} if cover else {}
            found = author.tell(issue, pages, issue.style_id, pics, setting, captions, cover=lines, trace=trace)
            cover.content.texts |= {s: found.get(s) or t for s, t in lines.items()}
    seconds = time.monotonic() - started
    number, spreads = {}, []
    for page in pages:
        mine = [p.asset_id for p in page.content.photos.values()]
        for a in mine:
            number.setdefault(a, len(number) + 1)
        spreads.append({"page": page.first_page, "role": page.content.role, "photos": [number[a] for a in mine], "texts": page.content.texts,
                        "captions": {number[a]: setting.suggested[a] for a in mine if setting.suggested.get(a)},
                        "room": {s: len(t) for s, t in page.content.placeholder.items() if not s.startswith("caption")},
                        "empty": [s for s in page.content.placeholder if not s.startswith("caption") and not page.content.texts.get(s)]})
    return {"title": issue.title, "language": issue.language, "way": way, "problem": problem, "pages": sum(p.span for p in pages), "photographs": len(pics),
            "printed": len(number), "seconds": round(seconds, 1), "gbp": round(sum(r["gbp"] for r in purse.roles.values()), 5), "calls": purse.calls,
            "roles": purse.roles, "ids": {n: a for a, n in number.items()}, "owner": writer._context(issue), "told": writer.told.facts(issue.edits),
            "spreads": spreads, "trace": trace}


class Command(BaseCommand):
    help = "The newsroom and the one author on the same pages. Nothing is saved."

    def add_arguments(self, parser):
        parser.add_argument("issues", nargs="+")
        parser.add_argument("--way", action="append", choices=["now", "one"])
        parser.add_argument("--language", default="")
        parser.add_argument("--times", type=int, default=1)
        parser.add_argument("--together", type=int, default=0)
        parser.add_argument("--effort", default="", help="How much the author thinks: low, medium.")

    def handle(self, *args, **options):
        author.EFFORT = options["effort"] or author.EFFORT
        issues, out = [Issue.objects.get(pk=pk) for pk in options["issues"]], []
        if options["together"]:
            work = [together(issues, options["together"])]
        else:
            work = [(issue, *material(issue)) for issue in issues]
        for issue, pages, photos, reports in work:
            issue.language = options["language"] or issue.language
            for _ in range(options["times"]):
                for way in options["way"] or ["now", "one"]:
                    out.append(written(issue, way, pages, photos, reports))
                    self.stderr.write(f"{issue.title} {issue.language} {way}: £{out[-1]['gbp']} {out[-1]['seconds']} s {out[-1]['calls']} calls")
        self.stdout.write(json.dumps(out, ensure_ascii=False, indent=1))
