"""The funnel by source, and what a campaign leaves. Money from Stripe and our own records only, real payments only."""
from collections import defaultdict
from decimal import Decimal

from django.conf import settings
from django.db.models import Sum

from apps.access.models import AICost, Payment
from apps.jobs.models import Job
from apps.magazines.models import Issue

from .models import Campaign, Conversion, Event, Visit

UNKNOWN = ("not known", "no consent", "")


def _key(came):
    return (came.get("source"), came.get("medium"), came.get("campaign", "")) if came else UNKNOWN


def funnel(start, end):
    """[{source, medium, campaign, visits, made, built, previews, checkouts, paid, income}] between two days, most paid first.
    made: magazines begun with photos; built: those whose pages were made; previews: those its owner's browser opened at the cover.
    Everything is counted by us. "out" says how many of each were told outside too: {"visits": {"analytics", "marketing"}, "previews",
    "checkouts": n, "paid": {service: n}}; magazines begun and made are never told."""
    rows = defaultdict(lambda: {"out": {"analytics": 0, "marketing": 0, "previews": 0, "checkouts": 0, "paid": defaultdict(int)}, "visits": 0, "made": 0, "built": 0, "previews": 0, "checkouts": 0, "paid": 0, "income": 0})
    for v in Visit.objects.filter(day__range=(start, end)).values("source", "medium", "campaign").annotate(n=Sum("count"), a=Sum("analytics"), m=Sum("marketing")):
        row = rows[(v["source"], v["medium"], v["campaign"])]
        row["visits"] += v["n"]
        row["out"]["analytics"] += v["a"]
        row["out"]["marketing"] += v["m"]
    begun = list(Issue.objects.filter(origin="upload", created_at__date__range=(start, end)).only("pk", "came_from", "opened_at"))
    issues = {i.pk: _key(i.came_from) for i in begun}
    for i in begun:
        rows[issues[i.pk]]["made"] += 1
        rows[issues[i.pk]]["previews"] += i.opened_at is not None
    for pk in set(Job.objects.filter(kind="build", status=Job.DONE, issue__in=issues).values_list("issue", flat=True)):
        rows[issues[pk]]["built"] += 1
    for pk in set(Payment.objects.filter(issue__in=issues).values_list("issue", flat=True)):
        rows[issues[pk]]["checkouts"] += 1
    for pk, name in Event.objects.filter(state="sent", issue_id__in=issues).values_list("issue_id", "name"):
        rows[issues[pk]]["out"]["previews" if name == "view_preview" else "checkouts"] += 1
    told = defaultdict(list)
    for payment, service in Conversion.objects.filter(state="sent", payment__paid_at__date__range=(start, end)).values_list("payment", "service"):
        told[payment].append(service)
    for p in Payment.objects.filter(state=Payment.PAID, simulated=False, paid_at__date__range=(start, end)):
        key = _key(p.came_from)
        rows[key]["paid"] += 1
        rows[key]["income"] += p.amount_pence
        for service in told[p.pk]:
            rows[key]["out"]["paid"][service] += 1
    out = [{"source": k[0], "medium": k[1], "campaign": k[2], **v} for k, v in rows.items()]
    return sorted(out, key=lambda r: (-r["paid"], -r["visits"], r["source"]))


def _left(payment):
    """What a real payment leaves after what was given back: its printed copies, reprints we paid for included, by their costs;
    the PDF after Stripe and the VAT in what was kept. A cost not known yet counts as its estimate."""
    orders = list(payment.orders.all())
    if orders:
        return sum(o.income_pence - sum(v or 0 for v in o.cost()[0].values()) for o in orders)
    from apps.orders.offers import rate_values

    vat, kept = rate_values()["vat"] or Decimal(0), max((payment.amount_pence or 0) - payment.refunded_pence, 0)
    return kept - (payment.fee_pence or 0) - int(round(kept * vat / (100 + vat)))


def _money(payments, micro, spend):
    """{orders, income, refunded, left, spend, ai, contribution} in pence."""
    left = sum(_left(p) for p in payments)
    ai = int(round(micro / 1_000_000 * settings.USD_TO_GBP * 100))
    return {"orders": sum(p.state == Payment.PAID for p in payments), "income": sum((p.amount_pence or 0) - p.refunded_pence for p in payments),
            "refunded": sum(p.refunded_pence for p in payments), "left": left, "spend": spend, "ai": ai, "contribution": left - spend - ai}


def _real():
    return Payment.objects.filter(state__in=[Payment.PAID, Payment.REFUNDED], simulated=False)


def contribution(campaign):
    """What remains after ads and every AI cost of its magazines, sold or not. Money given back is not income; what it cost stays spent."""
    paid = [p for p in _real() if (p.came_from or {}).get("campaign") == campaign.utm_campaign]
    spend = campaign.spend.aggregate(n=Sum("amount_pence"))["n"] or 0
    micro = AICost.objects.exclude(state=AICost.RELEASED).filter(campaign=campaign.utm_campaign).aggregate(n=Sum("micro_usd"))["n"] or 0
    return _money(paid, micro, spend)


def overall():
    """The same for everything: every real payment, every ad and every AI cost, with or without a campaign."""
    from .models import AdSpend

    micro = AICost.objects.exclude(state=AICost.RELEASED).aggregate(n=Sum("micro_usd"))["n"] or 0
    return _money(list(_real()), micro, AdSpend.objects.aggregate(n=Sum("amount_pence"))["n"] or 0)


def campaigns():
    return [(c, contribution(c)) for c in Campaign.objects.all()]
