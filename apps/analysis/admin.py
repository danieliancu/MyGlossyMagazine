from django.contrib import admin
from unfold.admin import ModelAdmin

from apps.access import show
from apps.library.models import Photo

from .models import PhotoAnalysis


def marks(data):
    """Where the AI saw something, over the photograph. It measures from 0 to 1000."""
    rows = [{"kind": "face" if z["kind"] == "face" else "box", "label": show.words(z["kind"]), "style":
             f"left:{z['x1'] / 1000:.1%};top:{z['y1'] / 1000:.1%};width:{(z['x2'] - z['x1']) / 1000:.1%};height:{(z['y2'] - z['y1']) / 1000:.1%}"}
            for z in data.get("protect", [])]
    if focus := data.get("focus"):
        rows.append({"kind": "focus", "label": "Centre of interest", "style": f"left:{focus['x'] / 1000:.1%};top:{focus['y'] / 1000:.1%}"})
    return rows


def seen(data):
    """What the AI said about a photograph, for this page and for the photograph's own."""
    if not data or data.get("error"):
        return []
    return [show.scores("Marks from the AI", [("Deserves a place in a magazine", data.get("relevance")), ("Good for a cover", data.get("cover_score"))]),
            show.chips("Tags", data.get("tags", []), "No tags."),
            show.texts("What it saw", [("Subject", data.get("subject")), ("Place", data.get("setting")), ("Description", data.get("description")),
                                       ("Suggested caption", data.get("caption"))])]


@admin.register(PhotoAnalysis)
class PhotoAnalysisAdmin(show.OnlyShown, ModelAdmin):
    list_display = ("picture", "subject", "issue", "status", "for_cover", "attempts", "finished_at")
    list_display_links = ("picture", "subject")
    list_filter = ("state", "model")
    list_select_related = ("issue",)

    def get_fieldsets(self, request, obj=None):
        return []               # everything stands in the dashboard

    def get_changelist(self, request, **kwargs):
        class WithPhotos(super().get_changelist(request, **kwargs)):
            def get_results(self, request):                 # the photographs of the rows shown, all at once
                super().get_results(request)
                self.result_list = list(self.result_list)
                found = {}
                for p in Photo.objects.filter(sha256__in={r.sha256 for r in self.result_list}):
                    found.setdefault((p.sha256, p.folder), p)
                    found.setdefault(p.sha256, p)
                for r in self.result_list:
                    r.pictured = found.get((r.sha256, str(r.issue_id))) or found.get(r.sha256)
        return WithPhotos

    def photo(self, row):
        if hasattr(row, "pictured"):
            return row.pictured
        same = Photo.objects.filter(sha256=row.sha256)
        return same.filter(folder=str(row.issue_id)).first() or same.first()

    @admin.display(description="Photo")
    def picture(self, row):
        photo = self.photo(row)
        return show.thumb(show.picture(photo)) if photo else "Photo removed"

    @admin.display(description="What it saw")
    def subject(self, row):
        return row.data.get("subject") or row.data.get("error") or "-"

    @admin.display(description="Status", ordering="state")
    def status(self, row):
        return show.state_chip(row.state)

    @admin.display(description="Good for a cover")
    def for_cover(self, row):
        return f"{row.data['cover_score']:g} / 10" if "cover_score" in row.data else "-"

    def panels(self, row):
        photo, data = self.photo(row), row.data or {}
        return [
            show.head(data.get("subject") or "Photo analysis", f"For the magazine “{row.issue.title}”", show.state_pill(row.state), href=show.link(row.issue)),
            show.note(show.BAD, "Why it failed", data["error"]) if data.get("error") else None,
            show.beside([show.marked("Seen in the photo", show.picture(photo, large=True), marks(data)) if photo else
            show.note(show.WARN, "The photo is no longer here", "It was removed after the AI looked at it."),
                show.facts("The request", ("Photo", photo.name, show.link(photo)) if photo else None, ("Asked", show.day(row.started_at)),
                       ("Took", show.span((row.finished_at - row.started_at).total_seconds()) if row.finished_at else "Not finished"), ("Tries", row.attempts),
                       ("Size sent to the AI", f"{data['px']} px on the long side" if data.get("px") else ""), ("Model", row.model))], seen(data)),
        ]
