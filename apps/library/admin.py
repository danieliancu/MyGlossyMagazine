from django.contrib import admin
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path
from unfold.admin import ModelAdmin

from apps.access import show

from .importer import derived_path, working_copy
from .models import Photo


@admin.register(Photo)
class PhotoAdmin(show.Shown, ModelAdmin):
    list_display = ("picture", "called", "pixels", "weight", "origin", "captured_at", "state")
    list_display_links = ("picture", "called")
    list_filter = ("origin", "missing")
    search_fields = ("original_name", "rel_path", "caption")
    readonly_fields = ("rel_path", "folder", "dhash")       # measured or written by the site: only the words are for people
    fieldsets = [(None, {"fields": ("caption",)}), ("Technical details", {"classes": ["collapse"], "fields": readonly_fields})]

    def has_add_permission(self, request):
        return False

    @admin.display(description="Photo")
    def picture(self, photo):
        return show.thumb(show.picture(photo))

    @admin.display(description="Name", ordering="original_name")
    def called(self, photo):
        return photo.name

    @admin.display(description="Pixels", ordering="width")
    def pixels(self, photo):
        return f"{photo.width:,} × {photo.height:,}"

    @admin.display(description="File", ordering="file_size")
    def weight(self, photo):
        return show.size(photo.file_size)

    def condition(self, photo):
        return (show.BAD, photo.error) if photo.error else (show.WARN, "File missing") if photo.missing else (show.OK, "Good")

    @admin.display(description="State")
    def state(self, photo):
        return show.chip(*self.condition(photo))

    def panels(self, photo):
        from apps.analysis.admin import marks, seen
        from apps.analysis.models import PhotoAnalysis

        analysis = PhotoAnalysis.objects.filter(sha256=photo.sha256, state=PhotoAnalysis.DONE).order_by("-finished_at").first() if photo.sha256 else None
        data = analysis.data if analysis else {}
        spots = marks(data) or [{"kind": "focus", "label": "Centre of interest", "style": f"left:{photo.focus_x:.1%};top:{photo.focus_y:.1%}"}]
        return [
            show.head(photo.name, photo.caption or "No caption", show.pill(*self.condition(photo))),
            show.tiles(
                show.tile("Resolution", f"{photo.width * photo.height / 1e6:.1f}", "high_res", f"{photo.width:,} × {photo.height:,} pixels", unit="MP"),
                show.tile("Shape", "Landscape" if photo.width > photo.height else "Portrait" if photo.width < photo.height else "Square", "crop"),
                show.tile("File", show.size(photo.file_size), "draft"),
                show.tile("Seen by the AI", "Yes" if analysis else "No", "image_search", "Open the analysis" if analysis else "", show.link(analysis) if analysis else None)),
            show.beside([None if photo.error else show.marked("The photo", show.picture(photo, large=True), spots),
                         show.facts("Measured here", ("Taken", show.day(photo.captured_at) or "Not recorded"), ("Sharpness", f"{photo.sharpness:.0f}"), ("Contrast", f"{photo.contrast:.0f}"),
                                    ("Came from", "A folder on this computer" if photo.origin == Photo.FOLDER else "Uploaded"))], seen(data)),
        ]

    def get_urls(self):
        return [path("<uuid:pk>/picture/", self.admin_site.admin_view(self.picture_view), name="library_photo_picture"), *super().get_urls()]

    def picture_view(self, request, pk):
        from apps.magazines.views import _picture

        if not self.has_view_permission(request):
            raise Http404
        photo = get_object_or_404(Photo, pk=pk)
        return _picture(working_copy(photo.pk) if request.GET.get("size") == "large" else derived_path(photo.pk, "thumb"))
