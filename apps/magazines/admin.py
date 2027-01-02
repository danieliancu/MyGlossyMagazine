import base64

from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db.models import OuterRef, Subquery, Sum
from django.http import Http404, HttpResponse, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from unfold.admin import ModelAdmin
from unfold.decorators import action

from apps.access import budget, show
from apps.access.money import exact
from apps.jobs.admin import Costs, JobInline
from apps.jobs.models import Job
from apps.library.expiry import delete_magazine
from apps.orders import payments
from apps.orders.production import holding

from . import author, type_styles
from .brief import QUESTIONS, VOICES, pillars
from .countries import names
from .models import AdmittedPhoto, Country, Export, Issue, MissedSearch, Revision, Unit
from .products import catalogue

ACCESS = {Issue.PREVIEW: (show.PLAIN, "Not paid"), Issue.CHECKOUT: (show.WARN, "Payment started"), Issue.UNLOCKED: (show.OK, "Paid")}


def edition(product):
    return next((p.name for p in catalogue().products if p.id == product), show.words(product))


@admin.register(Issue)
class IssueAdmin(Costs, show.Shown, ModelAdmin):
    list_display = ("title", "pages", "paid", "cost", "for_photos", "for_words", "requests", "design", "look", "language", "origin", "created_at", "updated_at")
    list_filter = ("style_id", "origin", "language", ("owner", admin.RelatedOnlyFieldListFilter))
    search_fields = ("title",)
    readonly_fields = ("cost", "for_photos", "for_words", "one_at_a_time", "requests")
    exclude = ("selection", "edits", "copy", "brief", "notes", "writing_failures", "newsroom")       # shown above the form, in words and pictures
    inlines = [JobInline]

    def get_urls(self):
        return [path("styles/", self.admin_site.admin_view(self.styles_view), name="magazines_styles"),
                path("styles/<slug:look>/page.png", self.admin_site.admin_view(self.styles_page_view), name="magazines_styles_page"), *super().get_urls()]

    def styles_view(self, request):
        """Magazines > Styles: every text style, to be seen. They are changed in their files, never here."""
        if not self.has_view_permission(request):
            raise PermissionDenied
        if request.method not in ("GET", "HEAD"):
            return HttpResponseNotAllowed(["GET"])
        pages = type_styles.collections()
        look = request.GET.get("of", "")
        if look and look not in {p["slug"] for p in pages}:
            return redirect("admin:magazines_styles")
        return TemplateResponse(request, "admin/styles.html", self.admin_site.each_context(request) | {
            "title": "Styles", "opts": self.model._meta, "pages": pages, "look": look, "families": type_styles.families(),
            "sheet": type_styles.sheet(look) if look else type_styles.general()})

    def styles_page_view(self, request, look):
        """A page in the collection's type, drawn as for print."""
        from apps.lab import ruled
        from apps.lab.drafting import LabError

        if not self.has_view_permission(request):
            raise PermissionDenied
        try:
            picture = base64.b64decode(ruled.specimen(look)["image"])
        except LabError:
            return HttpResponse(status=404)
        return HttpResponse(picture, content_type="image/png", headers={"Cache-Control": "private, no-store"})

    # A magazine goes from here as from the site: its photographs and files with it, its costs kept with its collection.
    @staticmethod
    def why_kept(issue):
        if issue.jobs.filter(status__in=[Job.QUEUED, Job.RUNNING]).exists():
            return "It is being composed."
        return "A printed copy is on order." if holding(issue=issue) else ""

    def has_delete_permission(self, request, obj=None):
        return super().has_delete_permission(request, obj) and not (obj and self.why_kept(obj))

    def delete_model(self, request, obj):
        if obj.origin != "upload":                  # from a folder of this computer: its photographs are not ours to delete
            super().delete_model(request, obj)
            return
        payments.leave(issue=obj)
        delete_magazine(obj)

    def delete_queryset(self, request, queryset):
        for issue in Issue.objects.filter(pk__in=[i.pk for i in queryset]):
            if why := self.why_kept(issue):
                messages.warning(request, f"“{issue.title}” was kept. {why}")
            else:
                self.delete_model(request, issue)

    def get_queryset(self, request):        # counted apart, so that the costs are not counted once for every page
        spans = Unit.objects.filter(issue=OuterRef("pk")).order_by().values("issue").annotate(n=Sum("span")).values("n")
        return super().get_queryset(request).annotate(pages_made=Subquery(spans))

    @admin.display(description="Pages", ordering="pages_made")
    def pages(self, row):
        return row.pages_made or "Not made"

    @admin.display(description="Words rewritten one at a time, outside a job")
    def one_at_a_time(self, row):
        return exact(row.ai_single)

    @admin.display(description="Access", ordering="access")
    def paid(self, row):
        return show.chip(*ACCESS.get(row.access, (show.PLAIN, row.access)))

    @admin.display(description="Design", ordering="style_id")
    def design(self, row):
        return show.words(row.style_id)

    def panels(self, issue):
        from .services import issue_photos

        units, edits = list(issue.units.all()), issue.edits or {}
        photos, pins, chosen = edits.get("photos", {}), edits.get("pins", []), issue.selection or []
        found = show.photos_by_id(chosen)
        used = {p["asset_id"] for u in units for p in u.content["photos"].values()}
        latest = issue.revisions.defer("data").first()
        return [
            show.head(issue.title, " · ".join(t for t in (edition(issue.product), show.words(issue.style_id), show.words(issue.look)) if t),
                      show.pill(*ACCESS.get(issue.access, (show.PLAIN, issue.access))), show.page_picture(units[0], small=True) if units else None),
            show.note(show.BAD, "The magazine could not be made", issue.problem) if issue.problem else None,
            show.note(show.WARN, "Above the newsroom's target", f"Its AI cost {exact(issue.ai_all)}, more than the target of "
                      f"{exact(settings.AI_BUDGET['newsroom_target'] * 1_000_000)} a magazine. Nothing was stopped. Who spent it: "
                      + ", ".join(f"{who} {exact(n)}" for who, n in budget.by_role(issue)) + ".")
            if budget.over_target(issue.ai_all) else None,
            *(show.note(show.WARN, "Told to the customer", n) for n in issue.notes or []),
            show.note(show.WARN, "To be deleted", f"On {show.day(issue.deletes_on, '%d %B %Y')}, unless it is edited.") if issue.deletes_on else None,
            show.tiles(
                show.tile("Pages", sum(u.span for u in units), "menu_book"),
                show.tile("Photos", issue_photos(issue).count(), "photo_library", f"{len(used)} on the pages"),
                show.tile("AI cost", exact(issue.ai_all), "payments", f"{issue.ai_requests} requests"),
                show.tile("Changes by hand", len(edits.get("texts", [])) + len(photos) + len(pins), "edit", "words, photos and places"),
                show.tile("Version", latest.number, "history", latest.label, show.link(latest)) if latest else None),
            show.pictures("Pages", [{
                "src": show.page_picture(u, 0, small=True), "src2": show.page_picture(u, 1, small=True) if u.span > 1 else None, "span": u.span > 1,
                "title": f"Page{'s' if u.span > 1 else ''} {u.label}", "small": show.words(u.content.get("role")), "href": show.link(u)} for u in units]) if units else None,
            show.texts("What the customer told us", [*((q["ask"], a) for q in QUESTIONS if (a := pillars(issue.brief).get(q["id"]))),
                *((("The whole magazine" if role == "*" else f"In the chat of {show.words(role)}"), m.get("text", ""))
                  for role, said in (edits.get("told") or {}).items() for m in said)], "Nothing: the chats were left empty."),
            *newsroom(issue, units),
            show.texts("Texts we could not write or fit (not shown to the customer)", [
                (f"Pages {f.get('pages', '')} {f.get('slot', '')}".strip(), f.get("reason", "")) for f in issue.writing_failures]) if issue.writing_failures else None,
            show.changes(edits, issue.style_id, [{"role": u.content.get("role"), "kind": show.words(u.content.get("role")), "label": u.label,
                                                  "href": show.link(u), "instance": u.instance} for u in units], issue.cover),
            show.pictures("Photos chosen by the customer", [show.framed(pk, {}, found) for pk in chosen], f"{len(chosen)} chosen") if chosen else None,
            show.texts("Words we wrote", [("", t) for t in issue.copy.values() if isinstance(t, str)]) if issue.copy else None,
            show.facts("Settings", ("Story", "Written by us" if issue.story else "Written by the customer"),
                       ("Writing style", next((v["name"] for v in VOICES if v["id"] == issue.voice), issue.voice)), ("Language", issue.language),
                       ("Bar code on the cover", "Taken off" if edits.get("barcode") is False else "Yes"),
                       ("Captions on large photos", "Yes" if edits.get("captions") else "No"),
                       ("Order of the pages", "Changed by hand" if edits.get("order") else "Ours")),
            show.facts("Dates", ("Made", show.day(issue.created_at)), ("Last change", show.day(issue.updated_at)), ("Last used without an account", show.day(issue.seen_at)),
                       ("Warned about deletion", show.day(issue.warned_at)), ("Belongs to", str(issue.owner) if issue.owner_id else "A visitor without an account")),
        ]


def newsroom(issue, units):
    """What the newsroom decided for this magazine, to be read by a person: the Editor-in-Chief's red thread, the angle of
    every page beside its picture, and the notes sent to the Writer on the desk, each with who sent it and why."""
    kept = issue.newsroom or {}
    plan, desk = kept.get("plan") or {}, kept.get("desk") or []
    angles, by_role = plan.get("angles") or {}, plan.get("by_role") or {}
    pages = []
    for u in units:
        angle = angles.get(str(u.first_page)) or by_role.get(u.content.get("role") or "")
        if angle:
            pages.append({"src": show.page_picture(u, 0, small=True), "title": f"Page{'s' if u.span > 1 else ''} {u.label}",
                          "small": show.words(u.content.get("role")), "text": angle, "href": show.link(u)})
    labels = {str(u.first_page): u.label for u in units}
    return [
        show.note(show.PLAIN, f"The red thread, from the {'Author' if author.writes(issue) else 'Editor-in-Chief'}", plan["thread"]) if plan.get("thread") else None,
        show.pictures("The angle of every page", pages, f"{len(pages)} pages, each written from its own", lines=True) if pages else None,
        show.table(f"Notes on the desk, sent to the {'Author' if author.writes(issue) else 'Writer'}", ["From", "Page", "Place", "Why"],
                   [[show.cell(who), show.cell(labels.get(str(page), page)), show.cell(show.words(slot)), show.cell(why)]
                    for who, page, slot, why in desk], "No notes.") if desk else None,
    ]


@admin.register(Unit)
class UnitAdmin(show.OnlyShown, ModelAdmin):
    list_display = ("preview", "issue", "pages", "role")
    list_defer = ("instance",)
    list_display_links = ("preview", "issue")
    list_select_related = ("issue",)
    search_fields = ("issue__title",)

    def get_fieldsets(self, request, obj=None):
        return []               # everything stands in the dashboard

    @admin.display(description="Page")
    def preview(self, unit):
        return show.thumb(show.page_picture(unit, small=True))

    @admin.display(description="Number", ordering="first_page")
    def pages(self, unit):
        return unit.label

    @admin.display(description="Kind of page")
    def role(self, unit):
        return show.words(unit.content.get("role"))

    def panels(self, unit):
        content, drawn = unit.content, unit.instance
        photos, edited, empty, trim = content.get("photos", {}), content.get("edited", []), content.get("placeholder", {}), drawn["trim_mm"]
        found = show.photos_by_id(p["asset_id"] for p in photos.values())
        return [
            show.head(f"Page{'s' if unit.span > 1 else ''} {unit.label}", f"{unit.issue.title} · {show.words(content.get('role'))}", href=show.link(unit.issue)),
            show.tiles(
                show.tile("Photos", len(photos), "photo"),
                show.tile("Texts", len(content.get("texts", {})), "notes", f"{len(edited)} changed by hand"),
                show.tile("Page size", f"{trim['width']:g} × {trim['height']:g}", "straighten", f"plus {drawn['bleed_mm']:g} mm to be trimmed off", unit="mm"),
                show.tile("Places without words", len(empty), "edit_off", "sample text on the screen, empty in print", alert=bool(empty))),
            show.beside([show.pictures("How it looks", [
                {"src": show.page_picture(unit, half), "title": f"Page {unit.first_page + half}"} for half in range(unit.span)], large=True)], [
                show.texts("Words", [(show.words(slot) + (" · changed by hand" if slot in edited else ""), text) for slot, text in content.get("texts", {}).items()], "No words on this page."),
                show.pictures("Photos", [show.framed(p["asset_id"], p | {"text": f"Place: {show.words(slot)}"}, found) for slot, p in photos.items()], lines=True) if photos else None,
                show.facts("Details", ("Magazine", unit.issue.title, show.link(unit.issue)), ("Pages", unit.label), ("Design", show.words(drawn.get("style_id"))), ("Layout", show.words(drawn.get("template_id"))), ("Paper colour", show.colour(drawn.get("background"))),
                           ("Opens a chapter", "Yes" if content.get("chapter") else "No"))], broad=unit.span > 1),
        ]

    def get_urls(self):
        return [path("<uuid:pk>/picture/<int:half>/", self.admin_site.admin_view(self.picture_view), name="magazines_unit_picture"), *super().get_urls()]

    def picture_view(self, request, pk, half):
        from apps.rendering.images import MissingSource

        from . import services
        from .views import _picture

        if not self.has_view_permission(request):
            raise Http404
        try:
            paths = services.previews(get_object_or_404(Unit, pk=pk))[1]
        except (MissingSource, OSError) as exc:
            raise Http404 from exc
        if half >= len(paths):
            raise Http404
        response = _picture(services.small(paths[half]) if request.GET.get("size") == "small" else paths[half])
        response["Cache-Control"] = "private, no-cache"         # the address stays the same when the page changes
        return response


@admin.register(Revision)
class RevisionAdmin(show.OnlyShown, ModelAdmin):
    list_display = ("issue", "number", "label", "created_at")
    list_display_links = ("issue", "number")
    list_select_related = ("issue",)
    search_fields = ("issue__title", "label")
    fieldsets = [("Technical details", {"fields": ("issue", "number", "undo_to")})]

    def get_queryset(self, request):
        return super().get_queryset(request).defer("data")      # large, and only needed on the version's own page

    def panels(self, row):
        then, units = row.data.get("issue", {}), row.data.get("units", [])
        edits = then.get("edits") or {}
        return [
            show.head(row.label, f"Version {row.number} of “{row.issue.title}” · {show.day(row.created_at)}", href=show.link(row.issue)),
            show.tiles(
                show.tile("Pages", sum(u.get("span", 1) for u in units), "menu_book"),
                show.tile("Photos on them", len({p["asset_id"] for u in units for p in u["content"].get("photos", {}).values()}), "photo_library"),
                show.tile("Words changed", len(edits.get("texts", [])), "notes"),
                show.tile("Photos changed", len(edits.get("photos", {})), "crop")),
            show.sketches(units),
            show.changes(edits, then.get("style_id"), [{
                "role": u["content"].get("role"), "kind": show.words(u["content"].get("role")), "instance": u["instance"], "href": None,
                "label": f"{u['first_page']}–{u['first_page'] + u['span'] - 1}" if u.get("span", 1) > 1 else str(u["first_page"])} for u in units], then.get("cover")),
            show.facts("The magazine then", ("Title", then.get("title")), ("Edition", edition(then.get("product"))), ("Design", show.words(then.get("style_id"))),
                       ("Language", then.get("language")), ("Story", "Written by us" if then.get("story") else "Written by the customer"),
                       ("Undo goes back to", f"Version {row.undo_to}" if row.undo_to else "Nothing earlier")),
        ]


TONES = {"error": show.BAD, "serious": show.WARN, "warning": show.NEW}      # the worst first


@admin.register(Export)
class ExportAdmin(show.OnlyShown, ModelAdmin):
    list_display = ("issue", "download_name", "wanted", "pages", "checked", "revision", "created_at")
    list_display_links = ("issue", "download_name")
    list_select_related = ("issue",)
    actions_list = ["where"]
    list_filter = [("issue__owner", admin.RelatedOnlyFieldListFilter)]

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("issue__payments")

    @action(description="Countries where we print", url_path="countries", icon="public")
    def where(self, request):
        return redirect(reverse("admin:magazines_country_changelist"))

    @admin.display(description="Ordered as")
    def wanted(self, row):
        """A printed copy has to be made; with the PDF the customer goes to a print shop."""
        places = dict.fromkeys(names().get(p.country, p.country) for p in row.issue.payments.all() if p.printed and p.state == p.PAID)
        return show.chip(show.NEW, f"Print, {', '.join(places)}") if places else show.chip(show.PLAIN, "PDF only")
    fieldsets = [("Technical details", {"fields": ("issue", "filename", "revision")})]

    @admin.display(description="Pages")
    def pages(self, row):
        return row.report.get("facts", {}).get("pages", "-")

    @admin.display(description="Check")
    def checked(self, row):
        counts = row.report.get("counts", {})
        worst = next((s for s in TONES if counts.get(s)), None)
        return show.chip(TONES[worst], f"{sum(counts.values())} to look at") if worst else show.chip(show.OK, "No problems")

    def panels(self, row):
        report = row.report or {}
        counts, facts, total = report.get("counts", {}), report.get("facts", {}), sum(report.get("counts", {}).values())
        sizes = [line for b in facts.get("boxes_mm", []) for line in (
            ("Finished page", f"{b['trim_w']:g} × {b['trim_h']:g} mm"), ("With the edge to be trimmed off", f"{b['bleed_w']:g} × {b['bleed_h']:g} mm"),
            ("Sheet", f"{b['media_w']:g} × {b['media_h']:g} mm"))]
        return [
            show.head(row.download_name, f"Print file of “{row.issue.title}” · {show.day(row.created_at)}",
                      show.pill(show.WARN, "Has remarks", "warning") if total else show.pill(show.OK, "No problems", "check_circle"), href=show.link(row.issue)),
            show.tiles(
                show.tile("Pages", facts.get("pages", "-"), "menu_book", f"{facts['pages_with_ink']} with something on them" if "pages_with_ink" in facts else ""),
                show.tile("File", facts.get("file_mb", "-"), "draft", unit="MB"),
                show.tile("Remarks", total, "fact_check", alert=bool(total)),
                show.tile("Version", row.revision, "history", "of the magazine")),
            show.parts("Remarks by weight", [("Errors", counts.get("error", 0), show.BAD), ("Serious", counts.get("serious", 0), show.WARN),
                                             ("Warnings", counts.get("warning", 0), show.NEW)], "No remarks."),
            show.facts("Sizes", *sizes, ("Photo quality wanted", f"{facts['ppi_target']:g} PPI" if "ppi_target" in facts else ""),
                       ("Poor below", f"{facts['ppi_serious']:g} PPI" if "ppi_serious" in facts else "")),
            {"type": "findings", "title": "Remarks", "wide": True,
             "rows": [f | {"tone": TONES.get(f["severity"], show.PLAIN), "severity": show.words(f["severity"])} for f in report.get("findings", [])]},
            show.chips("Fonts in the file", [f["name"].split("+")[-1] + ("" if f["embedded"] else " (missing)") for f in facts.get("fonts", [])], "Not recorded."),
            show.chips("Colours of the photos", facts.get("image_colour_spaces", []), "Not recorded."),
        ]


@admin.register(AdmittedPhoto)
class AdmittedPhotoAdmin(ModelAdmin):
    list_display = ("issue", "sha256")
    list_select_related = ("issue",)


@admin.register(MissedSearch)
class MissedSearchAdmin(show.OnlyShown, ModelAdmin):
    """What to add to config/meanings.json: the words people searched for in vain."""
    list_display = ("text", "count", "now", "first_at", "last_at")
    search_fields = ("text",)
    fields = ("text", "count", "now", "first_at", "last_at")

    @admin.display(description="Finds now")
    def now(self, row):
        from .search import answers

        found = answers(row.text)
        return show.chip(show.OK, found[0]["name"]) if found else show.chip(show.WARN, "Nothing")


@admin.register(Country)
class CountryAdmin(ModelAdmin):
    """Tick the countries where a printed magazine can be ordered, and save. Everywhere else customers are offered the PDF alone."""
    list_display = ("name", "code", "prints")
    list_editable = ("prints",)
    list_filter = ("prints",)
    search_fields = ("name", "code")
    readonly_fields = ("name", "code")
    list_per_page = 300

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
