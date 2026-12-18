from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import AdmittedPhoto, Export, Issue, Revision, Unit


@admin.register(Issue)
class IssueAdmin(ModelAdmin):
    list_display = ("title", "style_id", "look", "language", "origin", "created_at", "updated_at")
    list_filter = ("style_id", "origin", "language")
    search_fields = ("title",)


@admin.register(Unit)
class UnitAdmin(ModelAdmin):
    list_display = ("issue", "label")
    list_select_related = ("issue",)


admin.site.register(Revision, ModelAdmin)
admin.site.register(Export, ModelAdmin)
admin.site.register(AdmittedPhoto, ModelAdmin)
