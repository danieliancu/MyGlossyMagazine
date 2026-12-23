"""The addresses of the administration subdomain: the Django admin, and the layout lab at /lab/ (docs/laborator-layout.md)."""
from django.contrib import admin
from django.urls import include, path

admin.site.site_header = admin.site.site_title = "Chique Magazine admin"
admin.site.index_title = "Magazines, photos, jobs and costs"

urlpatterns = [path("lab/", include("apps.lab.urls")), path("", admin.site.urls)]
