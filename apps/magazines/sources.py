"""Where photographs come from. The browser opens all of them, so the application never signs in anywhere itself."""
import json
from functools import lru_cache

from django.conf import settings

from .collections import collections


@lru_cache(maxsize=1)
def sources():
    return {s["id"]: s for s in json.loads(settings.SOURCES_FILE.read_text("utf-8"))}


def site(request):
    """For the menu and the footer, which stand on every page."""
    return {"all_sources": sources().values(), "collections": collections()}
