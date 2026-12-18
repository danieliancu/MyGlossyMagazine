"""Through an ngrok tunnel in development there is one address only, so the admin answers there at /admin/."""
from django.contrib import admin
from django.urls import path

from . import admin_urls  # noqa: F401  (the admin's titles)
from .urls import urlpatterns as site

urlpatterns = [path("admin/", admin.site.urls), *site]
