"""Where photographs come from. The browser opens all of them, so the application never signs in anywhere itself."""
import json
from functools import lru_cache

from django.conf import settings

from .collections import collections, menu


@lru_cache(maxsize=1)
def sources():
    return {s["id"]: s for s in json.loads(settings.SOURCES_FILE.read_text("utf-8"))}


def local_folders():
    """(magazine or None, folder name) for every folder in the import root that has not been removed."""
    from apps.library.watcher import magazine_folders

    from .models import Issue

    issues = {i.folder: i for i in Issue.objects.filter(origin="folder").order_by("created_at")}
    return [(issues.get(f.name), f.name) for f in magazine_folders() if not (f.name in issues and issues[f.name].hidden)]


def magazine_count(request):
    """As many as the rows of My Magazines. A new visitor has none, and no session is started to find that out."""
    from apps.access.owners import is_local, own_issues

    mine = own_issues(request).count() if request.user.is_authenticated or "owner" in request.session else 0
    return mine + (len(local_folders()) if is_local(request) else 0)


def site(request):
    """For the menu and the footer, which stand on every page."""
    return {"all_sources": sources().values(), "collections": collections(), "menu": menu(), "my_count": magazine_count(request)}
