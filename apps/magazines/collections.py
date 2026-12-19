"""The magazines by occasion, theme and style: the menu, and a page of its own for each, from config/collections.json."""
import json
from functools import lru_cache

from django.conf import settings


@lru_cache(maxsize=1)
def collections():
    return json.loads((settings.BASE_DIR / "config" / "collections.json").read_text("utf-8"))


@lru_cache(maxsize=1)
def _menu():
    return json.loads((settings.BASE_DIR / "config" / "menu.json").read_text("utf-8"))


def href(link):
    """A link of config/menu.json: "for/partner" leads to a shelf for someone, anything else to a magazine's page."""
    return f"/magazines/{link}/"


def menu():
    """The doors of the menu, each with its columns of links, or a single link (Christmas). A link to a magazine knows its
    cover, one to a shelf for someone the magazines on it: static/site.js shows them at the right of the panel."""
    def link(name, to):
        who = to.removeprefix("for/")
        return {"name": name, "href": href(to)} | ({"holds": " ".join(href(slug) for slug in someone(who)["slugs"])} if who != to else
                                                   {"cover": f"covers/{find(to)[1]['design']}/{to}.webp"})
    return [{"name": door["name"], "href": href(door["link"])} if "link" in door else
            {"name": door["name"], "columns": [{"name": c["name"], "links": [link(*pair) for pair in c["links"]]} for c in door["columns"]]}
            for door in _menu()["menu"]]


def someone(who):
    """A shelf of magazines for one kind of person, or None."""
    return _menu()["someone"].get(who)


def everyone():
    return _menu()["someone"]


def find(slug):
    """(group, page), or None"""
    return next(((group, page) for group in collections() for page in group["pages"] if page["slug"] == slug), None)
