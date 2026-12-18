"""What the search in the menu can find. The browser gets the whole list once and looks through it while one types."""
import json
from functools import lru_cache

from django.conf import settings
from django.http import JsonResponse
from django.urls import reverse

from .collections import collections, everyone
from .sources import own_magazines


@lru_cache(maxsize=1)
def _words():
    return json.loads((settings.BASE_DIR / "config" / "search.json").read_text("utf-8"))


@lru_cache(maxsize=1)
def _public():
    """[{group, name, href, words: what else people call it, text: the line under the name}]"""
    words = _words()
    found = [{"group": group["name"], "name": page["name"], "href": reverse("collection", args=[page["slug"]]),
              "words": words["keywords"].get(page["slug"], ""), "text": page["intro"]}
             for group in collections() for page in group["pages"]]
    found += [{"group": "By Person", "name": shelf["name"], "href": reverse("someone", args=[who]),
               "words": words["people"].get(who, ""), "text": shelf["words"]} for who, shelf in everyone().items()]
    return found + [page | {"text": ""} for page in words["pages"]]


def _own(request):
    """The visitor's own magazines."""
    return [{"group": "My Magazines", "name": issue.title, "href": reverse("magazine", args=[issue.pk]), "words": "", "text": ""}
            for issue, _ in own_magazines(request) if issue]


def index(request):
    reply = JsonResponse({"entries": _own(request) + _public()})
    reply["Cache-Control"] = "private, no-store"           # it holds the titles of somebody's own magazines
    return reply
