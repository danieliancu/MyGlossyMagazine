"""Where photographs come from. The browser opens all of them, so the application never signs in anywhere itself."""
import json
from functools import lru_cache

from django.conf import settings
from django.utils.functional import SimpleLazyObject

from apps.layouts import registry


@lru_cache(maxsize=1)
def sources():
    return {s["id"]: s for s in json.loads(settings.SOURCES_FILE.read_text("utf-8"))}


def site(request):
    """For the footer, which stands on every page."""
    return {"all_sources": sources().values(),
            "all_designs": SimpleLazyObject(lambda: sorted(registry.designs().values(), key=lambda d: (d.order, d.name)))}
