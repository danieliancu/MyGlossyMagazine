"""Everything that changes a magazine. Each change is validated and versioned, so it can be undone."""
import hashlib
import io
import json
import re
import threading
from copy import copy
from types import SimpleNamespace
from dataclasses import replace

from django.conf import settings
from django.urls import reverse
from django.db import transaction
from django.db.models import Count, Max, Q
from PIL import Image
from pydantic import ValidationError

from apps.analysis.photos import ai_reports
from apps.layouts import registry
from apps.layouts.constraints import check, check_sequence
from apps.layouts.resolver import inside_photos, resolve
from apps.rendering.text import plain, tidy
from apps.layouts.schema import Anchor, Content, DrawnRect, Frame, Instance, PhotoPlacement, Stashed
from apps.library.models import Photo
from apps.library.uploads import admit, limit_message, waiting
from apps.rendering.images import LibrarySource, effective_ppi, load_assets, oriented
from apps.rendering.pdf import RENDERER_VERSION, drawings, rasterise, render_bytes, write_atomic
from apps.rendering.text import split_to_fit

from . import binding, looks, state
from .brief import facts
from .composer import AUTOMATIC, SHORT, against_blind, bare_places, fill, no_more_than_blind, own_words, pics_from, framed, printed_cover_words, say, setting_from
from .languages import get_language
from .models import TITLE_LENGTH, Export, Issue, Revision, Unit
from .placeholder import Filler

ISSUE_FIELDS = ("title", "style_id", "bleed_mm", "page_count", "product", "edits", "story", "language")
PREVIEW_DPI = 110            # for the screen only; the print file is made from the originals
KEPT_REVISIONS = 60
TALK = ("told", "told_writes")       # issue.edits kept through Undo


class EditError(Exception):
    """A change that cannot be made; the message explains why."""


class GoneError(EditError):
    """What should be changed is no longer there."""


# --- photographs ----------------------------------------------------------------

def issue_photos(issue):
    """Every readable photograph of this magazine, from its folder and from the browser."""
    mine = Q(origin=Photo.UPLOAD, folder=str(issue.pk))
    if issue.origin == "folder" and issue.folder:
        mine |= Q(origin=Photo.FOLDER) & (Q(folder=issue.folder) | Q(folder__startswith=issue.folder + "/"))
    return Photo.objects.filter(mine, error="", missing=False)


def photo_counts(issues):
    """{magazine id: how many photographs `issue_photos` finds}, of several magazines."""
    read = Photo.objects.filter(error="", missing=False).order_by()
    own = dict(read.filter(origin=Photo.UPLOAD, folder__in=[str(i.pk) for i in issues]).values_list("folder").annotate(n=Count("pk")))
    named = {i.pk for i in issues if i.origin == "folder" and i.folder}
    inside = list(read.filter(origin=Photo.FOLDER).values_list("folder").annotate(n=Count("pk"))) if named else []
    return {i.pk: own.get(str(i.pk), 0) + sum(n for f, n in inside if i.pk in named and (f == i.folder or f.startswith(i.folder + "/")))
            for i in issues}


def admitted_photos(issue):
    """The photographs that may be used now: the user's choice, within the limit.

    None: there are more than the limit and the user has to choose first.
    """
    photos = list(issue_photos(issue))
    if issue.selection is not None:
        chosen = set(issue.selection)
        photos = [p for p in photos if str(p.pk) in chosen or issue.origin == "folder" and p.origin == Photo.UPLOAD]
    digests = list(dict.fromkeys(p.sha256 for p in sorted(photos, key=lambda p: p.rel_path)))
    from .products import photo_limit

    if issue.selection is None and len(digests) > photo_limit(issue):
        return None
    allowed = admit(issue, digests)
    return [p for p in photos if p.sha256 in allowed]


def originals_of(issue):
    """{left: how many originals have not arrived, total: how many there will be, missing: those photographs}"""
    rows = list(waiting(issue).order_by("original_name"))
    total = Photo.objects.filter(origin=Photo.UPLOAD, folder=str(issue.pk), shrunk=True, missing=False, error="").count()
    return {"left": len(rows), "total": total, "missing": [{"id": str(p.pk), "name": p.name} for p in rows]}


def originals_missing(issue):
    """Photographs that stand on the pages and whose originals have not arrived."""
    used = {p["asset_id"] for u in issue.units.all() for p in u.content["photos"].values()}
    return waiting(issue).filter(pk__in=used).count()


def photo_count(issue):
    """How many different photographs it uses, or would use if it could."""
    photos, chosen = issue_photos(issue), issue.selection
    return len({sha for pk, sha, origin in photos.values_list("pk", "sha256", "origin")
                if chosen is None or str(pk) in chosen or issue.origin == "folder" and origin == Photo.UPLOAD})


def also_use(issue, photo):
    """A photograph that came after the choice belongs to it."""
    if issue.origin == "upload" and issue.selection is not None and str(photo.pk) not in issue.selection:
        issue.selection = [*issue.selection, str(photo.pk)]
        issue.save(update_fields=["selection"])


def choose_photos(issue, ids):
    """Remember which photographs to use, when there are more than the edition or a magazine can hold."""
    from .products import get_product, photo_limit

    photos = {str(p.pk): p for p in issue_photos(issue)}
    chosen = [i for i in dict.fromkeys(ids) if i in photos]
    digests = {photos[i].sha256 for i in chosen}
    known = set(issue.admitted.values_list("sha256", flat=True))
    if len(known | digests) > photo_limit(issue):
        raise EditError(f"{limit_message(issue)} This magazine has already used {len(known)}."
                        if known - digests else limit_message(issue))
    if not chosen:
        raise EditError("Choose at least one photo.")
    if issue.access != Issue.UNLOCKED and len(digests) > (most := get_product(issue.product).max_photos):
        raise EditError(f"{get_product(issue.product).name} holds up to {most} photos.")
    issue.selection = chosen
    issue.save(update_fields=["selection"])


# --- resolving ----------------------------------------------------------------

def setting_for(issue, contents, known=None):
    """`contents`: iterable of (first_page, Content) for the whole issue. `known`: ({id: photograph}, ai_reports) of the
    magazine, when it is asked for page after page."""
    contents = list(contents)
    ids = {p.asset_id for _, c in contents for p in c.photos.values()}
    photos = [known[0][i] for i in ids if i in known[0]] if known else list(Photo.objects.filter(pk__in=ids))
    reports = known[1] if known else ai_reports(issue)
    setting = setting_from(
        issue.style_id, issue.bleed_mm, issue.title, pics_from(photos, reports),
        {str(p.pk): p.caption for p in photos if p.caption}, issue.edits,
        [(" ".join(plain(title).split()), page, " ".join(plain(_standfirst(c)).split())) for page, c in contents if c.chapter and (title := _headline(c))],
        issue.copy if issue.story else None, issue.language, issue.look)
    return replace(setting, unwritten=frozenset(page for page, c in contents if c.chapter and not c.texts.get("headline")),
                   inside=inside_photos(contents))


def _headline(content):
    return content.texts.get("headline") or ("" if "headline" in content.edited else content.placeholder.get("headline", ""))


def _standfirst(content):
    """The few words under a chapter's title: the contents may show them beneath it."""
    return content.texts.get("standfirst") or ("" if "standfirst" in content.edited else content.placeholder.get("standfirst", ""))


def empty_places(issue):
    """Before paying: {count, href} of the places that show sample text and would be empty in print, by the same rule as
    without_placeholders (a place emptied on purpose is not one), with a link to the first page of them; None when there is none."""
    count, first = 0, None
    for unit in issue.units.order_by("first_page"):
        content = unit.content
        # only what the page really shows as sample text, as the editor marks it: a caption written with the story is not empty,
        # and a place the page had no room for is not there at all
        shown = {e.get("slot") for e in unit.instance.get("elements", []) if e.get("type") == "text" and e.get("sample")}
        dummy = [s for s in content.get("placeholder", {}) if not content.get("texts", {}).get(s) and s not in content.get("edited", [])
                 and s in shown]
        count += len(dummy)
        first = first or (unit.first_page if dummy else None)
    return {"count": count, "href": f"{reverse('magazine', args=[issue.pk])}?page={first}"} if count else None


def without_placeholders(issue, units):
    """Resolve the units as they are printed: without the blind text. Nothing is saved. Returns the labels of the pages concerned."""
    parsed, pages, shown = [], [], []
    for unit in units:
        content = Content.model_validate(unit.content)
        shown.append((unit, content))
        dummy = [s for s in content.placeholder if not content.texts.get(s) and s not in content.edited]
        if dummy:
            texts = dict(content.texts)
            if "headline" in dummy and "kicker" not in content.edited:
                texts["kicker"] = ""                # nothing is announced without a title
            content = content.model_copy(update={"placeholder": {}, "texts": texts, "edited": [*content.edited, *(
                s for s in dummy if not s.startswith("caption_"))]})
        parsed.append((unit, content, dummy))
    if any(dummy for _, _, dummy in parsed):
        setting = setting_for(issue, [(u.first_page, c) for u, c, _ in parsed])
        kept = _kept(issue, shown)
        for unit, content, dummy in parsed:
            printed = glued(issue, unit.first_page, resolve(content, setting, unit.first_page)).model_dump(mode="json")
            if not dummy and kept(unit, printed):
                continue
            if dummy and printed != unit.instance:
                pages.append(str(unit.label))
            unit.instance = printed
    return pages


def glued(issue, page, instance):
    """Beside a glued spine the inside of the cover stays without ink, so that the glue holds. Drawn like everything else: the
    preview shows what is printed."""
    from .products import get_product

    glue, width = get_product(issue.product).print.glue_mm, instance.trim_mm.width
    for number, x in ((2, width - glue), (issue.page_count - 1, 0)):
        half = number - page
        if glue and 0 <= half < instance.span:
            bleed = instance.bleed_mm if instance.span == 1 else 0              # on a spread the next page lies there
            instance.elements.append(DrawnRect(id="glue", type="rect", color="#FFFFFF", opacity=1, frame_mm=Frame(
                x=half * width + (x if x else -bleed), y=-instance.bleed_mm, w=glue + bleed, h=instance.trim_mm.height + 2 * instance.bleed_mm)))
    return instance


def _kept(issue, before):
    """After payment a page changes only by what its owner changes: never because the drawing code or its layout was improved
    since. Returns a test (page, how it would be laid out now) -> whether it stays as it is. `before`: [(unit, Content)] as
    they were; what the change would do is laid out for them too, with today's code: the same result means that the change does
    not reach that page, whatever it looks like."""
    if issue.access != Issue.UNLOCKED:
        return lambda unit, instance: False
    pages = {unit.first_page: (unit, content) for unit, content in before}
    setting = []                # made only when a page asks

    def stays(unit, instance):
        if unit.first_page not in pages or not unit.instance:
            return False
        old, content = pages[unit.first_page]
        if old.instance != unit.instance:
            return False                        # other pages stand here now
        if not setting:
            setting.append(setting_for(old.issue, [(u.first_page, c) for u, c in pages.values()]))
        return instance == glued(old.issue, old.first_page, _resolved(content, setting[0], old.first_page)).model_dump(mode="json")
    return stays


def _last_state(issue):
    """[(unit, Content)] as the last version of the magazine kept them, with the magazine as it was then."""
    latest = issue.revisions.first()
    if latest is None:
        return []
    was = copy(issue)
    for name, value in latest.data["issue"].items():
        setattr(was, name, value)
    return [(Unit(issue=was, **u), Content.model_validate(u["content"])) for u in latest.data["units"]]


def _resolved(content, setting, page):
    """The page as the preview shows it. Blind text that no longer fits beside the user's own words is shown shorter."""
    instance, cut = resolve(content, setting, page), False
    for slot in [e.slot for e in instance.elements if e.type == "text" and e.sample and e.overflow]:
        def shorter(text):
            return content.model_copy(update={"placeholder": content.placeholder | {slot: text}})

        def fits(text):
            return not any(e.type == "text" and e.slot == slot and e.overflow for e in resolve(shorter(text), setting, page).elements)

        content, cut = shorter(split_to_fit(content.placeholder[slot], fits)[0]), True
    return resolve(content, setting, page) if cut else instance


def filled(issue, units):
    """Blind text in every place without words: a layout that gained a place after the magazine was made (a second column)
    shows it as empty, and so Let us write it is offered there too. The blind text already there stays. Returns whether
    a page changed. Never after payment: opening a magazine that is paid changes nothing in it."""
    if issue.access == Issue.UNLOCKED:
        return False
    filler, changed = Filler(looks.cover_words(issue.look, issue.language)), []
    ids = {p["asset_id"] for u in units for p in u.content["photos"].values()}
    known = {str(p.pk): p for p in Photo.objects.filter(pk__in=ids)}, ai_reports(issue)
    parsed = [(unit, Content.model_validate(unit.content)) for unit in units]
    setting = setting_for(issue, [(u.first_page, c) for u, c in parsed], known)       # with every chapter: the contents page lists them
    for unit, content in parsed:
        template = registry.get_template(content.template_id)
        if not bare_places(template, content, setting, filler):
            continue
        fill(template, content, setting, unit.first_page, filler)
        unit.content = content.model_dump(mode="json")
        unit.instance = glued(issue, unit.first_page, _resolved(content, setting, unit.first_page)).model_dump(mode="json")
        changed.append(unit)
    Unit.objects.bulk_update(changed, ["content", "instance"])
    return bool(changed)


def refresh(issue):
    """Resolve all pages again; the contents follow the headlines. Returns the units that look different. Once paid, only the
    pages that the change reaches (_kept)."""
    parsed = [(u, Content.model_validate(u.content)) for u in issue.units.all()]
    setting = setting_for(issue, [(u.first_page, c) for u, c in parsed])
    own = set(looks.cover_words(issue.look, issue.language).values())
    kept = _kept(issue, _last_state(issue) if issue.access == Issue.UNLOCKED else [])
    changed = []
    for unit, content in parsed:
        template = registry.get_template(content.template_id)
        bound = binding.recheck(content, template, own | {e.default_text for e in template.texts if e.default_text})
        if bound:                                   # which words may no longer match their photographs, after any change
            unit.content = content.model_dump(mode="json")
        instance = glued(issue, unit.first_page, _resolved(content, setting, unit.first_page)).model_dump(mode="json")
        differs = instance != unit.instance and not kept(unit, instance)
        if differs or bound:
            unit.instance = instance if differs else unit.instance
            changed.append(unit)
    Unit.objects.bulk_update(changed, ["instance", "content"])
    return changed


# --- versions -----------------------------------------------------------------

def current_revision(issue):
    return issue.revisions.aggregate(n=Max("number"))["n"] or 0


def _state(issue):
    return {"issue": {f: getattr(issue, f) for f in ISSUE_FIELDS},
            "units": [{"first_page": u.first_page, "span": u.span, "content": u.content, "instance": u.instance}
                      for u in issue.units.all()]}


def snapshot(issue, label, undo_to=None):
    number = current_revision(issue) + 1
    data = _state(issue)
    if undo_to is None and number > 1:
        undo_to = number - 1
    issue.save(update_fields=["updated_at"])
    issue.revisions.filter(number__lte=number - KEPT_REVISIONS).delete()
    return Revision.objects.create(issue=issue, number=number, label=label[:160], data=data, undo_to=undo_to)


def lock_issue(issue):
    """Serialise writers on databases with row locks; SQLite already locks on write."""
    return Issue.objects.select_for_update().get(pk=issue.pk)


def as_now(unit):
    """The page as it is under the lock: another tab may have changed it since it was read."""
    try:
        unit.refresh_from_db(from_queryset=Unit.objects.select_for_update())
    except Unit.DoesNotExist as exc:
        raise GoneError("The magazine was composed again in the meantime. Reload the page.") from exc
    return unit


@transaction.atomic
def undo(issue):
    issue = lock_issue(issue)
    latest = issue.revisions.first()
    target = issue.revisions.filter(number=latest.undo_to).first() if latest and latest.undo_to else None
    if target is None:
        raise EditError("There is nothing left to undo.")
    if issue.access == Issue.UNLOCKED and target.data["issue"].get("product", issue.product) != issue.product:
        raise EditError("Undo stops here: before this your magazine was in another edition, and this is the one you paid for.")
    talk = {k: v for k, v in (issue.edits or {}).items() if k in TALK}
    for name, value in target.data["issue"].items():
        setattr(issue, name, value)
    # what the owner told us in the chats is a conversation, not a state of the pages: Undo leaves it as it is
    issue.edits = {**{k: v for k, v in (issue.edits or {}).items() if k not in TALK}, **talk}
    issue.save()
    issue.units.all().delete()
    Unit.objects.bulk_create([Unit(issue=issue, **u) for u in target.data["units"]])
    return snapshot(issue, target.label, undo_to=target.undo_to or 0)


@transaction.atomic
def save_pages(issue, pages, notes, left_out=()):
    issue = lock_issue(issue)
    issue.left_out = list(left_out)
    for p in pages:
        if p.content.role == "cover":
            named(issue, p.content)
    issue.units.all().delete()
    Unit.objects.bulk_create([Unit(issue=issue, first_page=p.first_page, span=p.span, instance={},
                                   content=p.content.model_dump(mode="json")) for p in pages])
    _keep_order(issue)
    issue.page_count, issue.notes, issue.problem = sum(p.span for p in pages), notes, ""
    issue.save()
    refresh(issue)
    return snapshot(issue, "Magazine composed")


# --- spreads --------------------------------------------------------------------

def _spreads(issue):
    """[[units]]: what lies open together, between the cover and the back. Two single pages belong together like a spread."""
    units, found = list(issue.units.all()), {}
    for unit in units[1:-1]:
        found.setdefault(unit.first_page // 2, []).append(unit)
    return list(found.values())


def _number(issue, spreads):
    """Give the pages their numbers in this order. A left-hand page stays a left-hand page."""
    units, page = list(issue.units.all()), 2
    moved = [units[-1]]
    for spread in spreads:
        for unit in spread:
            unit.first_page = page
            page += unit.span
            moved.append(unit)
    units[-1].first_page = page
    Unit.objects.bulk_update(moved, ["first_page"])
    issue.page_count = page


def _role(spread):
    return spread[0].content["role"]


def _keep_order(issue):
    """After the magazine was composed again: the user's order. A spread that is new follows the one before it."""
    order = issue.edits.get("order") or {}
    if order.get("design") != issue.style_id:
        return
    ranks, last, spreads = {role: i for i, role in enumerate(order["roles"])}, -1.0, _spreads(issue)
    placed = []
    for spread in spreads:
        last = ranks[_role(spread)] if _role(spread) in ranks else last + 0.001
        placed.append((last, spread))
    _number(issue, [spread for _, spread in sorted(placed, key=lambda p: p[0])])
    issue.save(update_fields=["page_count"])


@transaction.atomic
def arrange(issue, move, before=""):
    """Move a spread in front of another one, or of the back. A spread is named by its first unit."""
    issue = lock_issue(issue)
    spreads = _spreads(issue)
    names = [str(s[0].pk) for s in spreads]
    if move not in names or before and before not in names:
        raise GoneError("The magazine has changed in the meantime. Reload the page.")
    spread = spreads[names.index(move)]
    label = f"{spread[0].first_page}–{spread[-1].last_page}"
    if move != before:
        target = spreads[names.index(before)] if before else None
        spreads.remove(spread)
        spreads.insert(spreads.index(target) if target else len(spreads), spread)
    _number(issue, spreads)
    issue.edits = state.blank(issue.edits) | {"order": {"design": issue.style_id, "roles": [_role(s) for s in spreads]}}
    issue.save(update_fields=["page_count", "edits"])
    refresh(issue)
    snapshot(issue, f"Pages {label} moved")


# --- words ----------------------------------------------------------------------

def _main_photo(content):
    """The photograph a page is about, so that its words can follow it into another design."""
    images = registry.get_template(content.template_id).images
    best = max((e for e in images if e.slot in content.photos), key=lambda e: e.weight, default=None)
    return content.photos[best.slot].asset_id if best else None


@transaction.atomic
def set_text(issue, unit, slot, value):
    """Change the words in one place. Returns the units that look different."""
    issue, unit = lock_issue(issue), as_now(unit)
    content = Content.model_validate(unit.content)
    if slot not in registry.get_template(content.template_id).text_slots - AUTOMATIC:
        raise EditError("This text cannot be changed.")
    value = tidy(value.replace("\r\n", "\n")).strip()     # bold, italic and underlined words keep their marks, nothing else
    if not plain(value).strip():
        value = ""
    if len(value) > 20000:
        raise EditError("This text is too long.")
    if slot == "masthead":
        value = " ".join(plain(value).split())
        if not value or len(value) > TITLE_LENGTH:
            raise EditError(f"The name of the magazine must have between 1 and {TITLE_LENGTH} characters.")
        _rename(issue, value)
    elif slot.startswith("caption_"):
        asset = shown_photos(unit, content).get(slot.removeprefix("caption_"))
        if asset is None:
            raise EditError("There is no photo here.")
        photo = SimpleNamespace(asset_id=asset)          # the photograph the page shows there, whose caption this is
        # An article told about the photograph stays; a few words are the caption itself, in every place and template.
        few = len(words_of(issue).get(photo.asset_id, "")) <= SHORT
        issue.edits = state.set_photo(issue.edits, photo.asset_id, caption=value, **({"text": value} if few else {}))
        issue.save(update_fields=["edits"])
        _retell(issue, unit, content)
        unit.content = content.model_dump(mode="json")
        unit.save(update_fields=["content"])
    else:
        was = content.sources.get(slot)
        on_ours = bool(value) and (was.origin in ("ours", "design", "theirs_on_ours") if was else slot not in content.edited and bool(content.texts.get(slot)))
        issue.edits, entry = state.set_text(issue.edits, issue.style_id, content.role, slot, value, _main_photo(content),
                                            content.applied.get(slot), on_ours=on_ours)
        issue.save(update_fields=["edits"])
        gone = {slot: content.texts[slot]} if not value and content.role == "cover" and content.texts.get(slot) else {}
        content = Content.model_validate(content.model_dump() | {
            "texts": content.texts | {slot: value}, "edited": sorted({*content.edited, slot}),
            "applied": content.applied | {slot: entry}, "said": [s for s in content.said if s != slot],
            "placeholder": content.placeholder | gone})     # on a cover the removed line keeps its room: nothing moves
        if value:                                   # theirs now, on these photographs
            binding.record(content, slot, "theirs_on_ours" if on_ours else "theirs")
        else:
            content.sources.pop(slot, None)
        if not value and content.role != "cover":
            content.template_id = _without(issue, content, slot)
        unit.content = content.model_dump(mode="json")
        unit.save(update_fields=["content"])
    changed = refresh(issue)
    snapshot(issue, f"Text changed on page {unit.label}")
    return changed


@transaction.atomic
def keep_text(issue, unit, slot):
    """Keep it: a text to review stays as it is for the photographs now beside it; a later change of them asks again."""
    issue = lock_issue(issue)
    unit = Unit.objects.select_for_update().get(pk=unit.pk)
    content = Content.model_validate(unit.content)
    if not binding.keep(content, slot):
        raise EditError("This text cannot be kept.")
    unit.content = content.model_dump(mode="json")
    unit.save(update_fields=["content"])
    changed = refresh(issue)
    snapshot(issue, f"Text kept on page {unit.label}")
    return [*changed, unit]


RENEWED = 1.1      # of the old text's length: the new words take its room, not more


def elsewhere(issue, unit):
    """What the photographs of the other pages show, in a line each: for the Proofreader, who looks for them in the words
    of this spread."""
    here = {p.get("asset_id") for p in (unit.content.get("photos") or {}).values()}
    others = {p.get("asset_id") for u in issue.units.exclude(pk=unit.pk) for p in (u.content.get("photos") or {}).values()} - here
    reports = ai_reports(issue)
    return [c for p in Photo.objects.filter(pk__in=others) if (c := reports.get(p.sha256, {}).get("caption"))]


def _written(issue, unit, places, photos, pictures, others):
    """These places of a spread written for its photographs and read against them: by the author of the magazine, when it has
    one, or by the Writer and the Proofreader."""
    from apps.analysis import writer

    from . import author
    if author.writes(issue):
        return author.anew(issue, unit, places, photos)
    found = writer.write_story(issue, places, pictures, others)
    return writer.mended(issue, places, found, lambda why: writer.write_story(
        issue, [p | {"note": why[p["key"]]} for p in places if p["key"] in why], pictures, others), elsewhere=elsewhere(issue, unit),
                         photos=[p.pk for p in photos])


def renew_words(issue, unit):
    """The Writer, at the Proofreader's note: our words on this spread that were written for a photograph no longer there are written
    again for the photographs now beside them, in one call. The owner's own words are never touched, nor anything while
    the magazine is being made or printed. Returns (units that look different, how many texts were written again)."""
    from apps.analysis import writer
    from apps.jobs.models import Job
    content = Content.model_validate(unit.content)
    old = {s: content.texts[s] for s, t in content.sources.items()
           if t.status == "review" and t.reason == "photo_gone" and t.origin == "ours" and content.texts.get(s) and s not in content.edited}
    if not old or issue.jobs.filter(status__in=[Job.QUEUED, Job.RUNNING]).exists():
        return [], 0
    reports = ai_reports(issue)
    photos = list(Photo.objects.filter(pk__in=[p.asset_id for p in content.photos.values()]))
    spoken = own_words({str(p.pk): p.caption for p in photos if p.caption}, issue.edits)
    pictures = [{k: v for k, v in (("owner_says", spoken.get(str(p.pk), "")), ("seen", reports.get(p.sha256, {}).get("description", ""))) if v}
                for p in photos]
    places = []
    for slot, text in old.items():
        size = len(plain(text))
        kind = f"{content.role.split('_')[-1]} {slot.replace('_', ' ')}" + (", paragraph 1 of 1" if slot.startswith("body") else "")
        angle = writer.plan_of(issue, content.role)[1]          # the Writer rewrites from the plan kept in the magazine
        places.append({"key": slot, "kind": kind, "shortest": round(size * 0.9), "longest": max(round(size * RENEWED), 12),
                       "pictures": [p for p in pictures if p], **({"angle": angle} if angle else {}),
                       **({"told": said} if (said := facts(issue.edits, content.role)) else {})})
    others = [t for u in issue.units.exclude(pk=unit.pk) for t in (u.content.get("texts") or {}).values() if t]
    try:
        with writer.budget.charged_to("Owner"):            # a photo the owner moved: written again for them
            found = _written(issue, unit, places, photos, [p for p in pictures if p], others)
    except (writer.budget.BudgetExhausted, writer.ProviderError) as exc:
        raise EditError("We couldn't update the words just now.") from exc
    with transaction.atomic():
        issue = lock_issue(issue)
        unit = Unit.objects.select_for_update().get(pk=unit.pk)
        content = Content.model_validate(unit.content)
        done = 0
        for slot, text in found.items():
            if content.texts.get(slot) != old.get(slot) or slot in content.edited:
                continue                            # changed in between: what is there now stays
            content.texts[slot] = shortened(issue, unit, slot, text) or text
            binding.record(content, slot, "ours")
            done += 1
        if not done:
            return [], 0
        unit.content = content.model_dump(mode="json")
        unit.save(update_fields=["content"])
        changed = refresh(issue)
        snapshot(issue, f"We updated {done} text{'s' if done > 1 else ''} on {'page' if unit.span == 1 else 'pages'} {unit.label}")
        return [*changed, unit], done


@transaction.atomic
def set_barcode(issue, unit, on):
    """Put the bar code on the cover, or take it off. Undo brings back what was there."""
    issue = lock_issue(issue)
    edits = dict(issue.edits or {})
    if on:
        edits.pop("barcode", None)
    else:
        edits["barcode"] = False
    issue.edits = edits
    issue.save(update_fields=["edits"])
    changed = refresh(issue)
    snapshot(issue, f"Bar code {'put back' if on else 'removed'} on page {unit.label}")
    return changed


COLOURS = {"": "Automatic", "accent": "Original", "light": "Light", "dark": "Dark"}     # Original: the look's own colour, from its template


@transaction.atomic
def set_colours(issue, choice):
    """The colours of the words on a cover that adapts them: by themselves (""), the look's colour, light or dark. Undo
    brings the earlier ones back."""
    if choice not in COLOURS:
        raise EditError("These colours are not offered.")
    issue = lock_issue(issue)
    issue.edits = {**(issue.edits or {}), "colours": choice}
    if not choice:
        issue.edits.pop("colours")
    issue.save(update_fields=["edits"])
    changed = refresh(issue)
    snapshot(issue, "Cover colours changed")
    return changed


ARRANGEMENTS = {"wedding_cover": "As in the example", "wedding_cover_right": "Lines on the right",
                "wedding_cover_low": "Title at the bottom", "wedding_cover_high": "Title under the name",
                "wedding_cover_centred": "One title, centred",
                "birthday_cover": "As in the example", "birthday_cover_low": "Big title at the bottom",
                "birthday_cover_name": "A name, by hand", "birthday_cover_side": "Big title on the left"}


def arrangements(issue, cover):
    """[{value, name, on}]: the arrangements of its look's cover this magazine may take, the one it has ticked; []
    when there is no other."""
    own, now = looks.own_covers(issue.look), cover.content.get("template_id")
    if len(own) < 2 or now not in own:
        return []
    return [{"value": t, "name": ARRANGEMENTS.get(t, registry.get_template(t).name), "on": t == now} for t in own]


def named(issue, content):
    """The cover with the name of whom it celebrates in its place for one (brief.person), unless the owner wrote there.
    Without a name its sample stands there, faded and never printed. Returns whether it was put in."""
    from .brief import person

    if "person" not in registry.get_template(content.template_id).text_slots or "person" in content.edited or content.texts.get("person"):
        return False
    if not (who := person(issue)):
        return False
    content.texts["person"] = who
    binding.record(content, "person", "ours", "issue")
    return True


@transaction.atomic
def set_arrangement(issue, unit, template_id):
    """Another arrangement of the look's cover: the same photograph and words, placed otherwise. Kept when the magazine is
    made again; Undo brings the earlier one back."""
    issue, unit = lock_issue(issue), as_now(unit)
    content = Content.model_validate(unit.content)
    if content.role != "cover" or template_id not in looks.own_covers(issue.look):
        raise EditError("This arrangement is not offered.")
    issue.edits = {**(issue.edits or {}), "arrangement": template_id}
    issue.save(update_fields=["edits"])
    content.template_id = template_id
    own = printed_cover_words(issue.look, issue.language)      # places this arrangement has and the last had not take the look's lines
    content.texts |= {slot: own[slot] for slot in registry.get_template(template_id).text_slots - AUTOMATIC
                      if slot in own and slot not in content.texts and slot not in content.edited}
    named(issue, content)
    fill(registry.get_template(template_id), content, setting_for(issue, [(unit.first_page, content)]), unit.first_page,
         Filler(looks.cover_words(issue.look, issue.language)))      # or their sample, never left bare
    unit.content = content.model_dump(mode="json")
    unit.save(update_fields=["content"])
    changed = refresh(issue)
    snapshot(issue, "Cover layout changed")
    return changed


@transaction.atomic
def caption_all(issue, on):
    """Show what was written for a photograph on the large ones too, or only where the page has a place for it.
    It was written with the story, so nothing is sent or paid. Words of the user always stand."""
    issue = lock_issue(issue)
    if on == ((issue.edits or {}).get("captions") is True):
        return []
    issue.edits = {**(issue.edits or {}), "captions": on}
    issue.save(update_fields=["edits"])
    changed = refresh(issue)
    snapshot(issue, "Captions added to the photos" if on else "Added captions taken off")
    return changed


def _without(issue, content, slot):
    """When a required text is removed, use the version of the page that was drawn without it."""
    template = registry.get_template(content.template_id)
    if slot not in template.needs:
        return template.id
    from .composer import for_look

    position = registry.position_of(for_look(registry.get_design(issue.style_id), issue.look), content.role)
    for other in map(registry.get_template, position.layouts if position else ()):
        if {e.slot for e in other.images} == set(content.photos) and not other.needs:
            return other.id
    return template.id


def _rename(issue, title):
    """The name of the magazine is the same wherever it stands."""
    issue.title = title
    issue.save(update_fields=["title"])
    for unit in issue.units.all():
        if "masthead" in unit.content["texts"]:
            unit.content["texts"]["masthead"] = title
            unit.save(update_fields=["content"])


def shown_photos(unit, content):
    """slot -> asset id of the photographs as the page shows them: on a contents page those under its big numbers are the
    chapters' own (resolver._numbered), not the ones kept in its content. A caption belongs to the photograph shown."""
    shown = {s: p.asset_id for s, p in content.photos.items()}
    for e in (unit.instance or {}).get("elements", []):
        if e.get("type") == "image" and e.get("slot") in shown and e.get("asset_id"):
            shown[e["slot"]] = e["asset_id"]
    return shown


def about_text(issue, unit, slot):
    """(kind, room in characters, saved descriptions of the photographs on the page, the user's own words about them),
    for a rewrite."""
    content = Content.model_validate(unit.content)
    element = next((e for e in registry.get_template(content.template_id).texts if e.slot == slot), None)
    if element is None or slot in AUTOMATIC:
        raise EditError("This text cannot be changed.")
    names = [slot.removeprefix("caption_")] if slot.startswith("caption_") else list(content.photos)
    shown = shown_photos(unit, content)
    photos = Photo.objects.filter(pk__in=[shown[n] for n in names if n in shown])
    reports = ai_reports(issue)
    spoken = own_words({str(p.pk): p.caption for p in photos if p.caption}, issue.edits)
    return ("photo caption" if slot.startswith("caption_") else slot.replace("_", " "), element.capacity or 200,
            [reports[p.sha256]["description"] for p in photos if p.sha256 in reports],
            [*(spoken[str(p.pk)] for p in photos if str(p.pk) in spoken), *facts(issue.edits, content.role)])


def blind_place(issue, unit, slot):
    """For a place that still shows blind text: (its characters, its paragraphs, how words compare with it, the words cut to it)."""
    content = Content.model_validate(unit.content)
    text = content.placeholder.get(slot, "")
    if not text or content.texts.get(slot) or slot in content.edited:
        return None
    if any(h.startswith(text) for h in get_language(issue.language).hints.values()):
        return None                     # a magazine from before the blind text: its short hint says nothing about the room
    about = content, setting_for(issue, [(unit.first_page, content)]), unit.first_page, slot
    return len(text), text.count("\n") + 1, lambda words: against_blind(*about, words), lambda words: no_more_than_blind(*about, words)


def from_the_author(issue, unit, slot, value, room):
    """Other words for one text of ours, in a magazine that has one author: with its photographs in sight and read against them.
    None when it is not for them: another magazine, the owner's own words, an article in parts. Raises as author.anew."""
    from . import author
    content = Content.model_validate(unit.content)
    source, blind = content.sources.get(slot), content.placeholder.get(slot, "")
    if not author.writes(issue) or content.role == "cover" or "## " in (value or blind) or slot in content.edited or value and (value != content.texts.get(slot) or source is None or source.origin != "ours"):
        return None
    shown, caption = shown_photos(unit, content), slot.startswith("caption_")
    names = [slot.removeprefix("caption_")] if caption else list(content.photos)
    photos = list(Photo.objects.filter(pk__in=[shown[n] for n in names if n in shown]))
    size = len(plain(value)) or len(blind) or round(room * 0.6)
    kind = "caption" if caption else f"{content.role.split('_')[-1]} {slot.replace('_', ' ')}" + (", paragraph 1 of 1" if slot.startswith("body") else "")
    place = {"key": slot, "kind": kind, "shortest": round(size * 0.85), "longest": max(round(size * 1.05), 12), **({"now": value} if value else {}),
             **({"told": said} if (said := facts(issue.edits, content.role)) else {})}
    return author.anew(issue, unit, [place], photos, instead=bool(value)).get(slot)


def shortened(issue, unit, slot, value):
    """The user's text cut at the last sentence, or else word, that fits. Only when asked for; nothing is saved."""
    content = Content.model_validate(unit.content)
    setting = setting_for(issue, [(unit.first_page, content)])
    if slot.startswith("caption_"):
        content.texts.pop(slot, None)

    def fits(text):
        trial = content.model_copy(update={"texts": content.texts | {slot: text}})
        return not any(getattr(d, "overflow", False) and getattr(d, "slot", "") == slot
                       for d in resolve(trial, setting, unit.first_page).elements)

    return value if fits(value) else split_to_fit(value, fits)[0]


@transaction.atomic
def set_words(issue, unit, slot, value):
    """Change the caption of a photograph. Returns the units that look different."""
    content = Content.model_validate(unit.content)
    if slot not in content.photos:
        raise EditError("There is no photo here.")
    if f"caption_{slot}" not in registry.get_template(content.template_id).text_slots:
        raise EditError("The photo on the cover has no caption.")
    if len(value.strip()) > SHORT:
        raise EditError(f"A caption has at most {SHORT} characters.")
    return set_text(issue, unit, f"caption_{slot}", value)


def _retell(issue, unit, content):
    """Place the words of the photographs on this page again. Returns the photographs whose words found no place."""
    template, setting = registry.get_template(content.template_id), setting_for(issue, [(unit.first_page, content)])
    silent = say(template, content, setting, unit.first_page, words_of(issue))
    fill(template, content, setting, unit.first_page, Filler(looks.cover_words(issue.look, issue.language)))      # what stands there stays
    return silent


def ready_pdfs(issues):
    """{magazine id: its print file as it is now}, of those whose file was made already."""
    ids = {i.pk for i in issues}
    if not ids:
        return {}
    now = dict(Revision.objects.filter(issue__in=ids).order_by().values_list("issue").annotate(n=Max("number")))
    found = {}
    for made in Export.objects.filter(issue__in=ids).defer("report"):
        if made.revision == (now.get(made.issue_id) or 0):
            found.setdefault(made.issue_id, made)
    return {pk: made for pk, made in found.items() if (settings.OUTPUT_DIR / made.filename).exists()}


def ready_pdf(issue):
    """The print file of the magazine as it is now, if it was made already."""
    return ready_pdfs([issue]).get(issue.pk)


def words_of(issue):
    """photo id -> what the user wrote for it."""
    return own_words({str(p.pk): p.caption for p in issue_photos(issue) if p.caption}, issue.edits)


# --- photographs on the pages ------------------------------------------------------

def _placement(issue, asset_id):
    return framed(asset_id, issue.edits.get("photos", {}).get(asset_id, {}))


@transaction.atomic
def replace_photo(issue, unit, slot, photo):
    """Put another photograph of this magazine into a place. If it already stands elsewhere, the two change places."""
    issue, unit = lock_issue(issue), as_now(unit)
    content = Content.model_validate(unit.content)
    old = content.photos.get(slot)
    if old is None:
        raise EditError("There is no photo here.")
    new = str(photo.pk)
    if new == old.asset_id:
        return []
    if photo.sha256 not in admit(issue, [photo.sha256]):
        raise EditError(limit_message(issue))
    for other in issue.units.all():
        moved = Content.model_validate(other.content)
        for name, placed in moved.photos.items():
            if placed.asset_id == new:
                moved.photos[name] = _placement(issue, old.asset_id)
                issue.edits = state.pin(issue.edits, issue.style_id, moved.role, name, old.asset_id)
                if other.pk == unit.pk:
                    content = moved
                else:
                    _retell(issue, other, moved)
                    other.content = moved.model_dump(mode="json")
                    other.save(update_fields=["content"])
    content.photos[slot] = _placement(issue, new)
    also_use(issue, photo)
    issue.edits = state.pin(issue.edits, issue.style_id, content.role, slot, new)
    issue.save(update_fields=["edits"])
    _retell(issue, unit, content)
    unit.content = content.model_dump(mode="json")
    unit.save(update_fields=["content"])
    changed = refresh(issue)
    snapshot(issue, f"Photo replaced on page {unit.label}")
    return changed


@transaction.atomic
def set_crop(issue, unit, slot, x, y, zoom, turn=0, mirror=False):
    """Move, enlarge, turn or mirror a photograph inside its frame. The frame itself never changes. `x` None: back to the
    place we chose for it, unturned."""
    issue, unit = lock_issue(issue), as_now(unit)
    content = Content.model_validate(unit.content)
    old = content.photos.get(slot)
    if old is None:
        raise EditError("There is no photo here.")
    crop = None if x is None else {"x": x, "y": y}
    if crop is None:
        zoom, turn, mirror = 1, 0, False
    try:
        content.photos[slot] = PhotoPlacement(asset_id=old.asset_id, crop=crop, zoom=zoom, turn=turn, mirror=mirror)
    except ValidationError as exc:
        raise EditError("This position is not possible.") from exc
    issue.edits = state.set_photo(issue.edits, old.asset_id, crop=crop, zoom=zoom if crop else None,
                                  turn=turn or None, mirror=mirror or None)
    issue.save(update_fields=["edits"])
    unit.content = content.model_dump(mode="json")
    unit.save(update_fields=["content"])
    changed = refresh(issue)
    snapshot(issue, f"Photo moved on page {unit.label}")
    return changed


def sharpness_of(drawn, asset):
    """(effective PPI at the printed size, '', 'warning' or 'serious')."""
    ppi = effective_ppi(*oriented(asset.width, asset.height, drawn.turn), drawn.frame_mm, (drawn.crop.x, drawn.crop.y), drawn.zoom, drawn.fit)
    return round(ppi), "serious" if ppi < settings.PPI_SERIOUS else "warning" if ppi < settings.PPI_TARGET else ""


# --- checks and previews ------------------------------------------------------

def check_issue(issue, units=None):
    units = list(issue.units.all()) if units is None else units
    instances = [Instance.model_validate(u.instance) for u in units]
    assets = load_assets(e.asset_id for i in instances for e in i.elements if e.type == "image")
    found = [f for u, i in zip(units, instances) for f in check(i, assets, u.first_page)]
    return found + check_sequence([(u.first_page, u.span, i.kind) for u, i in zip(units, instances)], issue.page_count)


# A browser asks for both pages of a spread, large and small, at the same moment: the first one draws them, the others wait.
_drawing = [threading.Lock() for _ in range(32)]


def pictured(units):
    """The assets of every photograph on these pages, for `previews` of one after the other."""
    return load_assets(e.get("asset_id") for u in units for e in u.instance["elements"] if e["type"] == "image")


def previews(unit, draw=True, assets=None):
    """(key, [image path per page]), drawn by the same renderer as the print file and cached. Without `draw` they are drawn
    when the browser asks for them. `assets`: those of several pages, from `pictured`."""
    instance = Instance.model_validate(unit.instance)
    mine = {e.asset_id for e in instance.elements if e.type == "image" and e.asset_id}
    assets = load_assets(mine) if assets is None else {i: assets[i] for i in mine if i in assets}
    stamp = json.dumps(unit.instance, sort_keys=True) + "".join(sorted(a.sha256 for a in assets.values())) + RENDERER_VERSION + drawings(instance)
    key = hashlib.sha256(stamp.encode()).hexdigest()[:24]
    paths = [settings.WORKING_DIR / "previews" / key[:2] / f"{key}_{i}.jpg" for i in range(instance.span)]
    if draw and not all(p.exists() for p in paths):
        with _drawing[int(key[:8], 16) % len(_drawing)]:
            if not all(p.exists() for p in paths):
                pdf = render_bytes([instance], LibrarySource("proxy"), assets)
                for i, path in enumerate(paths):
                    buffer = io.BytesIO()
                    rasterise(pdf, i, PREVIEW_DPI).save(buffer, "JPEG", quality=86)
                    write_atomic(path, buffer.getvalue())
    return key, paths


CHOICE_DPI = 36             # a cover in the list of its colours and layouts: as small as a page in the list of spreads


def cover_choice(issue, unit, kind, value):
    """The path of this cover, small, as it would be with these line colours ("colours") or this layout ("layout"):
    drawn by the same renderer as its pages and kept. None for what is not offered."""
    content = Content.model_validate(unit.content)
    if content.role != "cover":
        return None
    setting = setting_for(issue, [(unit.first_page, content)])
    if kind == "colours" and value in COLOURS:
        setting = replace(setting, colours=value)
    elif kind == "layout" and value in looks.own_covers(issue.look):
        content.template_id = value
        own = printed_cover_words(issue.look, issue.language)
        content.texts = {s: own[s] for s in registry.get_template(value).text_slots if own.get(s) and s not in content.edited} | content.texts
        named(issue, content)
    else:
        return None
    instance = glued(issue, unit.first_page, _resolved(content, setting, unit.first_page))
    assets = load_assets(e.asset_id for e in instance.elements if e.type == "image")
    stamp = instance.model_dump_json() + "".join(sorted(a.sha256 for a in assets.values())) + RENDERER_VERSION + drawings(instance)
    path = settings.WORKING_DIR / "previews" / "choices" / f"{hashlib.sha256(stamp.encode()).hexdigest()[:24]}.jpg"
    if not path.exists():
        buffer = io.BytesIO()
        rasterise(render_bytes([instance], LibrarySource("proxy"), assets), 0, CHOICE_DPI).save(buffer, "JPEG", quality=82)
        write_atomic(path, buffer.getvalue())
    return path


def small(path):
    """The same page, small, for the list of spreads."""
    target = path.with_name(f"{path.stem}_small.jpg")
    if not target.exists():
        with Image.open(path) as page:
            page.thumbnail((200, 400), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            page.save(buffer, "JPEG", quality=80)
        write_atomic(target, buffer.getvalue())
    return target


def above(unit, slot, half):
    """PNG of what is printed over a photograph, on nothing: it stays in sight while the photograph moves beneath it."""
    instance = Instance.model_validate(unit.instance)
    at = next((i for i, e in enumerate(instance.elements) if e.type == "image" and e.slot == slot), None)
    if at is None or half >= instance.span:
        return None
    instance = instance.model_copy(update={"elements": instance.elements[at + 1:]})
    assets = load_assets(e.asset_id for e in instance.elements if e.type == "image")
    buffer = io.BytesIO()
    rasterise(render_bytes([instance], LibrarySource("proxy"), assets, paper=False), half, PREVIEW_DPI, paper=False).save(buffer, "PNG")
    return buffer.getvalue()


# --- Cover > Write my cover lines ----------------------------------------------

# Every line of the cover is written, each to the room of the one there; the name, its number and its date stay.
NOT_WRITTEN_ON_COVER = {"masthead", "person", "number", "issue_label", "date_label"}
KEPT_SOME = "We kept a few lines as they were, so the cover stays in shape."
KEPT_ALL = "We kept the cover lines as they were, so the cover stays in shape."


def cover_places(issue, content):
    """{slot: the line there now} that Write the cover may change: every line but those the user wrote."""
    template = registry.get_template(content.template_id)
    ours = (issue.edits or {}).get("cover_lines", {})
    return {slot: content.texts.get(slot) or content.placeholder.get(slot, "")
            for slot in template.text_slots - AUTOMATIC - NOT_WRITTEN_ON_COVER
            if slot not in content.edited or content.texts.get(slot) == ours.get(slot)}


def cover_of(issue):
    return next((u for u in issue.units.order_by("first_page") if u.content.get("role") == "cover"), None)


def cover_lines_to_write(issue, content):
    """{slot: the look's own line}, for a cover in a language these are not in: the room is the design's, drawn for them."""
    lines = cover_places(issue, content)
    lines |= {slot: line for slot, line in looks.cover_words(issue.look).items() if line and slot in lines}
    return {slot: line for slot, line in lines.items() if line}


def save_cover_lines(issue, unit, found, label=None):
    """Keep these lines of the cover, ours. Returns the units that look different. Without `label`, as write_cover_lines."""
    with transaction.atomic():
        issue = lock_issue(issue)
        unit = Unit.objects.select_for_update().get(pk=unit.pk)
        content = Content.model_validate(unit.content)
        for slot, text in found.items():
            issue.edits, entry = state.set_text(issue.edits, issue.style_id, content.role, slot, text, _main_photo(content),
                                                content.applied.get(slot))
            content = Content.model_validate(content.model_dump() | {
                "texts": content.texts | {slot: text}, "edited": sorted({*content.edited, slot}),
                "applied": content.applied | {slot: entry}, "said": [s for s in content.said if s != slot]})
        for slot in found:                          # ours, about the whole magazine: no photograph of it decides
            binding.record(content, slot, "ours", "issue")
        issue.edits["cover_lines"] = {**issue.edits.get("cover_lines", {}), **found}
        issue.save(update_fields=["edits"])
        unit.content = content.model_dump(mode="json")
        unit.save(update_fields=["content"])
        changed = refresh(issue)
        if label:
            snapshot(issue, label)
        elif last := issue.revisions.order_by("-number").first():
            last.data = _state(issue)
            last.save(update_fields=["data"])
    return changed


def write_cover_lines(issue, unit, label="Cover lines written"):
    """Edit > Write the cover: every line of it, from the photos, the customer's answers and what the magazine holds (the titles
    of its chapters, which its small lines announce). A line that does not take the room of the one there stays as it was.
    Without `label` (a magazine just made, in a language the look's lines are not in) it is part of the magazine as composed:
    no step of its own to undo. Returns (the units that look different, a note for the user or "")."""
    from apps.analysis import writer

    from . import story

    content = Content.model_validate(unit.content)
    if content.role != "cover":
        raise EditError("This is not the cover.")
    lines = cover_lines_to_write(issue, content) if label is None else {slot: line for slot, line in cover_places(issue, content).items() if line}
    if not lines:
        return [], KEPT_ALL
    photos = list(issue_photos(issue))
    pics = pics_from(photos, ai_reports(issue))
    spoken = own_words({str(p.pk): p.caption for p in photos if p.caption}, issue.edits)
    setting = setting_for(issue, [(u.first_page, Content.model_validate(u.content)) for u in issue.units.all()])
    try:
        chapters = [t for u in issue.units.exclude(pk=unit.pk).order_by("first_page") if (t := u.content.get("texts", {}).get("headline"))]
        found = story.cover_lines(issue, content, setting, unit.first_page, pics, spoken, lines, chapters, any_room=label is None)
    except (writer.budget.BudgetExhausted, writer.ProviderError) as exc:
        raise EditError("We can't write just now. Please try again later.") from exc
    if not found:
        return [], KEPT_ALL
    changed = save_cover_lines(issue, unit, found, label)
    return changed, "" if len(found) == len(lines) else KEPT_SOME


# --- another layout for a spread ---------------------------------------------------------------------------------------

FIXED_ROLES = ("cover", "plate", "letter", "back")     # their own pages: the cover has its arrangements, the contents is ours


TOLD_ROOM = 2    # characters of room for each character told in a spread's chat
AKIN = 2     # another layout is offered for a spread when it holds between half and twice its words


def text_room(template):
    """The characters of words we write on a page: its titles, standfirsts and running text, not its captions, its automatic
    lines (running heads, folios) or the places only the owner fills."""
    return sum(e.capacity or 0 for e in template.texts
               if not e.own_only and not e.slot.startswith(("caption_", "running", "folio")))


def layouts_for(issue, unit):
    """[{value, name, on}]: the look's own pages this spread may take instead of its own, all for as many photographs and
    about as many words (AKIN), the one it has ticked; [] where there is no other (the cover, the contents, a look without pages of its own)."""
    content = Content.model_validate(unit.content)
    now = registry.get_template(content.template_id)
    own = looks.own_layouts(issue.look)
    base = now.id.removesuffix("_v")
    if content.role in FIXED_ROLES or base not in own:
        return []
    # what the owner told us in its chat makes room for more words: a page that holds more, up to TOLD_ROOM characters
    # of words for each one told
    told = sum(len(f) for f in facts(issue.edits, content.role))
    words = text_room(now)
    # only pages with about as many words as this one: the words were sized once by what the photographs and the notes
    # can tell, so another page arranges them anew instead of asking for a story the material does not hold
    same = [i for i in own if not i.endswith("_v") and (t := registry.get_template(i)).kind == now.kind
            and t.span == now.span and t.photo_slots == now.photo_slots
            and (i == base or words / AKIN <= text_room(t) <= words * AKIN + told * TOLD_ROOM)]
    if len(same) < 2:
        return []
    return [{"value": i, "name": registry.get_template(i).name.split(": ", 1)[-1].capitalize(), "on": i == base} for i in same]


def _relaid(issue, unit, template_id):
    """This spread's content in another layout, not saved: its photographs in the new places in the order of their weight
    (the largest stays the largest), framed as they were; the words of every place both layouts have; the words of the
    photographs placed again, blind text where a new place takes words (written next, write_new_places), and the words
    we wrote shortened where the new place is smaller. The owner's own words stay as they are: what no longer fits is shown."""
    content = Content.model_validate(unit.content)
    old, new = registry.get_template(content.template_id), registry.get_template(template_id)
    by_weight = lambda t: sorted(t.images, key=lambda e: -(e.weight or 1))
    photos = {n.slot: content.photos[o.slot] for o, n in zip(by_weight(old), by_weight(new)) if o.slot in content.photos}
    slots = new.text_slots
    keep = lambda s: s in slots and not s.startswith("caption_")
    # the words of a place the new layout lacks are kept aside, and those kept from before come back where it has the place
    gone = {s: Stashed(text=v, edited=s in content.edited, source=content.sources.get(s)) for s, v in content.texts.items()
            if v and not keep(s) and not s.startswith("caption_") and s not in AUTOMATIC and s not in content.said}
    back = {s: v for s, v in content.stashed.items() if keep(s) and not content.texts.get(s)}
    relaid = content.model_copy(update={
        "template_id": new.id, "photos": photos, "art": {},
        "texts": {**{s: v for s, v in content.texts.items() if keep(s)}, **{s: v.text for s, v in back.items()}},
        "edited": [s for s in content.edited if keep(s)] + [s for s, v in back.items() if v.edited],
        "applied": {s: v for s, v in content.applied.items() if keep(s)},
        "said": [], "placeholder": {}, "bare": [],
        "sources": {**{s: v for s, v in content.sources.items() if keep(s)}, **{s: v.source for s, v in back.items() if v.source}},
        "stashed": {**{s: v for s, v in content.stashed.items() if s not in back}, **gone}}, deep=True)
    _retell(issue, unit, relaid)
    setting = setting_for(issue, [(unit.first_page, relaid)])
    drawn = resolve(relaid, setting, unit.first_page)
    for d in drawn.elements:                   # ours, too long for the smaller place: cut at a sentence, else a word
        if d.type == "text" and d.overflow and d.slot in relaid.texts and d.slot not in relaid.edited and d.slot not in relaid.said:
            trial = SimpleNamespace(content=relaid.model_dump(mode="json"), first_page=unit.first_page)
            relaid.texts[d.slot] = shortened(issue, trial, d.slot, relaid.texts[d.slot])
    return relaid


def to_write(content):
    """The places of this page where blind text stands and our words are to be written."""
    template = registry.get_template(content.template_id)
    return [e.slot for e in template.texts if e.slot in content.placeholder and e.slot not in content.edited
            and not e.slot.startswith("caption_") and e.slot not in AUTOMATIC]


@transaction.atomic
def set_layout(issue, unit, template_id, record=True):
    """Another of the look's pages for this spread, chosen by the owner: kept when the magazine is made again (the Layout
    Designer's rhythm gives way to it), Undo brings the earlier one back. Returns (units that look different, how many
    places are to be written for it)."""
    issue = lock_issue(issue)
    unit = Unit.objects.select_for_update().get(pk=unit.pk)
    if template_id not in {c["value"] for c in layouts_for(issue, unit)}:
        raise EditError("This layout is not offered for these pages.")
    content = _relaid(issue, unit, template_id)
    others = [SimpleNamespace(content=Content.model_validate(u.content)) for u in issue.units.exclude(pk=unit.pk)]
    page = SimpleNamespace(content=content)
    looks.dress_accessories([*others, page], issue.look)        # a new accessory, never one the magazine shows already
    unit.content = page.content.model_dump(mode="json")
    unit.save(update_fields=["content"])
    issue.edits = {**(issue.edits or {}), "layouts": {**(issue.edits or {}).get("layouts", {}), content.role: template_id}}
    issue.save(update_fields=["edits"])
    changed = refresh(issue)
    if record:                                  # else recorded once its new places are written too (views.layout)
        snapshot(issue, layout_label(unit))
    return changed, len(to_write(page.content))


def layout_label(unit):
    return f"Layout changed on {'page' if unit.span == 1 else 'pages'} {unit.label}"


def layout_choice(issue, unit, template_id):
    """The path of this spread, small, in another of the look's pages: drawn by the same renderer and kept. None for what is
    not offered."""
    if template_id not in {c["value"] for c in layouts_for(issue, unit)}:
        return None
    content = _relaid(issue, unit, template_id)
    others = [SimpleNamespace(content=Content.model_validate(u.content)) for u in issue.units.exclude(pk=unit.pk)]
    looks.dress_accessories([*others, SimpleNamespace(content=content)], issue.look)
    setting = setting_for(issue, [(unit.first_page, content)])
    instance = glued(issue, unit.first_page, _resolved(content, setting, unit.first_page))
    assets = load_assets(e.asset_id for e in instance.elements if e.type == "image")
    stamp = instance.model_dump_json() + "".join(sorted(a.sha256 for a in assets.values())) + RENDERER_VERSION + drawings(instance)
    path = settings.WORKING_DIR / "previews" / "choices" / f"{hashlib.sha256(stamp.encode()).hexdigest()[:24]}.jpg"
    if not path.exists():
        pdf = render_bytes([instance], LibrarySource("proxy"), assets)
        sides = [rasterise(pdf, side, CHOICE_DPI).convert("RGB") for side in range(unit.span)]
        whole = Image.new("RGB", (sum(s.width for s in sides), max(s.height for s in sides)), "white")
        for i, side in enumerate(sides):
            whole.paste(side, (sum(s.width for s in sides[:i]), 0))
        buffer = io.BytesIO()
        whole.save(buffer, "JPEG", quality=82)
        write_atomic(path, buffer.getvalue())
    return path


def write_new_places(issue, unit, label=""):
    """The Writer, after the owner chose another layout: the places of this spread that take words and hold only blind text
    are written for its photographs, in one call, from the plan kept in the magazine. Never the owner's words, nothing while
    the magazine is being made. Returns (units that look different, how many texts were written)."""
    from apps.analysis import writer
    from apps.jobs.models import Job
    content = Content.model_validate(unit.content)
    slots = to_write(content)
    if not slots or issue.jobs.filter(status__in=[Job.QUEUED, Job.RUNNING]).exists():
        return [], 0
    template = registry.get_template(content.template_id)
    reports = ai_reports(issue)
    photos = list(Photo.objects.filter(pk__in=[p.asset_id for p in content.photos.values()]))
    spoken = own_words({str(p.pk): p.caption for p in photos if p.caption}, issue.edits)
    pictures = [p for p in ({k: v for k, v in (("owner_says", spoken.get(str(p.pk), "")), ("seen", reports.get(p.sha256, {}).get("description", ""))) if v}
                            for p in photos) if p]
    angle = writer.plan_of(issue, content.role)[1]
    places = []
    for slot in slots:
        room = (template.element(slot).capacity if template.element(slot) else 0) or 200
        kind = f"{content.role.split('_')[-1]} {slot.replace('_', ' ')}" + (", paragraph 1 of 1" if slot.startswith("body") else "")
        places.append({"key": slot, "kind": kind, "shortest": round(room * 0.6), "longest": round(room * 0.9), "pictures": pictures,
                       **({"angle": angle} if angle else {}), **({"told": said} if (said := facts(issue.edits, content.role)) else {})})
    others = [t for u in issue.units.exclude(pk=unit.pk) for t in (u.content.get("texts") or {}).values() if t]
    try:
        with writer.budget.charged_to("Owner"):             # a layout the owner chose: written for them
            found = _written(issue, unit, places, photos, pictures, others)
    except (writer.budget.BudgetExhausted, writer.ProviderError) as exc:
        raise EditError("We couldn't write the words just now.") from exc
    with transaction.atomic():
        issue = lock_issue(issue)
        unit = Unit.objects.select_for_update().get(pk=unit.pk)
        content = Content.model_validate(unit.content)
        done = 0
        titles = {s: found.pop(s) for s in list(found) if re.fullmatch(r"tip_title(_\d+)?", s)}
        for slot, text in found.items():
            if slot not in to_write(content):
                continue                                    # written or changed in between: what is there now stays
            content.texts[slot] = shortened(issue, unit, slot, text) or text
            content.placeholder.pop(slot, None)
            binding.record(content, slot, "ours")
            done += 1
        # a badge with words never stands without its title: the one written when it fits, or a shorter one, or one from its words
        from . import story
        setting = setting_for(issue, [(unit.first_page, content)])
        for slot in story.badge_titles(content, setting, unit.first_page, issue.style_id, issue.language,
                                       {s: t for s, t in titles.items() if s in to_write(content) or not content.texts.get(s)}):
            if content.texts.get(slot):
                binding.record(content, slot, "ours")
            done += 1
        if not done:
            return [], 0
        unit.content = content.model_dump(mode="json")
        unit.save(update_fields=["content"])
        changed = refresh(issue)
        snapshot(issue, label or f"We wrote {done} text{'s' if done > 1 else ''} on {'page' if unit.span == 1 else 'pages'} {unit.label}")
        return [*changed, unit], done
