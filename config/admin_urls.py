"""The addresses of the administration subdomain: the Django admin, and the layout lab at /lab/ (docs/laborator-layout.md)."""
from django.contrib import admin
from django.http import HttpResponse
from django.urls import include, path

from apps.access import limits

admin.site.site_header = admin.site.site_title = "Chique Magazine admin"
admin.site.index_title = "Magazines, photos, jobs and costs"

TRIES = 10          # wrong passwords from one address in an hour; after them nobody signs in from there until the next hour


def guarded(sign_in):
    """The admin's sign-in, closed for a while after many wrong passwords: here a password opens every magazine and order."""
    def login(request, extra_context=None):
        if request.method != "POST":
            return sign_in(request, extra_context)
        if limits.refused_often(request, "admin-login", TRIES):
            return HttpResponse("Too many wrong passwords. Please try again in an hour.", status=429, content_type="text/plain; charset=utf-8")
        response = sign_in(request, extra_context)
        if response.status_code == 200:                 # the form again: the name or the password was wrong
            limits.failed(request, "admin-login")
        return response
    return login


admin.site.login = guarded(admin.site.login)            # everywhere the admin answers: here and through a tunnel

urlpatterns = [path("lab/", include("apps.lab.urls")), path("", admin.site.urls)]
