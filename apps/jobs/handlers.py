"""What each kind of job does. Both can be run again safely after an interruption."""
import logging
import os
import re
import unicodedata

from django.conf import settings
from django.utils import timezone

from apps.analysis.photos import ai_reports, analyse, to_analyse
from apps.analysis.providers import enabled
from apps.layouts import registry
from apps.layouts.constraints import ERROR, WARNING, Finding
from apps.layouts.schema import Content, Instance
from apps.library import importer
from apps.magazines import author, services
from apps.magazines import story
from apps.newsroom import team
from apps.magazines.languages import get_language
from apps.magazines.composer import ComposeError, LeftOut, Order, compose, pics_from, setting_from
from apps.magazines.models import Export, Issue
from apps.magazines.products import choice, get_product, may_print, photo_limit, too_many
from apps.orders import production
from apps.rendering.images import LibrarySource, MissingSource, load_assets
from apps.rendering.pdf import PdfRenderer
from apps.rendering.preflight import contrast_findings, inspect, summarise

from .runner import Cancelled, UserFacingError

PHOTOS_GUESSED = 15     # to look at, while the folder is still being read

log = logging.getLogger(__name__)


def build(ctx):
    """Read, analyse what is new, find words and compose. Everything already known is reused, so running it again
    for another template, size or text costs nothing."""
    issue = ctx.job.issue
    issue.building = ctx.job                        # every paid request is recorded with this job
    if issue.origin == "folder":
        # Recorded first: a folder that cannot be composed is not tried again until something in it changes.
        signature = ctx.job.params.get("signature")
        Issue.objects.filter(pk=issue.pk).update(problem="", **({"signature": signature} if signature else {}))
    issue.refresh_from_db()
    told = issue.story and enabled()
    parts = lambda waiting, count=issue.page_count or 12: team.shares(waiting, count, told, issue.origin == "folder")
    try:
        if issue.origin == "folder":
            at = parts(PHOTOS_GUESSED)
            importer.scan(lambda fraction, message: ctx.stage(team.READING, fraction * at[team.LOOKING], message))
        photos = services.admitted_photos(issue)
        if photos is None:
            raise ComposeError(f"This folder has more than {photo_limit(issue)} photos. Choose which ones to use.")
        if count := too_many(issue):                    # before anything is sent to the AI: nothing is left out unasked
            raise ComposeError(choice(issue, count))
        waiting = len(to_analyse(issue, photos))
        at = parts(waiting)
        along = lambda name, until, f: at[name] + (at[until] - at[name]) * f        # how far along a part of the bar
        outcome = analyse(issue, photos, lambda done, total: ctx.stage(
            team.LOOKING, along(team.LOOKING, team.LAYING_OUT, done / total), f"{done + 1} of {total}"))
        pics = pics_from(photos, ai_reports(issue))
        captions = {str(p.pk): p.caption for p in photos if p.caption}
        notes = []
        if outcome["budget"] or outcome["refused"] or outcome["failed"]:
            notes.append("We could not analyse some photos just now. They were placed using local measurements.")

        ctx.stage(team.LAYING_OUT, at[team.LAYING_OUT])

        pages, notes_made = compose(registry.get_design(issue.style_id), pics, Order(
            title=issue.title, date=get_language(issue.language).month(timezone.localtime(issue.created_at)), pages=get_product(issue.product).pages,
            bleed=issue.bleed_mm, language=issue.language, captions=captions, edits=issue.edits, cover=issue.cover, look=issue.look),
            progress=lambda f: ctx.stage(team.LAYING_OUT, along(team.LAYING_OUT, team.PLANNING, f)))
        at = parts(waiting, sum(p.span for p in pages))         # now that it is known how many pages there are to write and draw
        more, cover_lines = list(notes_made), {}
        if issue.story and enabled():
            ctx.stage(team.PLANNING, at[team.PLANNING])
            setting = setting_from(issue.style_id, issue.bleed_mm, issue.title, pics, captions, issue.edits, copy=issue.copy, language=issue.language, look=issue.look)
            progress = lambda stage, f=0, message="": ctx.stage(stage, along(team.PLANNING, team.DRAWING, 0.85 * f), message)
            again = bool(ctx.job.params.get("again"))
            try:                                    # the pages stand without words: writing never stops the magazine
                if author.writes(issue):
                    problem, cover_lines = _by_one_author(issue, pages, pics, setting, captions, again, progress)
                    more.append(problem)
                else:
                    more.append(story.tell(issue, pages, issue.style_id, pics, setting, captions, again=again, progress=progress))
            except Cancelled:
                raise
            except Exception as exc:
                log.exception("The story could not be written for %s", issue.pk)
                Issue.objects.filter(pk=issue.pk).update(writing_failures=[{"reason": f"Writing stopped: {type(exc).__name__}"}])
                more.append(story.STOPPED)
        if issue.origin == "folder":
            broken = [p.name for p in importer.Photo.objects.filter(
                origin="folder", folder__startswith=issue.folder, missing=False).exclude(error="")]
            if broken:
                notes.append(f"These files could not be read: {', '.join(broken[:5])}{'…' if len(broken) > 5 else ''}")
        left_out = next((list(n.photos) for n in more if isinstance(n, LeftOut)), [])
        services.save_pages(issue, pages, [str(n) for n in notes + more if n], left_out)
        if cover_lines:
            services.save_cover_lines(issue, services.cover_of(issue), cover_lines)
        elif issue.story and enabled() and issue.language != "en" and story.STOPPED not in more:
            ctx.stage(team.WRITING, along(team.PLANNING, team.DRAWING, 0.85), "The cover")
            _cover_in_its_language(issue)
    except ComposeError as exc:
        Issue.objects.filter(pk=issue.pk).update(problem=str(exc))
        return {"problem": str(exc)}
    except Cancelled:                               # nothing went wrong, and a magazine that had pages keeps them
        if not issue.units.exists():
            Issue.objects.filter(pk=issue.pk).update(problem="This was stopped before the magazine was finished.")
        raise
    except Exception:
        Issue.objects.filter(pk=issue.pk).update(problem="The magazine could not be composed. Details are in the application window.")
        raise
    units = list(issue.units.all())
    for i, unit in enumerate(units):
        ctx.stage(team.DRAWING, along(team.DRAWING, "end", i / len(units)), f"Page {unit.label}")
        services.previews(unit)
    return {"pages": sum(p.span for p in pages), "analysed": outcome}


def _by_one_author(issue, pages, pics, setting, captions, again, progress):
    """The magazine from one author and one reader, its cover with it when the look's lines are in another language than the
    magazine. Returns (what stopped the writing, or "", the lines of the cover to keep)."""
    cover = next((p.content for p in pages if p.content.role == "cover"), None)
    lines = services.cover_lines_to_write(issue, cover) if cover and issue.language != "en" else {}
    texts, edited = (dict(cover.texts), list(cover.edited)) if cover else ({}, [])
    if lines:                                       # away while it is written: what stood there last time is no news to the author
        cover.texts = {s: t for s, t in texts.items() if s not in lines}
        cover.edited = [s for s in edited if s not in lines]
    trace = {}
    try:
        found = author.tell(issue, pages, issue.style_id, pics, setting, captions, cover=lines, trace=trace, again=again, progress=progress)
    finally:
        if lines:
            cover.texts |= {s: t for s, t in texts.items() if s in lines}
            cover.edited = sorted({*cover.edited, *(s for s in edited if s in lines)})
    return trace["problem"], {s: t for s, t in found.items() if t}


def _cover_in_its_language(issue):
    """The look's cover lines are English: in a magazine in another language the Writer writes every line of the cover, as
    Write the cover does. A cover that cannot be written keeps its lines, and the magazine is never stopped for it."""
    cover = services.cover_of(issue)
    if cover is None:
        return
    try:
        services.write_cover_lines(Issue.objects.get(pk=issue.pk), cover, label=None)
    except Exception:
        log.exception("The cover could not be written for %s", issue.pk)


def _verify_sources(assets):
    """The originals must still be the files that were imported."""
    found = []
    for asset in assets.values():
        try:
            if asset.original_path:
                if importer.safe_path(asset.original_path, asset.origin).stat().st_size != asset.original_size:
                    found.append(Finding("source_changed", ERROR, f"The original of {asset.label} has changed."))
                continue
            path = importer.safe_path(asset.rel_path, asset.origin)
            stat = path.stat()
            same = stat.st_size == asset.file_size and stat.st_mtime == asset.file_mtime
            if not same and importer.sha256_of(path) != asset.sha256:
                found.append(Finding("source_changed", ERROR, f"{asset.rel_path} has changed. Wait until the magazine is composed again."))
        except (OSError, importer.UnsafePath):
            found.append(Finding("source_missing", ERROR, f"{asset.rel_path} is no longer in the folder."))
    return found


def slug(text):
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "-", plain).strip("-")[:50] or "magazine"


def export(ctx):
    """Make the print PDF from the original files, then read it back to check it: the Proofreader's checks (margins,
    originals, empty places) and the Art Director's (words readable on their photographs)."""
    issue = ctx.job.issue
    if not may_print(issue):
        raise UserFacingError("The print file is available after unlocking this magazine.")
    revision = services.current_revision(issue)
    units = list(issue.units.all())
    if not units:
        raise UserFacingError("The magazine has no pages yet.")
    ctx.stage("Checking the pages", 0.02)
    blank = services.without_placeholders(issue, units)
    instances = [Instance.model_validate(u.instance) for u in units]
    assets = load_assets(e.asset_id for i in instances for e in i.elements if e.type == "image")
    findings = services.check_issue(issue, units) + _verify_sources(assets)
    for unit, instance in zip(units, instances):
        ctx.check()
        findings += contrast_findings(instance, assets, unit.first_page)
    if blank:
        findings.append(Finding("placeholder", WARNING, f"Some places on {'page' if len(blank) == 1 else 'pages'} {', '.join(blank)} have no "
                                "words yet. They are left empty in print."))

    def stop_on_errors(found):
        errors = [f for f in found if f.severity == ERROR]
        if errors:
            raise UserFacingError("The PDF was not made. " + " ".join(
                dict.fromkeys(f"{f'Page {f.page}: ' if f.page else ''}{f.message}" for f in errors[:4])))

    stop_on_errors(findings)
    # One file for each job: never the name of another one, and the same when this job is run again.
    name = f"{slug(issue.title)}-{timezone.localtime(ctx.job.created_at):%Y-%m-%d}-{ctx.job.pk}"
    settings.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    partial = settings.OUTPUT_DIR / f"{ctx.job.pk}.partial"
    try:
        try:
            PdfRenderer(LibrarySource("source"), assets).render(
                instances, partial, {"title": issue.title},
                lambda done, total: ctx.stage("Making the print PDF", 0.1 + 0.7 * done / total,
                                              f"Page {min(done + 1, total)} of {total}"))
        except MissingSource as exc:
            raise UserFacingError("A photo can no longer be read.") from exc
        ctx.stage("Checking the PDF", 0.85)
        extra, facts = inspect(partial, instances)
        stop_on_errors(extra)
        ctx.check()
        os.replace(partial, settings.OUTPUT_DIR / f"{name}.pdf")
    finally:
        partial.unlink(missing_ok=True)
    record, _ = Export.objects.update_or_create(issue=issue, filename=f"{name}.pdf", defaults={
        "revision": revision, "report": summarise(findings + extra) | {"facts": facts}})
    return {"export": str(record.pk)}


HANDLERS = {"build": build, "export": export} | production.HANDLERS
