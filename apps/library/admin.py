from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import Photo


admin.site.register(Photo, ModelAdmin)
