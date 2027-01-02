"""AI > Newsroom: the Newsroom Dashboard. One page, not a list of rows: a line for every magazine with a dot for each
member of the newsroom, and, opened, a card for each of them beside the magazine's pages."""
from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from django.template.response import TemplateResponse
from django.urls import path
from unfold.admin import ModelAdmin

from apps.access import show
from apps.access.money import with_costs
from apps.magazines import author
from apps.magazines.models import Issue

from . import dashboard
from .models import Checkpoint

SHOWN = 40          # magazines on the dashboard, the latest first


@admin.register(Checkpoint)
class NewsroomAdmin(show.OnlyShown, ModelAdmin):
    def get_urls(self):
        return [path("magazine/<uuid:pk>/", self.admin_site.admin_view(self.magazine_view), name="newsroom_magazine"), *super().get_urls()]

    def _context(self, request, title):
        return self.admin_site.each_context(request) | {"title": title, "opts": self.model._meta, "team": dashboard.team()}

    def changelist_view(self, request, extra_context=None):
        if not self.has_view_permission(request):
            raise PermissionDenied
        large = [f for f in Issue.LARGE if f not in ("writing_failures", "newsroom")]
        issues = list(with_costs(Issue.objects.defer(*large).order_by("-updated_at"))[:SHOWN])
        known = dashboard.gather(issues)
        rows = [dashboard.row(i, known[i.pk]) for i in issues]
        return TemplateResponse(request, "admin/newsroom.html", self._context(request, "Newsroom") | {"rows": rows} | (extra_context or {}))

    def magazine_view(self, request, pk):
        if not self.has_view_permission(request):
            raise PermissionDenied
        issue = get_object_or_404(with_costs(Issue.objects.all()), pk=pk)
        known = dashboard.gather([issue])[issue.pk]
        pages, one = known["pages"], dashboard.row(issue, known)
        single = author.writes(issue)
        if single:                                  # its own newsroom: nobody plans apart from the author
            one["roles"] = [r for r in one["roles"] if r["role"] != "Editor-in-Chief"]
        return TemplateResponse(request, "admin/newsroom.html", self._context(request, f"Newsroom: {issue.title}") | {
            "one": one, "team": dashboard.team(single), "pages": pages,
            "spreads": dashboard.spreads(pages), "production": dashboard.production(issue, pages)})
