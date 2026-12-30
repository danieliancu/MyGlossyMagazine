"""A paid purchase, told from the server to each service that is set up, once. Only the value, the currency, the edition and the
payment's number as the event id (the same in the browser tags, so nothing is counted twice). Never photos, texts, names, emails,
addresses or IP addresses. Only what the visitor accepted (sources.shared): without it nothing leaves, and the sale is counted by us
alone. An ad network gets the purchase only when the magazine came from one of its own clicks."""
import logging
import os

import httpx
from django.db import IntegrityError, transaction

from .models import Conversion, MarketingSettings
from .sources import shared

log = logging.getLogger(__name__)
SECRETS = {   # name in .env: what it is for. Shown in the admin as there or missing, never its value.
    "GA4_API_SECRET": "GA4 Measurement Protocol: purchases sent from the server.",
    "GOOGLE_SERVICE_ACCOUNT_JSON": "Reading GA4 and Search Console reports (a path to the key file of a service account).",
    "META_CAPI_TOKEN": "Meta Conversions API.",
    "PINTEREST_CAPI_TOKEN": "Pinterest Conversions API.",
    "TIKTOK_EVENTS_TOKEN": "TikTok Events API.",
}


def secret(name):
    return os.environ.get(name, "").strip()


def client_id(issue):
    """The same made-up visitor for every step of one magazine, so GA4 can follow it; it says nothing about the person."""
    import hashlib

    return f"{int(hashlib.sha256(str(issue.pk).encode()).hexdigest()[:8], 16)}.{int(issue.created_at.timestamp())}"


def step(issue, name):
    """view_preview or begin_checkout, queued once, only when the visitor accepted measuring."""
    from apps.jobs.runner import enqueue

    from .models import Event

    if not issue or "analytics" not in shared(issue.came_from):
        return
    _, fresh = Event.objects.get_or_create(issue_id=issue.pk, name=name)
    if fresh:
        enqueue("send_event", magazine=str(issue.pk), name=name)


def send_step(issue_id, name):
    """In the worker: GA4 only, with the edition and the price, never anything about the person."""
    from apps.magazines.models import Issue
    from apps.magazines.products import get_product

    from .models import Event

    issue, row = Issue.objects.filter(pk=issue_id).first(), MarketingSettings.get()
    if issue is None or "analytics" not in shared(issue.came_from) or not row.ga4_measurement_id or not secret("GA4_API_SECRET"):
        Event.objects.filter(issue_id=issue_id, name=name).update(state="skipped")
        return
    product = get_product(issue.product)
    body = {"client_id": client_id(issue), "events": [{"name": name, "params": {
        "currency": "GBP", "value": round(product.price_pence / 100, 2), "items": [{"item_id": product.id, "item_name": product.name, "quantity": 1}],
        "campaign": (issue.came_from or {}).get("campaign", ""), "source": (issue.came_from or {}).get("source", "")}}]}
    try:
        httpx.post(f"https://www.google-analytics.com/mp/collect?measurement_id={row.ga4_measurement_id}&api_secret={secret('GA4_API_SECRET')}",
                   json=body, headers={}, timeout=15).raise_for_status()
        Event.objects.filter(issue_id=issue_id, name=name).update(state="sent")
    except httpx.HTTPError as exc:
        Event.objects.filter(issue_id=issue_id, name=name).update(state="failed")
        log.warning("Step %s of %s not told to GA4: %s", name, issue_id, type(exc).__name__)


def facts(payment):
    came = (payment.issue.came_from if payment.issue_id else payment.came_from) or {}
    return {"id": f"pay-{payment.pk}", "value": round(payment.amount_pence / 100, 2), "currency": "GBP", "product": payment.product,
            "format": payment.format, "clicks": (came.get("clicks") or {}) if "marketing" in shared(came) else {}, "shared": shared(came), "at": int(payment.paid_at.timestamp())}


def bodies(payment, row):
    """{service: (url, json, headers)} for every service that is set up and may have this purchase."""
    f, out = facts(payment), {}
    item = {"item_id": f["product"], "item_name": f"{f['product']} {f['format']}", "price": f["value"], "quantity": 1}
    if "analytics" in f["shared"] and row.ga4_measurement_id and secret("GA4_API_SECRET"):
        out["ga4"] = (f"https://www.google-analytics.com/mp/collect?measurement_id={row.ga4_measurement_id}&api_secret={secret('GA4_API_SECRET')}",
                      {"client_id": client_id(payment.issue) if payment.issue_id else f"{payment.pk}.{f['at']}", "events": [{"name": "purchase", "params": {
                          "transaction_id": f["id"], "value": f["value"], "currency": "GBP", "items": [item]}}]}, {})
    clicks = f["clicks"]
    if row.meta_pixel_id and secret("META_CAPI_TOKEN") and clicks.get("fbclid"):
        out["meta"] = (f"https://graph.facebook.com/v19.0/{row.meta_pixel_id}/events?access_token={secret('META_CAPI_TOKEN')}",
                       {"data": [{"event_name": "Purchase", "event_time": f["at"], "event_id": f["id"], "action_source": "website",
                                  "user_data": {"fbc": f"fb.1.{f['at'] * 1000}.{clicks['fbclid']}"},
                                  "custom_data": {"value": f["value"], "currency": "GBP", "content_ids": [f["product"]], "content_type": "product"}}]}, {})
    if row.pinterest_ad_account_id and secret("PINTEREST_CAPI_TOKEN") and clicks.get("epik"):
        out["pinterest"] = (f"https://api.pinterest.com/v5/ad_accounts/{row.pinterest_ad_account_id}/events",
                            {"data": [{"event_name": "checkout", "action_source": "web", "event_time": f["at"], "event_id": f["id"],
                                       "user_data": {"click_id": clicks["epik"]},
                                       "custom_data": {"currency": "GBP", "value": str(f["value"]), "content_ids": [f["product"]], "num_items": 1}}]},
                            {"Authorization": f"Bearer {secret('PINTEREST_CAPI_TOKEN')}"})
    if row.tiktok_pixel_id and secret("TIKTOK_EVENTS_TOKEN") and clicks.get("ttclid"):
        out["tiktok"] = ("https://business-api.tiktok.com/open_api/v1.3/event/track/",
                         {"event_source": "web", "event_source_id": row.tiktok_pixel_id, "data": [{
                             "event": "CompletePayment", "event_time": f["at"], "event_id": f["id"], "user": {"ttclid": clicks["ttclid"]},
                             "properties": {"value": f["value"], "currency": "GBP", "content_id": f["product"], "content_type": "product"}}]},
                         {"Access-Token": secret("TIKTOK_EVENTS_TOKEN")})
    return out


def send(payment_id):
    """In the worker. Real money only: a simulation or Stripe's test mode is never told to anybody."""
    from apps.access.models import Payment

    payment = Payment.objects.select_related("issue").get(pk=payment_id)
    if payment.simulated or payment.state != Payment.PAID:
        return
    for service, (url, body, headers) in bodies(payment, MarketingSettings.get()).items():
        try:
            with transaction.atomic():              # two workers: the row is the lock
                row = Conversion.objects.create(payment=payment, service=service)
        except IntegrityError:
            continue                                # told already
        try:
            reply = httpx.post(url, json=body, headers=headers, timeout=15)
            reply.raise_for_status()
            Conversion.objects.filter(pk=row.pk).update(state="sent")
        except httpx.HTTPError as exc:
            log.warning("Purchase %s not told to %s: %s", payment.pk, service, type(exc).__name__)
            Conversion.objects.filter(pk=row.pk).update(state="failed", note=type(exc).__name__)
