from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import PhotoAnalysis


@admin.register(PhotoAnalysis)
class PhotoAnalysisAdmin(ModelAdmin):
    list_display = ("issue", "model", "version", "state", "attempts", "finished_at")
    list_filter = ("state", "model")
