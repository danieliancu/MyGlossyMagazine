"""What the search in the menu can find. Which of it answers a question is decided in semantic.py."""
import json
import re
from datetime import timedelta
from functools import lru_cache

from django.conf import settings
from django.db.models import F
from django.http import HttpResponse, JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.access import limits

from .collections import collections, everyone
from .models import MissedSearch
from .semantic import find, plain, prepared
from .sources import own_magazines


@lru_cache(maxsize=1)
def _words():
    return json.loads((settings.BASE_DIR / "config" / "search.json").read_text("utf-8"))


@lru_cache(maxsize=1)
def _public():
    """[{group, name, href, words: what else people call it, text: the line under the name}]"""
    words = _words()
    found = [{"group": group["name"], "name": page["name"], "href": reverse("collection", urlconf="config.urls", args=[page["slug"]]),
              "words": words["keywords"].get(page["slug"], ""), "text": page["intro"]}
             for group in collections() for page in group["pages"]]
    found += [{"group": "By Person", "name": shelf["name"], "href": reverse("someone", urlconf="config.urls", args=[who]),
               "words": words["people"].get(who, ""), "text": shelf["words"]} for who, shelf in everyone().items()]
    return [prepared(entry) for entry in found + [page | {"text": ""} for page in words["pages"]]]


def _own(request):
    """The visitor's own magazines: never an answer, but their titles are not to be kept as words nobody found."""
    return [prepared({"group": "My Magazines", "name": issue.title, "href": reverse("magazine", args=[issue.pk]), "words": "", "text": ""})
            for issue, _ in own_magazines(request) if issue]


def index(request):
    """The answers to ?q=, the best first; without a question, everything there is. The visitor's own magazines are not in
    it: they are under My Magazines."""
    question, entries = request.GET.get("q"), _public()
    reply = JsonResponse({"entries": [{k: e[k] for k in ("group", "name", "href", "text")} for e in (entries if question is None else find(question, entries))]})
    reply["Cache-Control"] = "private, no-store"           # a question is nobody else's business
    return reply


MOST_MISSED = 2000             # different searches that are kept


def answers(question):
    """The public pages that answer a question; the admin shows whether a missed one is found by now."""
    return find(question, _public())


@csrf_exempt                   # no cookie is needed to search, and nothing but a counter changes
@require_POST
def missed(request):
    """The browser tells which search found nothing, once somebody has stopped typing. Only the words are kept, never who
    asked; what looks like an email address or a phone number is not kept at all."""
    asked = request.POST.get("q", "")[:60]
    text = plain(asked)
    if len(text) < 3 or "@" in asked or len(re.findall(r"\d", asked)) > 5 or find(asked, _own(request) + _public()):
        return HttpResponse(status=204)
    if limits.often(request, "missed", settings.MISSED_SEARCHES_PER_HOUR):
        return HttpResponse(status=204)
    if MissedSearch.objects.filter(text=text).exists() or MissedSearch.objects.count() < MOST_MISSED:
        MissedSearch.objects.get_or_create(text=text)
        MissedSearch.objects.filter(text=text).update(count=F("count") + 1, last_at=timezone.now())
    return HttpResponse(status=204)


def forget_old():
    MissedSearch.objects.filter(last_at__lt=timezone.now() - timedelta(days=settings.MISSED_SEARCH_DAYS)).delete()
