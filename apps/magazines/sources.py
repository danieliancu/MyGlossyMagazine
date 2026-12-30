"""Where photographs come from. The browser opens all of them, so the application never signs in anywhere itself."""
import json
from functools import lru_cache

from django.conf import settings
from django.urls import reverse
from django.utils.functional import SimpleLazyObject

from .collections import collections, everyone, menu
from .countries import places
from .legal import PAGES, company
from .products import catalogue
from .seo import seo


@lru_cache(maxsize=1)
def sources():
    return {s["id"]: s for s in json.loads(settings.SOURCES_FILE.read_text("utf-8"))}


def local_folders():
    """(magazine or None, folder name) for every folder in the import root that has not been removed."""
    from apps.library.watcher import magazine_folders

    from .models import Issue

    issues = {i.folder: i for i in Issue.objects.filter(origin="folder").order_by("created_at")}
    return [(issues.get(f.name), f.name) for f in magazine_folders() if not (f.name in issues and issues[f.name].hidden)]


def own_magazines(request):
    """[(magazine or None, name)], as My Magazines lists them. A new visitor has none, and no session is started to find that out."""
    from apps.access.owners import is_local, own_issues

    # on every page, so only what is shown of them
    mine = own_issues(request).only("title") if request.user.is_authenticated or "owner" in request.session else []
    return [(issue, issue.title) for issue in mine] + [
        (issue, issue.title if issue else name) for issue, name in (local_folders() if is_local(request) else [])]


def _print_open():
    """Whether printed copies are really on sale: then the site stops saying that they are coming."""
    from apps.orders.offers import on_sale, samples

    return not samples() and all(on_sale(p.id) for p in catalogue().products)


def site(request):
    """For the menu and the footer, which stand on every page."""
    from apps.access.models import name_of
    from apps.orders.payments import provider

    mine, match, words = own_magazines(request), request.resolver_match, seo(request)
    return {"shown_as": SimpleLazyObject(lambda: name_of(request.user)), "my_place": SimpleLazyObject(lambda: reverse("account") if request.user.is_authenticated else reverse("home") + "#magazines"),      # the admin has neither
            "back": request.path if match and (words is None or match.url_name == "new") else "",      # after signing in: only to what one was working on
            "all_sources": sources().values(), "collections": collections(), "menu": menu(), "everyone": everyone(), "my_count": len(mine), "my_magazines": mine,
            "company": company(), "legal_pages": PAGES, "seo": words,
            "kept": {"hours": round(settings.GUEST_PROJECT_HOURS), "months": round(settings.ACCOUNT_PROJECT_MONTHS), "warning": settings.DELETE_WARNING_DAYS,
                     "searches": settings.MISSED_SEARCH_DAYS, "files": round(settings.PRINT_FILE_DAYS)},
            "pdf_price": catalogue().pdf_price, "print_places": SimpleLazyObject(places), "print_open": SimpleLazyObject(_print_open), "pay_open": provider() == "stripe"}
