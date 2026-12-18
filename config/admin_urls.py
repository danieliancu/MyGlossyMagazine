"""The addresses of the administration subdomain: nothing but the Django admin."""
from django.contrib import admin
from django.urls import path

admin.site.site_header = admin.site.site_title = "MyGlossyMagazine admin"
admin.site.index_title = "Magazines, photos, jobs and costs"

urlpatterns = [path("", admin.site.urls)]
