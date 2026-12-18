"""Callbacks for the admin theme (settings.UNFOLD)."""
from django.conf import settings


def environment(request):
    """A badge next to the name, so nobody mistakes the local admin for the live one."""
    return ["Development", "warning"] if settings.DEBUG else None
