from django.contrib import admin
from unfold.admin import ModelAdmin

from apps.access.money import exact
from apps.jobs.admin import Costs, JobInline

from .models import AdmittedPhoto, Export, Issue, Revision, Unit


@admin.register(Issue)
class IssueAdmin(Costs, ModelAdmin):
    list_display = ("title", "cost", "for_photos", "for_words", "requests", "style_id", "look", "language", "origin", "created_at", "updated_at")
    list_filter = ("style_id", "origin", "language")
    search_fields = ("title",)
    readonly_fields = ("cost", "for_photos", "for_words", "one_at_a_time", "requests")
    inlines = [JobInline]

    @admin.display(description="Words rewritten one at a time, outside a job")
    def one_at_a_time(self, row):
        return exact(row.ai_single)


@admin.register(Unit)
class UnitAdmin(ModelAdmin):
    list_display = ("issue", "label")
    list_select_related = ("issue",)


admin.site.register(Revision, ModelAdmin)
admin.site.register(Export, ModelAdmin)
admin.site.register(AdmittedPhoto, ModelAdmin)
