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
        issues = with_costs(Issue.objects.order_by("-updated_at"))[:SHOWN]
        rows = [dashboard.row(i) for i in issues]
        return TemplateResponse(request, "admin/newsroom.html", self._context(request, "Newsroom") | {"rows": rows} | (extra_context or {}))

    def magazine_view(self, request, pk):
        if not self.has_view_permission(request):
            raise PermissionDenied
        issue = get_object_or_404(with_costs(Issue.objects.all()), pk=pk)
        pages = dashboard._pages(issue)
        return TemplateResponse(request, "admin/newsroom.html", self._context(request, f"Newsroom: {issue.title}") | {
            "one": dashboard.row(issue) | {"roles": dashboard.roles(issue, issue.ai_all or 0, pages=pages)}, "pages": pages,
            "spreads": dashboard.spreads(pages), "production": dashboard.production(issue, pages)})
