"""What search engines and shared links are told about every public page: title, description, address, picture and data."""
import json

from django.conf import settings
from django.http import HttpResponse
from django.templatetags.static import static
from django.urls import reverse
from django.utils.html import escape
from django.utils.safestring import mark_safe

from .collections import collections, everyone, find, someone
from .legal import PAGES, company

NAME = "Chique Magazine"
SLOGAN = "Exquisite editions. Extraordinarily yours."

# The address's name in config/urls.py: (title, description). The magazines, the people and the legal pages have their own.
PUBLIC = {
    "home": ("Personalised Photo Magazine from Your Photos",
             f"Your photos, made into a magazine. Choose a template, give it a title, add your photos and print it. {SLOGAN}"),
    "new": ("Make a Magazine from Your Photos",
            "Choose a cover, give your magazine a title and add your photos. We arrange the pages, and you can change any text or photo before you print."),
    "all_magazines": ("Make Your Own Magazine: Photo Magazine Templates",
                      "Make your own magazine from your photos. Choose a template for a wedding, birthday, trip or family year, add your photos and see a free preview."),
    "editions": ("Standard or Premium Photo Magazine",
                 "Compare Standard and Premium: photos, pages, binding, paper and price. More than 40 photos need Premium, because they need more pages."),
    "help": ("Help with Photos, Print PDF and Languages",
             "Which photo formats and sizes work, how to add photos from your phone, what the A4 print PDF contains and how long we keep your magazine."),
    "sign_in": ("Sign In", f"Sign in to {NAME} to open your magazines on any device, change their texts and photos, and download the print PDF."),
    "sign_up": ("Create an Account", f"Create a {NAME} account to keep the magazines you make from your photos and open them on any phone or computer."),
}


def tunnelled(request):
    """Shown to someone through a development tunnel: links can be shared, and search engines leave it alone."""
    return request.get_host().split(":")[0].endswith(tuple(settings.TUNNELS) or ("\0",))


def origin(request):
    return settings.PUBLIC_SITE_URL or ("https://" if tunnelled(request) else f"{request.scheme}://") + request.get_host()


def _page(name, kwargs):
    """(title, description, title for a shared link, picture, trail of (name, path)) of a public page, or None."""
    every = ("All magazines", reverse("all_magazines"))
    if name == "collection" and (found := find(kwargs["slug"])):
        page = found[1]
        title = page.get("title") or f"{page['name']} Magazine from Your Photos"      # a page may have words of its own for search
        description = page.get("description") or f"{page['intro']} The preview is free."
        return title, description, title, page["slug"], [every, (f"{page['name']} magazine", None)]
    if name == "someone" and (shelf := someone(kwargs["who"])):
        return shelf["title"], shelf["description"], shelf["title"], shelf["slugs"][0], [every, (shelf["name"], None)]
    if legal := next((p for p in PAGES if p["name"] == name), None):
        return legal["title"], legal["description"], legal["title"], "home", []
    if name in PUBLIC:
        title, description = PUBLIC[name]
        return title, description, "Your photos, made into a magazine" if name == "home" else title, "home", []
    return None


def _data(name, base, trail):
    """Structured data (schema.org), as search engines read it."""
    if name == "home":
        owner = company()
        graph = [{"@type": "WebSite", "@id": f"{base}/#site", "url": f"{base}/", "name": NAME, "alternateName": ["ChiqueMagazine", "ChiqueMagazine.com"],
                  "description": PUBLIC["home"][1], "inLanguage": "en-GB", "publisher": {"@id": f"{base}/#company"}},
                 {"@type": "Organization", "@id": f"{base}/#company", "url": f"{base}/", "name": NAME, "legalName": owner["name"], "slogan": SLOGAN,
                  "email": owner["email"], "logo": base + static("icon-180.png")}]
    elif trail:
        graph = [{"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": i, "name": step, **({"item": base + path} if path else {})}
            for i, (step, path) in enumerate([("Home", "/"), *trail], 1)]}]
    else:
        return ""
    text = json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False)
    return mark_safe(text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e"))      # cannot close the <script>


def seo(request):
    """For base.html; None for a page that belongs to one visitor, or is not there."""
    match = request.resolver_match
    page = _page(match.url_name, match.kwargs) if match and not match.namespace else None
    if page is None:
        return None
    title, description, shared, picture, trail = page
    base = origin(request)
    return {"title": f"{title} | {NAME}", "description": description, "shared": shared, "address": base + request.path,
            "image": f"{base}{static(f'share/{picture}.jpg')}", "listed": indexed() and not tunnelled(request) and match.url_name != "new",      # the form itself is nothing to find
            "data": _data(match.url_name, base, trail)}


def indexed():
    """Whether search engines may index the site at all: the switch under SEO in the admin, off until it is turned on."""
    from apps.marketing.models import MarketingSettings

    return MarketingSettings.get().indexed


def robots(request):
    private = "".join(f"Disallow: {path}\n" for path in ("/magazine/", "/job/", "/pdf/", "/human/"))
    # Not indexed: the pages may still be read, or the noindex in them would not be seen; only the sitemap is not offered.
    listed = f"\nSitemap: {origin(request)}{reverse('sitemap')}\n" if indexed() else ""
    return HttpResponse(f"User-agent: *\n{private}{listed}", content_type="text/plain; charset=utf-8")


def sitemap(request):
    paths = [reverse(name) for name in ("home", "all_magazines")]
    paths += [reverse("collection", args=[page["slug"]]) for group in collections() for page in group["pages"]]
    paths += [reverse("someone", args=[who]) for who in everyone()]
    paths += [reverse(name) for name in ("editions", "help", *(page["name"] for page in PAGES))]
    rows = "".join(f"<url><loc>{escape(origin(request) + path)}</loc></url>\n" for path in paths)
    return HttpResponse(f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{rows}</urlset>\n',
                        content_type="application/xml; charset=utf-8")
