from django.contrib import admin
from unfold.admin import ModelAdmin, TabularInline

from apps.access.models import AICost
from apps.access.money import exact, with_costs

from .models import Job


class Costs:
    """Columns with what the AI cost, for jobs and for magazines."""

    def get_queryset(self, request):
        return with_costs(super().get_queryset(request))

    def get_fieldsets(self, request, obj=None):         # the costs first, above the long list of fields
        costs, names = self.readonly_fields if obj else (), self.get_fields(request, obj)
        rest = (None, {"fields": [n for n in names if n not in self.readonly_fields]})
        return [("AI cost", {"fields": costs}), rest] if costs else [rest]

    @admin.display(description="AI cost", ordering="ai_all")
    def cost(self, row):
        return exact(row.ai_all, row.ai_estimated)

    @admin.display(description="Looking at photos", ordering="ai_photo")
    def for_photos(self, row):
        return exact(row.ai_photo)

    @admin.display(description="Writing", ordering="ai_text")
    def for_words(self, row):
        return exact(row.ai_text)

    @admin.display(description="AI requests", ordering="ai_requests")
    def requests(self, row):
        return row.ai_requests


class ReadOnly(TabularInline):
    extra, can_delete, show_change_link = 0, False, True

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class CostInline(ReadOnly):
    """Every AI request of this job."""
    model = AICost
    fields = ("created_at", "purpose", "model", "state", "cost", "input_tokens", "output_tokens")
    readonly_fields = fields

    @admin.display(description="Cost")
    def cost(self, row):
        return exact(0 if row.state == AICost.RELEASED else row.micro_usd)


class JobInline(Costs, ReadOnly):
    """Every time this magazine was made, with what that cost."""
    model = Job
    fields = ("created_at", "kind", "status", "cost", "for_photos", "for_words", "requests")
    readonly_fields = fields

    def get_fieldsets(self, request, obj=None):
        return [(None, {"fields": self.fields})]


@admin.register(Job)
class JobAdmin(Costs, ModelAdmin):
    list_display = ("created_at", "kind", "issue", "status", "cost", "for_photos", "for_words", "requests", "stage", "finished_at")
    list_filter = ("kind", "status")
    list_select_related = ("issue",)
    readonly_fields = ("cost", "for_photos", "for_words", "requests")
    inlines = [CostInline]
