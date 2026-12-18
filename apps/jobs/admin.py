from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import Job


@admin.register(Job)
class JobAdmin(ModelAdmin):
    list_display = ("kind", "issue", "status", "stage", "progress", "created_at", "finished_at")
    list_filter = ("kind", "status")
