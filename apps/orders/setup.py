"""Everything printed copies need before they can be sold, for the set-up page in the admin. Secrets are only said to be there or not."""
import json

from django.conf import settings
from django.urls import reverse

from apps.magazines import countries

from . import payments
from .models import PrintRates

STRIPE_EVENTS = ("checkout.session.completed", "checkout.session.async_payment_succeeded", "checkout.session.async_payment_failed", "checkout.session.expired",
                 "charge.refunded", "charge.dispute.created", "charge.dispute.closed")
COMPANY = {"address": "address", "company_number": "company number", "email": "email"}        # the law wants these on the site


def need(name, done, note="", href=""):
    return {"name": name, "done": bool(done), "note": note, "href": href}


def connections():
    env, https = "In the .env file on the server", settings.PUBLIC_SITE_URL.startswith("https://")
    stripe, vault = settings.STRIPE, settings.BOOKVAULT
    return [
        need("Address of the site", https, settings.PUBLIC_SITE_URL if https else f"PUBLIC_SITE_URL, beginning with https. {env}. The printer fetches the files there."),
        need("Stripe key", stripe["key"], "" if stripe["key"] else f"STRIPE_SECRET_KEY. {env}. Begin with a test key."),
        need("Stripe signing secret", stripe["webhook_secret"], "" if stripe["webhook_secret"] else f"STRIPE_WEBHOOK_SECRET. {env}."),
        need("Bookvault key", vault["key"], "" if vault["key"] else f"BOOKVAULT_API_KEY. {env}."),
        need("Bookvault signing secrets", vault["webhook_secrets"], "" if vault["webhook_secrets"] else f"BOOKVAULT_WEBHOOK_SECRETS. {env}. Without them we look ourselves, every {settings.PRINT_POLL_MINUTES:g} minutes."),
        need("Email to customers", settings.EMAIL_READY, settings.DEFAULT_FROM_EMAIL if settings.EMAIL_READY else f"RESEND_API_KEY and EMAIL_FROM, with the address of the site. {env}."),
        need("Real orders allowed", settings.PRINT_LIVE, "Real money is taken and real magazines are printed." if settings.PRINT_LIVE else f"PRINT_LIVE=1, as the very last step. {env}."),
    ]


def others():
    """What is set elsewhere in the admin, or in a file."""
    company = json.loads((settings.BASE_DIR / "config" / "company.json").read_text("utf-8"))
    lost = [words for key, words in COMPANY.items() if not company.get(key)]
    uk = countries.prints_in("GB")
    return [
        need("The United Kingdom is ticked", uk, "" if uk else "Under Countries for print.", reverse("admin:magazines_country_changelist")),
        need("Details of the company", not lost, f"Missing in config/company.json: {', '.join(lost)}." if lost else company["name"]),
    ]


def rate_needs():
    from .offers import RATES, rate_values

    values = rate_values()
    return [need(words, values[name] is not None, "" if values[name] is not None else "Fill it in at the bottom of this page.") for name, (_, words) in RATES.items()]


def hooks():
    """[(who, the address to give them, what to choose there)]"""
    site = settings.PUBLIC_SITE_URL or "https://<your site>"
    to = lambda name: site + reverse(name, urlconf=settings.ROOT_URLCONF)
    return [("Stripe", to("stripe_hook"), ", ".join(STRIPE_EVENTS)), ("Bookvault", to("printer_hook"), "every kind of message about an order")]


def questions():
    path = settings.BASE_DIR / "docs" / "bookvault-questions.md"
    return path.read_text("utf-8") if path.exists() else ""


def stripe_problem():
    return payments.why_not() if settings.STRIPE["key"] else ""


def rates_row():
    return PrintRates.objects.get_or_create(pk=1)[0]
