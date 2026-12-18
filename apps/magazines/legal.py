"""Privacy, terms, returns and contact. The company's details stand in config/company.json; an empty one is not shown."""
import json
from functools import lru_cache

from django.conf import settings
from django.shortcuts import render

from apps.analysis.providers import enabled

from .products import catalogue

PAGES = [
    {"name": "privacy", "title": "Privacy notice", "short": "Privacy", "dated": True,
     "description": "What CRÈMÉDITION does with your photos and personal data, who receives them, how long we keep them, and your rights."},
    {"name": "terms", "title": "Terms of use", "short": "Terms", "dated": True,
     "description": "The terms for making a magazine with CRÈMÉDITION: your photos, your account, the print file, payment and our responsibility."},
    {"name": "returns", "title": "Returns and refunds", "short": "Returns", "dated": True,
     "description": "When you can cancel or have your money back for a CRÈMÉDITION magazine, and how to ask for a refund."},
    {"name": "contact", "title": "Contact", "short": "Contact", "dated": False,
     "description": "How to contact CRÈMÉDITION about a magazine, a refund, your account or your personal data."},
]


@lru_cache(maxsize=1)
def company():
    return json.loads((settings.BASE_DIR / "config" / "company.json").read_text("utf-8"))


def page(request, name):
    return render(request, f"legal/{name}.html", {
        "legal": next(p for p in PAGES if p["name"] == name), "ai": enabled(), "days": round(settings.FREE_PROJECT_DAYS),
        "most": catalogue().most_photos, "cookies": {"session": settings.SESSION_COOKIE_NAME, "csrf": settings.CSRF_COOKIE_NAME}})
