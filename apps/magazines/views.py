import json
from functools import cache, lru_cache, wraps
from itertools import zip_longest
import re
import uuid

from django.conf import settings
from django.contrib import messages
from django.db.models import OuterRef, Subquery
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.access import budget, limits
from apps.access.assets import version
from apps.access.owners import get_issue, is_local, own_issues, session_token
from apps.analysis import writer
from apps.analysis.photos import document
from apps.analysis.providers import enabled
from apps.jobs.models import Job
from apps.jobs.runner import enqueue
from apps.layouts import registry
from apps.layouts.constraints import ERROR
from apps.layouts.resolver import empty_place
from apps.layouts.schema import Content, Instance
from apps.library.expiry import delete_magazine
from apps.library.importer import derived_path, working_copy
from apps.library.uploads import UploadError, receive, receive_original
from apps.library.watcher import loose_photos
from apps.marketing.sources import of as came_from
from apps.rendering.images import load_assets, oriented
from apps.rendering.text import clean, font_files, missing_glyphs, placed, plain

from . import brief, chat, copy_editor, problems, services, sharing
from .collections import collections, everyone, find, someone, startable
from .composer import fewest_photos, left_out_words, look_fewest
from . import looks
from .sources import local_folders
from .models import TITLE_LENGTH, Export, Issue, Unit
from .languages import get_language, languages
from .products import catalogue, choice, get_product, may_print, photo_limit, product_ids, too_many
from .sources import sources

LABELS = {"masthead": "Magazine name", "person": "Name", "person_note": "Line under the name", "headline": "Title", "subtitle": "Subtitle", "subtitle_more": "Subtitle, second line", "standfirst": "Introduction",
          "body": "Text", "kicker": "Section name", "quote": "Quotation", "attribution": "Source of the quotation",
          "issue_label": "Edition", "date_label": "Date", "teaser_one": "Cover line", "teaser_two": "Cover line",
          "teaser_three": "Cover line", "teaser_four": "Cover line", "teaser_five": "Cover line", "number": "Big number",
          "teaser_one_note": "Line under the cover line", "teaser_two_note": "Line under the cover line", "teaser_three_note": "Line under the cover line",
          "teaser_four_note": "Line under the cover line", "teaser_five_note": "Line under the cover line",
          "contents_title": "Contents title", "line": "Closing line", "tip": "Tip", "tip_title": "Tip title",
          "glance": "The day at a glance", "glance_title": "List title"}
DECOR = {"mark"}        # drawn words that are part of the design, such as large quotation marks: not a place to write in


def _designs():
    """[(design, names of its example pictures)]"""
    return [(d, [p.name for p in registry.examples(d.id)])
            for d in sorted(registry.designs().values(), key=lambda d: (d.order, d.name))]


def _covers():
    """The three groups, every page in them once with the template it is made for, then the pages of the other groups
    that also belong here ("also"), so that no shelf stands half empty."""
    designs = {d.id: d for d, examples in _designs() if examples}
    groups = collections()
    pages = {page["slug"]: page for group in groups for page in group["pages"]}
    return [(group, [(page, designs[page["design"]]) for page in group["pages"] + [pages[s] for s in group.get("also", [])]
                     if page["design"] in designs])
            for group in groups]


def _mixed(covers):
    """Every cover once for the carousel of a phone: those that can be begun first, then one of each group in turn."""
    rows = [[c for c in row if c[0].get("open")] + [c for c in row if not c[0].get("open")] for _, row in covers]
    turns = [c for turn in zip_longest(*rows) for c in turn if c]
    return list({page["slug"]: (page, design) for page, design in sorted(turns, key=lambda c: not c[0].get("open"))}.values())


def _shelves(covers, boards=3, places=3):
    """The covers of one group spread evenly over the shelves, up to three on each. None: an empty place."""
    covers = covers[:boards * places]
    counts = [len(covers) // boards + (b < len(covers) % boards) for b in range(boards)]
    rows, at = [], 0
    for count in counts:
        mine = covers[at:at + count]
        at += count
        if places == 3 and count == 2:
            mine = [mine[0], None, mine[1]]         # two stand at the ends, one alone in the middle
        elif places == 3 and count == 1:
            mine = [None, mine[0], None]
        rows.append(mine + [None] * (places - len(mine)))
    return rows


def example(request, design, name):
    """A page of the finished example magazine that every template brings along; ?look= the one a look has of its own."""
    look = request.GET.get("look", "")
    path = next((p for p in [*registry.examples(design, look), *registry.more_examples(look).values()] if p.name == name), None)
    if path is None:
        raise Http404
    return FileResponse(open(path, "rb"), content_type="image/jpeg")


# --- first page and creation -------------------------------------------------------

def _cards(pairs):
    """[(magazine or None, folder)] as rows of My Magazines: what each needs is asked for once, for all of them."""
    ids = [issue.pk for issue, _ in pairs if issue]
    jobs, covers = {}, {}
    for job in Job.objects.filter(issue__in=ids, kind="build", status__in=[Job.QUEUED, Job.RUNNING]):
        jobs.setdefault(job.issue_id, job)
    first = Unit.objects.filter(issue=OuterRef("issue")).order_by("first_page").values("pk")[:1]
    for unit in Unit.objects.filter(issue__in=ids, pk=Subquery(first)):
        covers[unit.issue_id] = unit
    assets, rows = services.pictured(covers.values()), []
    for issue, folder in pairs:
        row = {"folder": folder, "issue": issue}
        if issue:
            row["job"] = jobs.get(issue.pk)
            if cover := covers.get(issue.pk):
                row["cover"], row["key"] = cover, services.previews(cover, draw=False, assets=assets)[0]
        rows.append(row)
    return rows


def own_cards(request):
    """(the magazines made in the browser, those from folders on this computer), as My Magazines shows them"""
    mine = [(issue, "") for issue in own_issues(request)]
    rows = _cards(mine + (local_folders() if is_local(request) else []))
    return rows[:len(mine)], rows[len(mine):]


def _reviews(local):
    """config/reviews.json. Samples only show how the section looks: nobody but the owner of this computer sees them."""
    return [r for r in json.loads((settings.BASE_DIR / "config" / "reviews.json").read_text("utf-8")) if local or not r.get("sample")]


def _cover_turns(design_id, slug):
    """A cover the first page shows with other photographs in turn, static/covers/<design>/more/<look>.json: each
    cover whole, its photograph alone, its name alone and where its letters end, and the words that stay over them
    all; [] when it has none."""
    folder = settings.BASE_DIR / "static" / "covers" / design_id / "more"
    if not (folder / f"{slug}.json").exists():
        return []
    url = lambda name: static(f"covers/{design_id}/more/{name}")
    return [t | {key: url(t[key]) for key in ("image", "photo", "words", "named")} for t in json.loads((folder / f"{slug}.json").read_text("utf-8"))]


def _deck(row):
    """The covers of one group as the first page's carousel takes them: [design, look, name, example pages, turns, whether it is still to come]."""
    from .templatetags.examples import own_pages
    return [[design.id, page["slug"], page["name"], own_pages(design.id, page["slug"]), _cover_turns(design.id, page["slug"]), not page.get("open")] for page, design in row]


HERO = ("wedding", "birthday", "new-baby")    # the covers of the first page's carousel, each with its three photographs


def _hero(covers):
    """[(page, design)] of the looks in HERO, in that order, as the groups hold them."""
    found = {page["slug"]: (page, design) for _, row in covers for page, design in row}
    return [found[slug] for slug in HERO if slug in found]


def home(request):
    # worked out when the template asks for them, once: not at all while the parts of the page that show them are kept
    covers, designs = cache(_covers), cache(_designs)
    local = is_local(request)
    uploaded, folders = ([], []) if request.user.is_authenticated else own_cards(request)      # with an account they are there
    return render(request, "home.html", {
        "rows": uploaded + folders, "uploaded": uploaded, "local": local, "folder_root": settings.IMPORT_ROOT,
        "loose": loose_photos() if local else 0, "designs": designs, "keep_for": settings.KEPT_PAGE_SECONDS, "files_version": version(),
        "covers": covers, "mixed": cache(lambda: _mixed(covers())), "people": _people, "voices": brief.VOICES,
        "reviews": cache(lambda: _reviews(local)), "deck": cache(lambda: _deck(_hero(covers()))), "most": catalogue().most_photos, "products": catalogue().products, "ai": enabled(), "tongues": len(languages()),
        "max_mb": settings.MAX_PHOTO_BYTES // 2**20})


# The layouts of the covers in static/covers of the collections still to come; one with pages of its own has its own cover.
FRONTS = {"starter_classic": "starter_classic_cover_red", "starter_modern": "starter_modern_cover_white"}


def fronts():
    """{design: the layout of its covers}"""
    return FRONTS | {page["design"]: page["cover"] for page in looks.looks().values() if page.get("cover")}


def _mastheads():
    """How the title stands on those covers, for static/cover.js."""
    found = {}
    for design, template in fronts().items():
        style = registry.get_style(design)
        e = next(e for e in registry.get_template(template).texts if e.slot == "masthead")
        spec, f = style.text_styles[e.style], e.frame_mm
        file = font_files()[spec.font].relative_to(settings.BASE_DIR / "static").as_posix()
        found[design] = {"font": spec.font, "file": static(file), "largest": spec.size_pt[1], "tracking": spec.tracking, "uppercase": spec.uppercase,
                         "ascent": spec.ascent, "descent": spec.descent, "color": style.colour(e.color or spec.color), "x": f.x, "y": f.y, "w": f.w, "h": f.h}
    found["looks"] = {}
    for slug in looks.looks():
        m = looks.masthead(slug)
        if m:
            file = font_files()[m["font"]].relative_to(settings.BASE_DIR / "static").as_posix()
            found["looks"][slug] = {k: v for k, v in m.items() if v is not None} | {"file": static(file)}
            if own := looks.own_cover(slug):     # its own cover: the name stands where that cover has it
                f = next(e for e in registry.get_template(own).texts if e.slot == "masthead").frame_mm
                found["looks"][slug] |= {"x": f.x, "y": f.y, "w": f.w, "h": f.h}
    found["letters"] = reverse("title_letters")
    return found


def title_letters(request):
    """Where the letters of a title stand when they are spaced by eye, for static/cover.js: the print file's own numbers."""
    look = looks.masthead(request.GET.get("look"))
    title = clean(request.GET.get("title", ""))[:TITLE_LENGTH].replace("\n", " ")
    if not look.get("even"):
        raise Http404
    text = title.upper() if look["uppercase"] else title
    letters = [] if missing_glyphs(text, look["font"]) else placed(text, look["font"], look["tracking"], True)
    reply = {"text": text, "advances": letters}
    cover, design = request.GET.get("cover", ""), request.GET.get("design", "")
    if re.fullmatch(r"covers/[a-z_]+/[a-z0-9_-]+\.webp", cover) and design in registry.designs() and title:
        colour, shadow, strength = _name_on(request.GET.get("look"), design, cover, title)
        reply |= {"color": colour, "shadow": shadow, "strength": strength}
    return JsonResponse(reply)


@lru_cache(maxsize=512)
def _name_on(look, design, cover, title):
    """The colour of a title on a sample cover, and the shadow round its letters, decided as on every magazine: by the
    resolver, on the photo of that sample (its blank copy)."""
    from apps.layouts.resolver import Facts, Setting, resolve
    from apps.layouts.schema import PhotoPlacement

    blank = settings.BASE_DIR / "static" / cover.replace("/", "/blank/", 2).replace("/blank/", "/", 1)
    source = settings.BASE_DIR / "config" / "samples" / f"{look}.jpg"           # the photo it was drawn from: manage.py sample_covers
    own = looks.own_cover(look)
    ours = own and looks.looks()[look]["design"] == design and cover == f"covers/{design}/{look}.webp"
    picture = source if ours and source.exists() else blank
    if not picture.exists():
        return None, None, 0
    template = registry.get_template(own if own and looks.looks()[look]["design"] == design else fronts()[design])
    image = looks.thumb(str(picture))
    content = Content(template_id=template.id, photos={e.slot: PhotoPlacement(asset_id="sample") for e in template.images},
                      texts={"masthead": title}, role="cover")
    setting = Setting(design, title=title, masthead=looks.masthead(look), accent=looks.accent(look), facts={"sample": Facts(*image.size)},
                      tone=lambda asset, box: looks.patches(image, box), barcode=False)
    name = next(e for e in resolve(content, setting, 1).elements if e.type == "text" and e.slot == "masthead")
    return name.color, name.shadow, name.shadow_strength


def _inside(design, names, look):
    """The pages after the cover of the example in this design: the look's own, when it has them."""
    own = registry.examples(design.id, look["slug"]) if look["design"] == design.id else []
    if not own or own[0].parent.parent.name != look["slug"]:      # looks/<look>/examples/
        return [reverse("example", args=[design.id, name]) for name in names[1:]]
    # the day the page was drawn in its address: a page drawn again is fetched again, not taken from the browser's copy
    return [reverse("example", args=[design.id, p.name]) + f"?look={look['slug']}&v={registry.drawn(p)}" for p in own[1:]]


def new(request):
    designs = {d.id: d for d, _ in _designs()}
    design = designs.get(request.GET.get("design")) or next(iter(designs.values()))
    pages = [p for group in collections() for p in group["pages"]]
    look = next((p for p in pages if p["slug"] == request.GET.get("look")), None)
    if look and not look.get("open"):
        return redirect("collection", slug=look["slug"])          # its page says that it is coming
    ready = [p for p in pages if p.get("open")]
    look = look or next((p for p in ready if p["design"] == design.id), ready[0])
    design = designs[look["design"]]
    # each look its own least: Wedding is made of its own pages only, which take more photos in a small magazine
    least = {p["slug"]: {e.id: look_fewest(designs.get(p["design"], design), p["slug"], e.pages) for e in catalogue().products} for p in pages}
    return render(request, "new.html", {
        "least": least, "editions": [(p, least[look["slug"]][p.id]) for p in catalogue().products], "min_px": settings.MIN_PHOTO_PIXELS,
        "design": design, "look": look, "inside": {d.id: _inside(d, names, look) for d, names in _designs()},
        "questions": brief.QUESTIONS, "mastheads": _mastheads(), "languages": languages().values(), "most": catalogue().most_photos, "standard": catalogue().standard.max_photos,
        "max_mb": settings.MAX_PHOTO_BYTES // 2**20, "ai": enabled()})


def collection(request, slug):
    """Wedding, Travel, Minimalist and the others: a cover, the pages inside and a text, at an address of their own."""
    found = find(slug)
    if found is None:
        raise Http404
    group, page = found
    design = registry.get_design(page["design"])
    folder = registry.examples(design.id, page["slug"])
    pictures = {p.stem: p for p in folder} | registry.more_examples(page["slug"])
    pairs = iter([folder[i:i + 2] for i in range(1, len(folder) - 1, 2)])        # the example's spreads, without the cover and the back
    spreads = []
    for title, text, *named in page["inside"]:      # the next spread of the example, or the pictures named for it
        shown = [pictures[n] for n in named[0] if n in pictures] if named else next(pairs, [])
        if shown:
            spreads.append(([(p.name, registry.drawn(p)) for p in shown], title, text))
    kin = someone(page.get("kin"))                 # Mother's Day and For Mum: two pages for the same gift lead to each other
    return render(request, "collection.html", {"group": group, "page": page, "design": design, "spreads": spreads, "covers": _covers(), "people": _people(),
                                               "kin": kin and kin["name"].replace("For ", "for ", 1)})


def _shelf(slugs):
    """The covers of these magazines, each with the template it is made for."""
    designs = {d.id: d for d, examples in _designs() if examples}
    pages = {page["slug"]: page for group in collections() for page in group["pages"]}
    return [(pages[s], designs[pages[s]["design"]]) for s in slugs if s in pages and pages[s]["design"] in designs]


def _people():
    """[(who, name, page, design)]: everyone a magazine can be for, each under a cover of their shelf that nobody before has."""
    rows, taken = [], set()
    for who, shelf in everyone().items():
        covers = _shelf(shelf["slugs"])
        if covers:
            page, design = next((c for c in covers if c[0]["slug"] not in taken), covers[0])
            taken.add(page["slug"])
            rows.append((who, shelf["name"], page, design))
    return rows


def someone_shelf(request, who):
    """For your partner, For Mum and the others: the magazines that suit them."""
    found = someone(who)
    if found is None:
        raise Http404
    return render(request, "shelf.html", {"title": found["name"], "head": found["title"], "description": found["description"], "words": found["words"], "shelves": [("", _shelf(found["slugs"]))],
                                          "kin": next((p for group in collections() for p in group["pages"] if p.get("kin") == who), None),
                                          "others": [(k, v["name"]) for k, v in everyone().items() if k != who]})


def all_magazines(request):
    """Every magazine, by occasion, theme and style."""
    return render(request, "shelf.html", {"title": "Make your own magazine", "description": "Every magazine you can make from your own photos: weddings, birthdays, travel, family and more, by occasion, theme and style.", "words": "Pick the one that fits your photos. Every one can be changed afterwards.",
                                          "shelves": [(group["name"], covers) for group, covers in _covers()],
                                          "others": [(k, v["name"]) for k, v in everyone().items()]})


def editions(request):
    """What Standard and Premium are, and why a magazine with many photographs is Premium."""
    products = catalogue().products
    return render(request, "editions.html", {
        "standard": products[0], "premium": products[-1],
        "editions": [(p, max(min(fewest_photos(registry.get_design(d), p.pages) for d in registry.designs()), p.min_photos)) for p in products]})


def help_page(request):
    return render(request, "help.html", {
        "max_mb": settings.MAX_PHOTO_BYTES // 2**20, "min_px": settings.MIN_PHOTO_PIXELS, "ppi": round(settings.PPI_TARGET),
        "products": catalogue().products,
        "languages": languages().values(), "ai": enabled()})


def refusal(exc):
    return JsonResponse({"error": str(exc), "challenge": exc.challenge}, status=exc.status)


def _choice(value, allowed, message):
    if value not in allowed:
        raise ValueError(message)
    return value


@require_POST
def create(request):
    try:
        limits.check(request, "create")
    except limits.Refused as exc:
        return refusal(exc)
    title = " ".join(request.POST.get("title", "").split())
    try:
        if not 0 < len(title) <= TITLE_LENGTH:
            raise ValueError(f"Give the magazine a title of at most {TITLE_LENGTH} characters.")
        design = _choice(request.POST.get("design"), registry.designs(), "Choose a template.")
        look = request.POST.get("look", "") if request.POST.get("look", "") in looks.looks() else ""
        if not startable(look, design):
            raise ValueError("This magazine is coming soon. Choose another one for now.")
        product = _choice(request.POST.get("product", "standard"), product_ids(), "Choose Standard or Premium.")
        source = _choice(request.POST.get("source", "browser"), sources(), "Choose where the photos come from.")
        language = _choice(request.POST.get("language", "en"), languages(), "Choose a language from the list.")
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=422)
    begun = None
    if request.POST.get("made"):            # its photographs did not all arrive and something above was corrected: the same magazine goes on
        try:
            begun = get_issue(request, uuid.UUID(request.POST["made"]))
        except (ValueError, Http404):
            pass
    if begun and not begun.units.exists() and not begun.jobs.exists():
        Issue.objects.filter(pk=begun.pk).update(source=source, title=title, style_id=design, look=look, product=product, language=language)
        return _begun(begun)
    return _begun(Issue.objects.create(
        origin="upload", source=source, title=title, style_id=design, look=look, product=product, language=language,
        story=request.POST.get("story") == "1" and enabled(), edits={"captions": True} if request.POST.get("captions") == "1" else {}, brief=brief.answers(request.POST), voice=brief.voice(request.POST),
        owner=request.user if request.user.is_authenticated else None, owner_token=session_token(request), seen_at=timezone.now(),
        came_from=came_from(request)))


def _begun(issue):
    return JsonResponse({"id": str(issue.pk), "upload": reverse("upload", args=[issue.pk]),
                         "build": reverse("build", args=[issue.pk]), "make": reverse("make", args=[issue.pk]), "limit": photo_limit(issue)}, status=201)


@require_POST
def upload(request, pk):
    issue = get_issue(request, pk)
    try:
        limits.check(request, "upload")
        sent = request.FILES.get("photo")
        if sent is None:
            raise UploadError("No photo was sent.")
        photo = receive(issue, sent, request.POST.get("text", ""), request.POST.get("taken", ""), request.POST.get("shrunk") == "1")
        services.also_use(issue, photo)
        cover = {"cover": str(photo.pk)} if request.POST.get("cover") == "1" else {}
        Issue.objects.filter(pk=issue.pk).update(updated_at=timezone.now(), **cover)
    except limits.Refused as exc:
        return refusal(exc)
    except UploadError as exc:
        return JsonResponse({"error": str(exc), "limit": exc.limit}, status=409 if exc.limit else 422)
    return JsonResponse({"id": str(photo.pk), "name": photo.name, "thumb": reverse("photo_image", args=[issue.pk, photo.pk]),
                         **({"original": reverse("originals", args=[issue.pk])} if photo.waits else {})}, status=201)


def originals(request, pk):
    """GET: how many originals have arrived and which have not. POST: one of them, for print."""
    issue = get_issue(request, pk)
    if request.method == "POST":
        try:
            limits.check(request, "upload")
            sent = request.FILES.get("photo")
            if sent is None:
                raise UploadError("No photo was sent.")
            photo_id = _choice(request.POST.get("id") or "", {"", *(str(p.pk) for p in services.issue_photos(issue))}, "This photo is no longer in the magazine.")
            receive_original(issue, sent, photo_id or None)
        except limits.Refused as exc:
            return refusal(exc)
        except (UploadError, ValueError) as exc:
            return JsonResponse({"error": str(exc)} | services.originals_of(issue), status=422)
        if issue.owner_id is None:
            Issue.objects.filter(pk=issue.pk).update(seen_at=timezone.now())
    return JsonResponse(services.originals_of(issue))


@require_POST
def build(request, pk):
    """Compose, in whichever template and product are chosen; the photographs decide the number of pages. Only new photographs go to the AI."""
    issue = get_issue(request, pk)
    quiet = request.headers.get("Accept", "").startswith("application/json")
    try:
        limits.check(request, "build")
        fields = {}
        if "design" in request.POST:
            fields["style_id"] = _choice(
                request.POST["design"], [issue.style_id] if looks.own_layouts(issue.look) else registry.designs(), "This template does not exist.")
        if "product" in request.POST:
            fields["product"] = _choice(request.POST["product"], product_ids(), "This product does not exist.")
        if "language" in request.POST:
            fields["language"] = _choice(request.POST["language"], languages(), "Choose a language from the list.")
        if fields:
            Issue.objects.filter(pk=issue.pk).update(**fields)
            issue.refresh_from_db()
        if count := too_many(issue):              # another edition has another binding and price: only its owner can choose it
            if not quiet:
                return redirect("choose", pk=pk)
            return JsonResponse({"error": choice(issue, count), "choose": reverse("choose", args=[issue.pk])}, status=409)
    except limits.Refused as exc:
        if quiet:
            return refusal(exc)
        messages.error(request, str(exc))
        return redirect("magazine", pk=pk)
    except ValueError as exc:
        if quiet:
            return JsonResponse({"error": str(exc)}, status=422)
        messages.error(request, str(exc))
        return redirect("magazine", pk=pk)
    job = enqueue("build", issue)
    target = reverse("job", args=[job.pk])
    return JsonResponse({"job": target}) if quiet else redirect(target)


@require_POST
def story(request, pk):
    """Write my story: the places without words are written by us, from the saved analyses, the pillars and the
    captions. The pillars and the voice can be given or changed here; nothing is required."""
    issue = get_issue(request, pk)
    try:
        limits.check(request, "build")
    except limits.Refused as exc:
        messages.error(request, str(exc))
        return redirect("magazine", pk=pk)
    if not enabled():
        messages.error(request, "Story writing is switched off here: no key is set in .env.")
        return redirect("magazine", pk=pk)
    from . import story as told
    before = told.stamp(issue)
    if request.POST.get("asked"):
        # the facts are told in the chat of each spread now: answers given before stay as they were
        Issue.objects.filter(pk=issue.pk).update(brief=brief.kept(request.POST, issue.brief), voice=brief.voice(request.POST))
        issue.refresh_from_db()
        Issue.objects.filter(pk=issue.pk).update(edits={**(issue.edits or {}), "captions": request.POST.get("captions") == "1"})
        issue.refresh_from_db()
    again = {}
    if issue.story and told.stamp(issue) == before:   # the same answers: every text written again, a few times at most
        rewrites = (issue.edits or {}).get("rewrites", 0)
        if rewrites >= REWRITES:
            messages.error(request, AS_OFTEN)
            return redirect("magazine", pk=pk)
        Issue.objects.filter(pk=issue.pk).update(edits={**(issue.edits or {}), "rewrites": rewrites + 1})
        again = {"again": True}
    # Other answers or another voice: every place is asked for anew by itself, as the texts are kept by what was told.
    Issue.objects.filter(pk=issue.pk).update(story=True)
    return redirect("job", pk=enqueue("build", issue, **again).pk)


REWRITES = 3        # rewrites with the same answers; each one pays for the whole story again
AS_OFTEN = ("We have written this story again three times with the same answers. Change an answer or the voice, "
            "or write over any text yourself.")


def _editions(issue, count):
    """[{product, fewest, fits, when}]: the editions these photos can make. One the printer cannot make is not offered."""
    from apps.orders.offers import makeable

    design, rows = registry.get_design(issue.style_id), []
    for product in catalogue().products:
        fewest = max(look_fewest(design, issue.look, product.pages), product.min_photos)
        when = (f"For up to {product.max_photos} photos" if count > product.max_photos else
                f"Available from {fewest} photos" if count < fewest else "")
        rows.append({"product": product, "fewest": fewest, "fits": not when and makeable(product.id), "when": when})
    return [row for row in rows if makeable(row["product"].id)]


def make(request, pk):
    """After the photos: the edition, who writes the words and the cover, on one screen. Then the magazine is made."""
    issue = get_issue(request, pk)
    if issue.access == Issue.UNLOCKED or issue.units.exists():
        return redirect("magazine", pk=pk)
    count, ai = services.photo_count(issue), enabled()
    rows = _editions(issue, count)
    fitting = [row["product"].id for row in rows if row["fits"]]
    photos = list({p.sha256: p for p in services.issue_photos(issue).order_by("rel_path")}.values())
    if request.method == "POST":
        try:
            limits.check(request, "build")
            product = _choice(request.POST.get("product"), fitting, "Choose Standard or Premium." if fitting else
                              "These photos do not make a magazine yet. Add or remove some.")
            cover = _choice(request.POST.get("cover", ""), {"", *(str(p.pk) for p in photos)}, "This photo is no longer in the magazine.")
        except limits.Refused as exc:
            messages.error(request, str(exc))
            return redirect("make", pk=pk)
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect("make", pk=pk)
        story = request.POST.get("story") == "1" and ai
        Issue.objects.filter(pk=issue.pk).update(
            product=product, cover=cover, story=story, brief=brief.kept(request.POST, issue.brief) if story else {}, voice=brief.voice(request.POST),
            edits={**(issue.edits or {}), "captions": story and request.POST.get("captions") == "1"}, updated_at=timezone.now())
        return redirect("job", pk=enqueue("build", Issue.objects.get(pk=issue.pk)).pk)
    standard = rows[0] if rows and rows[0]["product"].id == catalogue().standard.id else None
    fewer = None                                    # too few photos for every edition: how many more, and a way to add them
    if rows and not fitting and count < min(row["fewest"] for row in rows):
        least = min(rows, key=lambda row: row["fewest"])
        fewer = {"name": least["product"].name, "fewest": least["fewest"], "missing": least["fewest"] - count}
    return render(request, "make.html", {
        "issue": issue, "count": count, "editions": rows, "ai": ai, "questions": brief.questions(issue.look, issue.brief), "voices": brief.VOICES,
        "chosen": standard["product"].id if standard and standard["fits"] else "",              # above Standard the choice is theirs
        "over": standard and count > standard["product"].max_photos, "standard": standard and standard["product"], "fewer": fewer,
        "photos": [{"id": str(p.pk), "name": p.name, "thumb": reverse("photo_image", args=[issue.pk, p.pk])} for p in photos],
        "mastheads": _mastheads()})


def choose(request, pk):
    """More photographs than may be used: the user picks, or takes the larger edition. Nothing has been sent to the AI yet."""
    issue = get_issue(request, pk)
    then = "make" if (request.POST.get("then") or request.GET.get("then")) == "make" and not issue.units.exists() else ""
    if request.method == "POST":
        larger = request.POST.get("edition")
        if larger in product_ids() and issue.access != Issue.UNLOCKED:
            Issue.objects.filter(pk=issue.pk).update(product=larger)
            issue.refresh_from_db()
        try:
            if larger not in product_ids() or services.photo_count(issue) > photo_limit(issue):
                services.choose_photos(issue, request.POST.getlist("photo"))
        except services.EditError as exc:
            messages.error(request, str(exc))
            return redirect(reverse("choose", args=[pk]) + ("?then=make" if then else ""))
        if then:                                  # back to "Make it yours", where the rest is chosen
            return redirect("make", pk=pk)
        return redirect("job", pk=enqueue("build", issue).pk)
    photos = list({p.sha256: p for p in services.issue_photos(issue).order_by("rel_path")}.values())
    limit, chosen = photo_limit(issue), set(issue.selection or [])
    if issue.access != Issue.UNLOCKED:
        limit = min(limit, get_product(issue.product).max_photos)
    larger = next((p for p in catalogue().products if p.max_photos > limit), None) if issue.access != Issue.UNLOCKED else None
    if not chosen:
        chosen = {str(p.pk) for p in photos[:limit]}
    return render(request, "choose.html", {"issue": issue, "limit": limit, "then": then, "larger": larger, "own": get_product(issue.product), "photos": [
        {"photo": p, "id": str(p.pk), "chosen": str(p.pk) in chosen} for p in photos]})


# --- the magazine --------------------------------------------------------------------

def _percent(f, w, h, half, low=0.0):
    return {"left": f"{(f.x - half * w) / w * 100:.2f}", "top": f"{f.y / h * 100:.2f}",
            "width": f"{f.w / w * 100:.2f}", "height": f"{min(max(f.h, low), h - f.y) / h * 100:.2f}"}


def _spots(unit, assets, hints):
    """Where words and photographs stand, as percentages of one page, so that they can be clicked in the preview."""
    content, instance = Content.model_validate(unit.content), Instance.model_validate(unit.instance)
    template = registry.get_template(content.template_id)
    drawn = {e.slot: e for e in instance.elements if e.type == "text"}
    w, h = instance.trim_mm.width, instance.trim_mm.height
    pages = [{"half": i, "number": unit.first_page + i, "spots": [], "photos": []} for i in range(instance.span)]
    # the titles a place takes one of (a badge's), in the magazine's language: offered beside the words
    choices, label = registry.get_design(unit.issue.style_id).choices, get_language(unit.issue.language).label
    review = problems.text_findings(unit, content)      # words that may no longer match their photographs
    for e in instance.elements:
        if e.type != "image" or e.asset_id not in assets or e.slot not in content.photos:     # a photo of another page repeated here
            continue
        asset, f = assets[e.asset_id], e.frame_mm
        ppi, level = services.sharpness_of(e, asset)
        shown = {"slot": e.slot, "asset": e.asset_id, "name": asset.label, "ppi": ppi, "level": level, "ratio": f.w / f.h,
                 "box": " ".join(f"{v:.5f}" for v in (f.x / w, f.y / h, f.w / w, f.h / h)),     # all of it, also beyond the edge
                 "width_px": oriented(asset.width, asset.height, e.turn)[0], "height_px": oriented(asset.width, asset.height, e.turn)[1],
                 "turn": e.turn, "mirror": e.mirror, "width_mm": f.w, "x": e.crop.x, "y": e.crop.y, "zoom": e.zoom,
                 "own": content.photos[e.slot].crop is not None}
        for page in pages:              # a photograph across the fold can be clicked on both pages
            x1, x2 = max(f.x, page["half"] * w), min(f.right, (page["half"] + 1) * w)
            if x2 - x1 > 1:
                part = f.model_copy(update={"x": x1, "w": x2 - x1, "y": max(f.y, 0), "h": min(f.bottom, h) - max(f.y, 0)})
                page["photos"].append(shown | {"at": _percent(part, w, h, page["half"]), "cut": x2 < f.right - 1})
    for e in template.texts:
        if e.slot in services.AUTOMATIC or e.slot in DECOR:
            continue
        shown = drawn.get(e.slot)
        f = shown.frame_mm if shown else empty_place(e, instance)
        half = int(f.x + f.w / 2 >= w) if instance.span == 2 else 0
        value = content.texts.get(e.slot)
        dummy = bool(shown) and not value and (shown.sample or shown.text.lower() == clean(content.placeholder.get(e.slot, "")).strip().lower())
        if not value:
            value = shown.text if shown and not dummy else ""
        elif getattr(e, "second_italic", False) and shown and plain(shown.text).replace("\n", " ") == value:
            value = shown.text          # as the page shows it, in two lines and italic: B, I and U change it from there
        for p in (p for page in pages for p in page["photos"] if e.slot == f"caption_{p['slot']}"):
            p["caption"], p["dummy"] = value, dummy
        pages[half]["spots"].append({
            "slot": e.slot, "label": LABELS.get(e.slot) or LABELS.get(re.sub(r"_\d+$", "", e.slot), "Photo caption"), "value": value, "empty": shown is None, "dummy": dummy,
            "hint": hints.get(re.sub(r"^(caption|teaser)_.*", r"\1", e.slot), "") if dummy else "",
            "choices": [label(c) for c in choices.get(re.sub(r"_\d+$", "", e.slot), [])],
            "bad": bool(shown and shown.overflow), "crowded": e.slot in instance.crowded, "covering": e.slot in instance.over_face, "review": review.get(e.slot), "long": e.max_lines > 2, "heads": e.style == "body", "heads_upper": e.style == "body" and getattr(e, "subheads_upper", False), "room": TITLE_LENGTH if e.slot == "masthead" else _capacity(e, shown) or "",
            "at": _percent(f, w, h, half, 5)})
    for page in pages:                  # places without words on this page: say so, outside the image that is printed
        page["sample"] = any(s["dummy"] for s in page["spots"]) or any(p.get("dummy") for p in page["photos"]) or any(
            e.type == "contents" and any(row.sample for row in e.rows) and int(e.frame_mm.x + e.frame_mm.w / 2 >= w) == page["half"]
            for e in instance.elements)
    return pages


def _capacity(element, shown):
    """Characters that surely fit, counting the free room the text may grow into on this page."""
    if not element.capacity:
        return None
    grows = shown.room_mm / element.frame_mm.h if shown and getattr(shown, "room_mm", 0) else 1
    return round(element.capacity * max(grows, 1) / 10) * 10 if grows > 1.05 else element.capacity


def _prepare(issue, units, draw=True):
    assets = load_assets({p["asset_id"] for u in units for p in u.content["photos"].values()})
    hints, pictured = get_language(issue.language).hints, services.pictured(units)
    for unit in units:
        unit.key = services.previews(unit, draw, pictured)[0]
        unit.pages = _spots(unit, assets, hints)
        unit.layouts = bool(services.layouts_for(issue, unit))       # Page layout offers others for it
        if enabled() and chat.chats(unit):                           # its chat: what the owner told us about it (only where we write)
            content = Content.model_validate(unit.content)
            unit.chat, unit.told = True, len(brief.facts(issue.edits, content.role))       # its own, not those for the whole magazine
            unit.stale = sum(chat.stale(m, content) for m in chat.messages(issue, content.role))     # told beside photos now gone
            unit.ours = any(content.texts.get(e.slot) and getattr(content.sources.get(e.slot), "origin", "") == "ours" for e in chat.ours(content))
    return units


def to_check(issue):
    """Before paying: what the editor's list "To check before printing" says of this magazine, in a few lines, with a link that
    opens that list; None when there is nothing. The same findings as there (magazine.js), counted from the same places. The
    originals still missing are told apart, where they hold the order up; nothing here does."""
    units = list(issue.units.order_by("first_page"))
    assets = load_assets({p["asset_id"] for u in units for p in u.content["photos"].values()})
    hints, words, soft, stale, texts, first = get_language(issue.language).hints, dict.fromkeys(("bad", "covering", "crowded", "review"), 0), set(), 0, [], []
    for unit in units:
        for page in _spots(unit, assets, hints):
            found = {(unit.pk, p["slot"]) for p in page["photos"] if p["level"] == "serious"}
            soft |= found
            texts += [p["caption"] for p in page["photos"] if p.get("caption") and not p.get("dummy")]
            wrong = 0
            for s in page["spots"]:
                if not s["dummy"]:
                    texts.append(s["value"])
                for kind in ("bad",) if s["bad"] else ("covering", "crowded", "review"):
                    words[kind] += (hit := bool(s[kind]))
                    wrong += hit
            if found or wrong:
                first.append(page["number"])
        if enabled() and chat.chats(unit):
            content = Content.model_validate(unit.content)
            if any(chat.stale(m, content) for m in chat.messages(issue, content.role)):
                stale += 1
                first.append(unit.first_page)
    empty, lines = services.empty_places(issue), []
    say = lambda n, one, more: lines.append(f"{n} {one if n == 1 else more}") if n else None
    say(empty["count"] if empty else 0, "place has no words yet and will be empty in print", "places have no words yet and will be empty in print")
    say(words["bad"], "text doesn’t fit its place", "texts don’t fit their places")
    say(words["covering"], "text covers a face", "texts cover a face")
    say(words["crowded"], "text stands too close to another", "texts stand too close to others")
    say(words["review"], "text may no longer match its photos", "texts may no longer match their photos")
    say(len(soft), "photo may look soft in print", "photos may look soft in print")
    say(stale, "spread where what you told us may no longer match the photos", "spreads where what you told us may no longer match the photos")
    if issue.story and (missing := copy_editor.unnamed(brief.landmarks(issue.brief), texts)):
        lines.append(f"Not mentioned in any text: {', '.join(missing)}")
    if not lines:
        return None
    at = empty["href"] if empty else f"{reverse('magazine', args=[issue.pk])}?page={min(first, default=1)}"
    return {"lines": lines, "href": f"{at}&check=1"}


def _named(issue):
    """The names, place and date the owner gave, with the sign each is known by in a text: the editor's list says which of them
    no text names. Only once we have written, as before that none could be."""
    return [{"thing": t} | copy_editor.sign_of(t) for t in brief.landmarks(issue.brief)] if issue.story else []


@require_POST
def opened(request, pk):
    """Its owner's browser showed the cover (magazine.js says so once the picture is there): counted once. Preparing the page
    is not seeing it, and a look from the admin does not count."""
    issue = get_issue(request, pk)
    if not request.user.is_staff and type(issue).objects.filter(pk=issue.pk, opened_at=None).update(opened_at=timezone.now()):
        from apps.marketing.conversions import step

        step(issue, "view_preview")
    return JsonResponse({"ok": True})


def magazine(request, pk):
    from . import story as told
    issue = get_issue(request, pk)
    active = issue.jobs.filter(kind="build", status__in=[Job.QUEUED, Job.RUNNING]).first()
    units = list(issue.units.all())
    if not units:
        if active:
            return redirect("job", pk=active.pk)
        if issue.origin != "folder" and issue.access != Issue.UNLOCKED:
            # begun and left, or stopped, or not finished: back to "Make it yours", where the photos, the edition,
            # the words and the cover are chosen again before anything is made. Nothing is made from here.
            if issue.problem:
                messages.error(request, issue.problem)
            return redirect("make", pk=pk)
        return render(request, "problem.html", _controls(request, issue) | {"issue": issue})
    if not active and services.filled(issue, units):        # a place the layout gained since: blind text, so we can write it
        units = list(issue.units.all())
    _prepare(issue, units, draw=False)       # each page is drawn when the browser asks for its picture: the screen does not wait
    record = None
    if may_print(issue):
        try:
            record = issue.exports.filter(pk=uuid.UUID(request.GET.get("pdf", ""))).first()
        except ValueError:
            pass
    latest = issue.revisions.defer("data").first()
    originals = services.originals_of(issue)
    originals["saved"] = originals["total"] - originals["left"]
    used = {p["asset_id"] for u in units for p in u.content["photos"].values()}
    left_out, notes = _left_out(issue, used)
    cover = next((u for u in units if u.content.get("role") == "cover"), None)
    colours = None
    if cover and registry.get_template(cover.content["template_id"]).colours:      # only a cover whose words adapt
        own = _cover_colour(issue, cover)                # only white and black: no colour of its own to offer
        now = (issue.edits or {}).get("colours", "")
        now = now if own or now != "accent" else ""
        colours = {"url": reverse("colours", args=[issue.pk, cover.pk]), "arrangement": reverse("arrangement", args=[issue.pk, cover.pk]),
                   "unit": cover.pk, "key": getattr(cover, "key", ""),
                   "arrangements": services.arrangements(issue, cover), "barcode": reverse("barcode", args=[issue.pk, cover.pk]),
                   "lines": reverse("cover_lines", args=[issue.pk, cover.pk]), "written": bool((issue.edits or {}).get("cover_lines")),
                   "barcode_on": (issue.edits or {}).get("barcode", True) is not False, "choices": [
            {"value": v, "name": name, "on": v == now, "address": v or "auto"}
            for v, name in services.COLOURS.items() if v != "accent" or own]}
    return render(request, "magazine.html", _controls(request, issue) | {"colours": colours, "page_layouts": any(u.layouts for u in units), "chats": any(getattr(u, "chat", False) for u in units),
        "unwritten": not issue.story or told.STOPPED in (issue.notes or []),      # Write the inside pages: none yet, or it failed
        "issue": issue, "units": units, "named_json": json.dumps(_named(issue)), "asks": brief.questions(issue.look, issue.brief), "voices": brief.VOICES, "record": record, "can_undo": bool(latest and latest.undo_to),
        "used": len(used), "left_out": left_out, "notes": notes, "accent": looks.accent(issue.look), "active": active, "originals": originals, "missing_ids": {p["id"] for p in originals["missing"]}, "target": round(settings.PPI_TARGET), "soft": round(settings.PPI_SERIOUS)})


def _cover_colour(issue, cover):
    """The colour the cover's design has besides white and black: the look's name colour, else the first coloured word of
    the template. "" when the design is only white and black: then there is no such colour to choose."""
    template, style = registry.get_template(cover.content["template_id"]), registry.get_style(issue.style_id)
    designed = [looks.masthead(issue.look).get("color") or ""]
    designed += [style.palette.get(e.color or style.text_styles[e.style].color, e.color or "") for e in template.texts]
    return next((c for c in designed if c and looks.coloured(c)), "")


def _turns(issue):
    """Above this many photographs it has to be Premium; None when it already is, or when a product was bought."""
    standard = catalogue().standard
    return standard.max_photos if issue.product == standard.id and issue.access != Issue.UNLOCKED else None


def _controls(request, issue):
    product = get_product(issue.product)
    return {"design": registry.get_design(issue.style_id), "products": catalogue().products,
            "product": product, "printable": may_print(issue), "limit": photo_limit(issue), "admitted": issue.admitted.count(),
            "turns": _turns(issue), "larger": catalogue().products[-1], "counted": services.photo_count(issue), "ai": enabled(), "payments": settings.SIMULATED_PAYMENTS,
            "over": too_many(issue) or issue.selection is None and issue.origin == "folder"
            and services.issue_photos(issue).order_by().values("sha256").distinct().count() > photo_limit(issue)}




def _left_out(issue, used):
    """The photos the arranging left out and that are still not in the magazine, for their message: its words, counted now,
    and their thumbnails. The other notes without the words saved for them."""
    told = left_out_words(len(issue.left_out)) if issue.left_out else None
    notes = [n for n in issue.notes or [] if n != told]
    waiting = [i for i in issue.left_out or [] if i not in used]
    if not waiting:
        return None, notes
    found = {str(p.pk): p for p in services.issue_photos(issue).filter(pk__in=waiting)}
    photos = [{"name": found[i].name, "thumb": reverse("photo_image", args=[issue.pk, i])} for i in waiting if i in found]
    if not photos:
        return None, notes
    return {"words": left_out_words(len(photos)), "photos": photos}, notes


def photos(request, pk):
    """All photographs of this magazine, to choose a replacement from; `room`: how many new ones it can still take."""
    issue = get_issue(request, pk)
    used = {p["asset_id"] for u in issue.units.all() for p in u.content["photos"].values()}
    admitted = set(issue.admitted.values_list("sha256", flat=True))
    rows = {p.sha256: p for p in services.issue_photos(issue).order_by("rel_path") if p.sha256 in admitted or issue.origin == "upload"}
    turns = _turns(issue)
    return JsonResponse({"admitted": len(admitted), "room": max(photo_limit(issue) - len(admitted), 0), "full": services.limit_message(issue),
                         "premium": turns is not None and services.photo_count(issue) >= turns, "photos": sorted(({
        "id": str(p.pk), "name": p.name, "used": str(p.pk) in used, "thumb": reverse("photo_image", args=[issue.pk, p.pk])}
        for p in rows.values()), key=lambda r: r["used"])})


def photo_image(request, pk, photo_pk):
    issue = get_issue(request, pk)
    photo = get_object_or_404(services.issue_photos(issue), pk=photo_pk)
    return _picture(working_copy(photo.pk) if request.GET.get("size") == "large" else derived_path(photo.pk, "thumb"))


def _picture(path, exact=True):
    """`exact`: its address names just this picture, so the browser may keep it for good."""
    if not path.exists():
        raise Http404
    response = FileResponse(open(path, "rb"), content_type="image/webp" if path.suffix == ".webp" else "image/jpeg")
    response["Cache-Control"] = "private, max-age=31536000, immutable" if exact else "no-store"
    return response


def page_image(request, pk, unit_pk, half, key):
    """The key names the exact content, so the browser may keep the picture; asked with the key of an earlier one, the page
    is shown as it is now and not kept under that name."""
    issue = get_issue(request, pk)
    unit = get_object_or_404(Unit, pk=unit_pk, issue=issue)
    now, paths = services.previews(unit)
    if half >= len(paths):
        raise Http404
    return _picture(services.small(paths[half]) if request.GET.get("size") == "small" else paths[half], key == now)


def cover_choice(request, pk, unit_pk, kind, value):
    """Edit cover: this cover, small, with other line colours or another layout, for choosing between them."""
    issue = get_issue(request, pk)
    unit = get_object_or_404(Unit, pk=unit_pk, issue=issue)
    path = services.cover_choice(issue, unit, kind, "" if value == "auto" else value)    # auto: the colours by themselves
    if path is None:
        raise Http404
    return _picture(path)


def above(request, pk, unit_pk, half, key):
    """What lies over one photograph of a page, for moving the photograph in its frame."""
    unit = get_object_or_404(Unit, pk=unit_pk, issue=get_issue(request, pk))
    picture = services.above(unit, request.GET.get("slot", ""), half)
    if picture is None:
        raise Http404
    response = HttpResponse(picture, content_type="image/png")
    response["Cache-Control"] = "private, max-age=31536000, immutable" if key == services.previews(unit, draw=False)[0] else "no-store"
    return response


def analysis(request, pk):
    """The saved analysis of the photographs as JSON."""
    issue = get_issue(request, pk)
    admitted = set(issue.admitted.values_list("sha256", flat=True))
    return JsonResponse(document(issue, [p for p in services.issue_photos(issue) if p.sha256 in admitted]),
                        json_dumps_params={"indent": 2, "ensure_ascii": False})


# --- changes ----------------------------------------------------------------------------

def _unit(issue, unit_pk):
    return Unit.objects.filter(pk=unit_pk, issue=issue).first()


GONE = "The magazine was composed again in the meantime. Reload the page."
BUSY = "Your magazine is being composed again, so this change would be lost. Try again when it is ready."


def _composing(issue):
    return issue.jobs.filter(kind="build", status__in=[Job.QUEUED, Job.RUNNING]).exists()


def settled(view):
    """A change of the pages waits while they are composed: the new pages are made from what was known at the start, and would cover it."""
    @wraps(view)
    def checked(request, pk, *args, **kwargs):
        if _composing(get_issue(request, pk)):
            return HttpResponse(BUSY, status=409)
        return view(request, pk, *args, **kwargs)
    return checked


def _changed(request, issue, unit, changed, note=""):
    """Every page that looks different because of the change."""
    issue.refresh_from_db()
    ids = {u.pk for u in changed} | {unit.pk}
    response = render(request, "units.html", {"issue": issue, "units": _prepare(issue, list(issue.units.filter(pk__in=ids))),
                                              "missing_ids": {p["id"] for p in services.originals_of(issue)["missing"]}})
    if note:
        response["X-Note"] = note
    return response


@require_POST
@settled
def text(request, pk, unit_pk):
    issue = get_issue(request, pk)
    unit = _unit(issue, unit_pk)
    if unit is None:
        return HttpResponse(GONE, status=409)
    try:
        changed = services.set_text(issue, unit, request.POST.get("slot", ""), request.POST.get("value", ""))
    except services.EditError as exc:
        return HttpResponse(str(exc), status=422)
    return _changed(request, issue, unit, changed)


@require_POST
@settled
def keep(request, pk, unit_pk):
    """Keep it: the owner looked at a text that may no longer match its photographs and keeps it as it is."""
    issue = get_issue(request, pk)
    unit = _unit(issue, unit_pk)
    if unit is None:
        return HttpResponse(GONE, status=409)
    try:
        changed = services.keep_text(issue, unit, request.POST.get("slot", ""))
    except services.EditError as exc:
        return HttpResponse(str(exc), status=422)
    return _changed(request, issue, unit, changed)


@require_POST
def renew(request, pk, unit_pk):
    """The Proofreader's note to the Writer, sent by the page once the owner leaves a spread whose photographs changed, or pauses on it:
    our words written for a photograph no longer there, written again. Nothing to do: 204."""
    issue = get_issue(request, pk)
    unit = _unit(issue, unit_pk)
    if unit is None:
        return HttpResponse(GONE, status=409)
    if not enabled():
        return HttpResponse(status=204)
    try:
        limits.check(request, "rewrite")
        changed, done = services.renew_words(issue, unit)
    except limits.Refused as exc:
        return refusal(exc)
    except services.EditError as exc:
        return HttpResponse(str(exc), status=422)
    if not done:
        return HttpResponse(status=204)
    where = f"page {unit.label}" if unit.span == 1 else f"pages {unit.first_page} and {unit.first_page + unit.span - 1}"
    return _changed(request, issue, unit, changed, f"We updated {done} text{'s' if done > 1 else ''} on {where} to match the new photos.")


def told(request, pk, unit_pk):
    """The chat of a spread: GET shows it; POST keeps a message ("text") or takes one back ("forget") and answers it,
    by code. Nothing is written until the owner asks (told_write)."""
    issue = get_issue(request, pk)
    unit = _unit(issue, unit_pk)
    if unit is None:
        return HttpResponse(GONE, status=409)
    if not chat.chats(unit):
        raise Http404
    reply = ""
    if request.method == "POST":
        try:
            if request.POST.get("forget"):
                chat.forget(issue, unit, request.POST["forget"])
            elif request.POST.get("keep"):
                chat.keep(issue, unit, request.POST["keep"])
            else:
                reply = chat.tell(issue, unit, request.POST.get("text", ""))
        except services.EditError as exc:
            return HttpResponse(str(exc), status=422)
        issue.refresh_from_db()
    role = Content.model_validate(unit.content).role
    shown = chat.shown(issue, unit)
    return render(request, "spread_chat.html", {"issue": issue, "unit": unit, "messages_": shown, "reply": reply,
                                                "left": chat.rewrites_left(issue, role), "ai": enabled(),
                                                "spread": f"{'page' if unit.span == 1 else 'pages'} {unit.label}"})


@require_POST
def told_write(request, pk, unit_pk):
    """Write it with this: the spread written again from its chat, its pages drawn again."""
    issue = get_issue(request, pk)
    unit = _unit(issue, unit_pk)
    if unit is None:
        return HttpResponse(GONE, status=409)
    if not enabled():
        return HttpResponse("Story writing is switched off here: no key is set in .env.", status=422)
    try:
        limits.check(request, "rewrite")
        changed, done = chat.write(issue, unit)
    except limits.Refused as exc:
        return refusal(exc)
    except services.EditError as exc:
        return HttpResponse(str(exc), status=422)
    where = f"page {unit.label}" if unit.span == 1 else f"pages {unit.first_page} and {unit.first_page + unit.span - 1}"
    return _changed(request, issue, unit, changed, f"We wrote {where} again with what you told us.")


@require_POST
@settled
def barcode(request, pk, unit_pk):
    """The bar code on the cover: off (Cover > Barcode unticked), or back on (ticked)."""
    issue = get_issue(request, pk)
    unit = _unit(issue, unit_pk)
    if unit is None:
        return HttpResponse(GONE, status=409)
    return _changed(request, issue, unit, services.set_barcode(issue, unit, request.POST.get("on") == "1"))


@require_POST
@settled
def cover_lines(request, pk, unit_pk):
    """Cover > Write my cover lines: the large lines written from the photos, where they take the room of those there."""
    issue = get_issue(request, pk)
    unit = _unit(issue, unit_pk)
    if unit is None:
        return HttpResponse(GONE, status=409)
    try:
        limits.check(request, "rewrite")
        if not enabled():
            raise services.EditError("We can't write just now. Please try again later.")
        with budget.charged_to("Owner"):
            changed, note = services.write_cover_lines(issue, unit)
    except limits.Refused as exc:
        return refusal(exc)
    except services.EditError as exc:
        return HttpResponse(str(exc), status=422)
    return _changed(request, issue, unit, changed, note)


@require_POST
@settled
def arrangement(request, pk, unit_pk):
    """Another arrangement of the look's cover: the title low, the lines on the right, or as in the example."""
    issue = get_issue(request, pk)
    unit = _unit(issue, unit_pk)
    if unit is None:
        return HttpResponse(GONE, status=409)
    try:
        changed = services.set_arrangement(issue, unit, request.POST.get("arrangement", ""))
    except services.EditError as exc:
        return HttpResponse(str(exc), status=422)
    return _changed(request, issue, unit, changed)


@require_POST
@settled
def colours(request, pk, unit_pk):
    """The colours of the words on the cover: by themselves, the look's colour, light or dark."""
    issue = get_issue(request, pk)
    unit = _unit(issue, unit_pk)
    if unit is None:
        return HttpResponse(GONE, status=409)
    try:
        changed = services.set_colours(issue, request.POST.get("colours", ""))
    except services.EditError as exc:
        return HttpResponse(str(exc), status=422)
    return _changed(request, issue, unit, changed)


@require_POST
def rewrite(request, pk, unit_pk):
    """Propose other words. Nothing is saved until the user accepts them."""
    issue = get_issue(request, pk)
    unit = _unit(issue, unit_pk)
    if unit is None:
        return JsonResponse({"error": GONE}, status=409)
    slot, value = request.POST.get("slot", ""), request.POST.get("value", "").strip()[:8000]
    shorter = request.POST.get("shorter") == "1"
    return _rewrite(request, issue, unit, slot, value, shorter)


def _rewrite(request, issue, unit, slot, value, shorter):
    try:
        limits.check(request, "rewrite")
        kind, room, seen, spoken = services.about_text(issue, unit, slot)
        if shorter and not enabled():
            return JsonResponse({"text": services.shortened(issue, unit, slot, value)})
        blind = None if shorter else services.blind_place(issue, unit, slot)
        with budget.charged_to("Owner"):
            found = None
            if not shorter and enabled():
                try:
                    found = services.from_the_author(issue, unit, slot, value, room)
                except (budget.BudgetExhausted, writer.ProviderError):
                    pass                    # the Writer says why, if it cannot either
            found = found or writer.rewrite(issue, kind, value, room, seen, shorter, spoken, blind, unit.content.get("role"))
        return JsonResponse({"text": found and services.shortened(issue, unit, slot, found)})
    except limits.Refused as exc:
        return refusal(exc)
    except (services.EditError, writer.WritingError) as exc:
        return JsonResponse({"error": str(exc)}, status=422)


@require_POST
@settled
def photo(request, pk, unit_pk):
    """Replace a photograph, or move and enlarge it inside its frame."""
    issue = get_issue(request, pk)
    unit = _unit(issue, unit_pk)
    if unit is None:
        return HttpResponse(GONE, status=409)
    slot = request.POST.get("slot", "")
    try:
        if "words" in request.POST:
            changed = services.set_words(issue, unit, slot, request.POST["words"])
        elif "asset" in request.POST:
            try:
                new = services.issue_photos(issue).filter(pk=uuid.UUID(request.POST["asset"])).first()
            except ValueError:
                new = None
            if new is None:
                raise services.EditError("This photo does not belong to the magazine.")
            changed = services.replace_photo(issue, unit, slot, new)
        elif request.POST.get("reset") == "1":           # back to the place we chose, unturned
            changed = services.set_crop(issue, unit, slot, None, None, 1)
        else:
            try:
                x, y, zoom = (float(request.POST[k]) for k in ("x", "y", "zoom"))
                turn, mirror = int(request.POST.get("turn", 0)), request.POST.get("mirror") == "1"
            except (KeyError, ValueError) as exc:
                raise services.EditError("This position is not possible.") from exc
            changed = services.set_crop(issue, unit, slot, x, y, zoom, turn, mirror)
    except services.EditError as exc:
        return HttpResponse(str(exc), status=422)
    return _changed(request, issue, unit, changed)


@require_POST
@settled
def arrange(request, pk):
    """Move a spread. All pages come back, because their numbers follow; they are drawn as they are looked at."""
    issue = get_issue(request, pk)
    try:
        services.arrange(issue, request.POST.get("move", ""), request.POST.get("before", ""))
    except services.EditError as exc:
        return HttpResponse(str(exc), status=409 if isinstance(exc, services.GoneError) else 422)
    issue.refresh_from_db()
    return render(request, "units.html", {"issue": issue, "units": _prepare(issue, list(issue.units.all()), draw=False)})


@require_POST
def captions(request, pk):
    """The tick in the story dialog, on its own: nothing is written again."""
    issue, on = get_issue(request, pk), request.POST.get("captions") == "1"
    if _composing(issue):
        messages.info(request, BUSY)
    elif not services.caption_all(issue, on) and on:
        messages.info(request, "There was no caption to add: every photo that we could describe already has its words.")
    return redirect("magazine", pk=pk)


@require_POST
def undo(request, pk):
    issue = get_issue(request, pk)
    if _composing(issue):
        messages.info(request, BUSY)
        return redirect("magazine", pk=pk)
    try:
        services.undo(issue)
    except services.EditError as exc:
        messages.info(request, str(exc))
    return redirect("magazine", pk=pk)


@require_POST
def delete(request, pk):
    """For good, after a question in the browser. A magazine from a folder only leaves the first page: the photographs on this
    computer are not ours to delete, and it comes back when something in the folder changes."""
    from apps.orders import payments
    from apps.orders.production import holding

    issue, back = get_issue(request, pk), "account" if request.user.is_authenticated else "home"
    if issue.origin != "upload":
        Issue.objects.filter(pk=issue.pk).update(hidden=True)
        messages.success(request, f"“{issue.title}” was taken off the list. Its photos are still in the folder.")
        return redirect(back)
    if issue.jobs.filter(status__in=[Job.QUEUED, Job.RUNNING]).exists():
        messages.info(request, f"“{issue.title}” is being composed. Delete it when it is ready.")
    elif holding(issue=issue):
        messages.info(request, f"A printed copy of “{issue.title}” is on order. You can delete it when that is on its way.")
    else:
        payments.leave(issue=issue)
        delete_magazine(issue)
        messages.success(request, f"“{issue.title}” was deleted.")
    return redirect(back)


# --- sharing the magazine ------------------------------------------------------------------

@require_POST
def share(request, pk):
    """The link to the magazine and where it can be posted; with `stop` the link is taken back."""
    issue = get_issue(request, pk)
    if request.POST.get("stop"):
        sharing.close_link(issue)
        return JsonResponse({})
    if not issue.units.exists():
        return JsonResponse({"error": "This magazine has no cover yet."}, status=409)
    sharing.open_link(issue)
    return JsonResponse(sharing.outlets(request, issue))


def _shared(token):
    issue = get_object_or_404(Issue, share=token)
    if not issue.units.exists():                        # it is being composed again
        raise Http404
    return issue


def shared(request, token):
    """What anyone with the link sees: the magazine, to leaf through from its cover."""
    issue = _shared(token)
    pages = []
    for unit in sharing.printed(issue):
        key, paths = services.previews(unit, draw=False)
        pages += [reverse("shared_page", args=[token, unit.pk, half, key]) for half in range(len(paths))]
    return render(request, "shared.html", {"issue": issue, "pages": pages, "seo": sharing.about(request, issue)})


def shared_page(request, token, unit_pk, half, key):
    """One page of a shared magazine; the key names its exact look, so it may be kept."""
    unit = next((u for u in sharing.printed(_shared(token)) if u.pk == unit_pk), None)
    if unit is None:
        raise Http404
    now, paths = services.previews(unit)
    if half >= len(paths) or not paths[half].exists():
        raise Http404
    response = FileResponse(open(paths[half], "rb"), content_type="image/jpeg")
    response["Cache-Control"] = "public, max-age=31536000, immutable" if key == now else "no-store"
    return response


def shared_picture(request, token, kind, key):
    """Always the cover as it is now; the key only makes the networks fetch it again after a change."""
    if kind not in sharing.KINDS:
        raise Http404
    response = FileResponse(open(sharing.picture(_shared(token), kind), "rb"), content_type="image/jpeg")
    response["Cache-Control"] = "public, max-age=3600"
    return response


# --- the print file ------------------------------------------------------------------------

@require_POST
def make_pdf(request, pk):
    """Reuse the file if nothing has changed since it was made."""
    issue = get_issue(request, pk)
    if not may_print(issue):
        messages.info(request, "The preview is free. The print file comes with the unlocked magazine.")
        return redirect("unlock", pk=pk)
    if services.originals_missing(issue):          # the PDF is printed from the originals too
        messages.info(request, "We are still saving your original photos. The PDF can be made when they are all here.")
        return redirect("magazine", pk=pk)
    revision = services.current_revision(issue)
    if ready := services.ready_pdf(issue):
        return redirect(f"{reverse('magazine', args=[pk])}?pdf={ready.pk}")
    errors = [f for f in services.check_issue(issue) if f.severity == ERROR]
    if errors:
        for f in errors[:3]:
            messages.error(request, f"Page {f.page}: {f.message}" if f.page else f.message)
        return redirect("magazine", pk=pk)
    return redirect("job", pk=enqueue("export", issue, revision=revision).pk)


def pdf_file(request, pk):
    record = get_object_or_404(Export.objects.select_related("issue"), pk=pk)
    issue = get_issue(request, record.issue_id)
    path = settings.OUTPUT_DIR / record.filename
    if not may_print(issue) or not path.exists():
        raise Http404
    return FileResponse(open(path, "rb"), as_attachment=True, filename=record.download_name, content_type="application/pdf")


def layouts(request, pk, unit_pk):
    """Page layout: the look's other pages for this spread, each with a small picture of it so laid out."""
    issue = get_issue(request, pk)
    unit = get_object_or_404(Unit, pk=unit_pk, issue=issue)
    key = getattr(unit, "key", "") or services.previews(unit, False)[0]
    return JsonResponse({"label": f"{'Page' if unit.span == 1 else 'Pages'} {unit.label}", "address": reverse("layout", args=[issue.pk, unit.pk]),
                         "choices": [c | {"img": f"{reverse('layout_choice', args=[issue.pk, unit.pk, c['value']])}?v={key}"}
                                     for c in services.layouts_for(issue, unit)]})


def layout_choice(request, pk, unit_pk, value):
    """This spread, small, in another of the look's pages."""
    issue = get_issue(request, pk)
    unit = get_object_or_404(Unit, pk=unit_pk, issue=issue)
    path = services.layout_choice(issue, unit, value)
    if path is None:
        raise Http404
    return _picture(path)


@require_POST
@settled
def layout(request, pk, unit_pk):
    """Another of the look's pages for this spread, made whole before it is shown: the places it gains are written for its
    photos in the same request, so the owner never sees blind text or a warning in between. One step for Undo."""
    issue = get_issue(request, pk)
    unit = _unit(issue, unit_pk)
    if unit is None:
        return HttpResponse(GONE, status=409)
    try:
        changed, wanting = services.set_layout(issue, unit, request.POST.get("layout", ""), record=False)
    except services.EditError as exc:
        return HttpResponse(str(exc), status=422)
    unit.refresh_from_db()
    written, note = [], ""
    if wanting and enabled():
        try:
            limits.check(request, "rewrite")
            written, _ = services.write_new_places(issue, unit, services.layout_label(unit))
        except (limits.Refused, services.EditError):
            note = "We couldn't write the new places just now. Tap one to write it, or try again later."
    if not written:
        services.snapshot(issue, services.layout_label(unit))
    return _changed(request, issue, unit, [*changed, *written], note)
