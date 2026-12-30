"""Sharing a magazine: a link that shows it to leaf through from its cover, as printed, and that its owner can take back."""
import io
import re
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest
from django.test import Client
from PIL import Image

from apps.library.expiry import delete_magazine
from apps.magazines import services, sharing
from apps.magazines.models import Issue

from .test_acceptance import make

pytestmark = pytest.mark.django_db


def test_the_magazine_is_shared_with_a_link_that_shows_nothing_else(client):
    issue, stranger = make(client), Client()
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert 'aria-label="Share magazine"' in page and "Share your magazine" in page and "can leaf through the whole magazine" in page and "stay private" not in page and not Issue.objects.get().share     # no link before it is asked for

    assert client.get(f"/magazine/{issue.pk}/share/").status_code == 405
    assert stranger.post(f"/magazine/{issue.pk}/share/").status_code == 404 and not Issue.objects.get().share
    changed = Issue.objects.get().updated_at
    told = client.post(f"/magazine/{issue.pk}/share/").json()
    assert told == client.post(f"/magazine/{issue.pk}/share/").json()                    # the same link every time
    issue = Issue.objects.get()
    assert len(issue.share) >= 20 and issue.updated_at == changed                       # sharing is no change to the magazine
    address = f"http://testserver/cover/{issue.share}/"
    assert told["address"] == address
    query = lambda name: {k: v[0] for k, v in parse_qs(urlsplit(told["to"][name]).query).items()}
    assert query("facebook") == {"u": address} and query("x")["url"] == address and address in query("whatsapp")["text"]
    assert query("pinterest")["url"] == address and query("pinterest")["media"] == f"http://testserver{told['picture']}"
    assert address in query("email")["body"] and "+" not in told["to"]["email"]

    seen = stranger.get(f"/cover/{issue.share}/").content.decode()
    assert str(issue.pk) not in seen and "noindex" in seen and 'href="/magazines/">Make your own magazine' in seen
    pages = re.search(r'data-pages="([^"]+)"', seen).group(1).split()
    assert len(pages) == issue.page_count and all(f"/cover/{issue.share}/page/" in p for p in pages)
    first = stranger.get(pages[0])                                                          # the cover, to leaf on from
    assert first["Content-Type"] == "image/jpeg" and "public" in first["Cache-Control"]
    assert stranger.get(pages[0].replace(issue.share, "wrong")).status_code == 404
    meta = {k: unescape(v) for k, v in re.findall(r'<meta (?:property|name)="([^"]+)" content="([^"]*)"', seen)}
    assert meta["og:title"] == "Summer" and meta["og:url"] == address and meta["twitter:card"] == "summary_large_image"
    for url, size in ((meta["og:image"], (1200, 630)), (f"http://testserver{told['picture']}", (1080, 1350))):
        reply = stranger.get(urlsplit(url).path)
        assert reply["Content-Type"] == "image/jpeg" and "public" in reply["Cache-Control"]
        assert Image.open(io.BytesIO(b"".join(reply.streaming_content))).size == size
    assert stranger.get(f"/magazine/{issue.pk}/").status_code == 404
    assert stranger.get(f"/cover/{issue.share}/pages/abc.jpg").status_code == 404

    assert client.post(f"/magazine/{issue.pk}/share/").json()["address"] == address      # always the same link
    assert "Turn off this link" in page
    assert client.post(f"/magazine/{issue.pk}/share/", {"stop": "1"}).json() == {}
    assert stranger.get(f"/cover/{issue.share}/").status_code == 404 and stranger.get(told["picture"]).status_code == 404
    assert stranger.get(pages[1]).status_code == 404                                       # nor any page of it
    again = client.post(f"/magazine/{issue.pk}/share/").json()["address"]
    assert again != address and stranger.get(urlsplit(address).path).status_code == 404 and stranger.get(urlsplit(again).path).status_code == 200      # the old link stays dead
    delete_magazine(issue)
    assert stranger.get(urlsplit(again).path).status_code == 404


def test_the_shared_cover_follows_the_magazine_and_has_no_blind_text(client, settings):
    settings.AI = settings.AI | {"provider": "off"}
    issue = make(client)
    cover = issue.units.first()
    assert any(e.get("sample") for e in cover.instance["elements"])                      # in the preview
    instance, _ = sharing._cover(issue)
    assert not any(getattr(e, "sample", False) for e in instance.elements)
    assert Issue.objects.get().units.first().instance == cover.instance                  # and nothing of it is saved
    before = client.post(f"/magazine/{issue.pk}/share/").json()
    services.change_title(issue, "Autumn") if hasattr(services, "change_title") else client.post(
        f"/magazine/{issue.pk}/text/{cover.pk}/", {"slot": "masthead", "value": "Autumn"})
    after = client.post(f"/magazine/{issue.pk}/share/").json()
    assert after["address"] == before["address"] and after["picture"] != before["picture"] and after["title"] == "Autumn"


def test_the_pages_behind_a_link_are_laid_out_once_until_the_magazine_changes(client, settings, monkeypatch):
    settings.AI = settings.AI | {"provider": "off"}
    issue = make(client)
    sharing.LAID.clear()
    laid, real = [], services.without_placeholders
    monkeypatch.setattr(services, "without_placeholders", lambda issue, units: laid.append(len(units)) or real(issue, units))
    address = urlsplit(client.post(f"/magazine/{issue.pk}/share/").json()["address"]).path
    of = lambda: re.search(r'data-pages="([^"]+)"', client.get(address).content.decode()).group(1).split()
    count = lambda: sum(n == issue.units.count() for n in laid)                       # of the cover alone, for its picture, is another matter
    pages = of()
    assert all(client.get(p).status_code == 200 for p in pages) and count() == 1
    cover = issue.units.first()
    client.post(f"/magazine/{issue.pk}/text/{cover.pk}/", {"slot": "masthead", "value": "Autumn"})
    assert client.get(pages[0])["Cache-Control"] == "no-store" and count() == 2       # an old address shows the page as it is now
    assert of()[0] != pages[0] and count() == 2
    client.post(f"/magazine/{issue.pk}/share/", {"stop": "1"})
    assert client.get(pages[1]).status_code == 404                                    # kept or not, a link turned off shows nothing


def test_a_wrong_or_empty_link_leads_nowhere(client):
    make(client)                                                                          # never shared: its token is empty
    assert client.get("/cover/").status_code == 404 and client.get("/cover/wrong/").status_code == 404
    assert client.get("/cover/wrong/card/abc.jpg").status_code == 404
