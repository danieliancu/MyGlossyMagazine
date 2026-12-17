"""The magazines by occasion, theme and style: the menu, and a page of its own for each, from config/collections.json."""
import json
from functools import lru_cache

from django.conf import settings


@lru_cache(maxsize=1)
def collections():
    return json.loads((settings.BASE_DIR / "config" / "collections.json").read_text("utf-8"))


def find(slug):
    """(group, page), or None"""
    return next(((group, page) for group in collections() for page in group["pages"] if page["slug"] == slug), None)
