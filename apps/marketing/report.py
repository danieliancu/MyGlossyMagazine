"""The funnel by source, and what a campaign leaves. Money from Stripe and our own records only, real payments only."""
from collections import defaultdict
from decimal import Decimal

from django.conf import settings
from django.db.models import Sum

from apps.access.models import AICost, Payment
from apps.jobs.models import Job
from apps.magazines.models import Issue

from .models import Campaign, Visit

UNKNOWN = ("not known", "no consent", "")


def _key(came):
    return (came.get("source"), came.get("medium"), came.get("campaign", "")) if came else UNKNOWN


def funnel(start, end):
    """[{source, medium, campaign, visits, made, previews, checkouts, paid, income}] between two days, most paid first."""
    rows = defaultdict(lambda: {"visits": 0, "made": 0, "previews": 0, "checkouts": 0, "paid": 0, "income": 0})
    for v in Visit.objects.filter(day__range=(start, end)).values("source", "medium", "campaign").annotate(n=Sum("count")):
        rows[(v["source"], v["medium"], v["campaign"])]["visits"] += v["n"]
    issues = {i.pk: _key(i.came_from) for i in Issue.objects.filter(origin="upload", created_at__date__range=(start, end)).only("pk", "came_from")}
    for key in issues.values():
        rows[key]["made"] += 1
    for pk in set(Job.objects.filter(kind="build", status=Job.DONE, issue__in=issues).values_list("issue", flat=True)):
        rows[issues[pk]]["previews"] += 1
    for pk in set(Payment.objects.filter(issue__in=issues).values_list("issue", flat=True)):
        rows[issues[pk]]["checkouts"] += 1
    for p in Payment.objects.filter(state=Payment.PAID, simulated=False, paid_at__date__range=(start, end)):
        key = _key(p.came_from)
        rows[key]["paid"] += 1
        rows[key]["income"] += p.amount_pence
    out = [{"source": k[0], "medium": k[1], "campaign": k[2], **v} for k, v in rows.items()]
    return sorted(out, key=lambda r: (-r["paid"], -r["visits"], r["source"]))


def _left(payment):
    """What a real payment leaves: a printed copy by its order's margin, the PDF after Stripe and the VAT in the price."""
    order = payment.orders.filter(reprint_of=None).first()
    if order is not None:
        return order.margin_pence or 0
    from apps.orders.offers import rate_values

    vat = rate_values()["vat"] or Decimal(0)
    return payment.amount_pence - (payment.fee_pence or 0) - int(round(payment.amount_pence * vat / (100 + vat)))


def contribution(campaign):
    """{orders, income, left, spend, ai, contribution} in pence: what remains after ads and every AI cost of its magazines, sold or not."""
    paid = [p for p in Payment.objects.filter(state=Payment.PAID, simulated=False) if (p.came_from or {}).get("campaign") == campaign.utm_campaign]
    left = sum(_left(p) for p in paid)
    spend = campaign.spend.aggregate(n=Sum("amount_pence"))["n"] or 0
    micro = AICost.objects.exclude(state=AICost.RELEASED).filter(campaign=campaign.utm_campaign).aggregate(n=Sum("micro_usd"))["n"] or 0
    ai = int(round(micro / 1_000_000 * settings.USD_TO_GBP * 100))
    return {"orders": len(paid), "income": sum(p.amount_pence for p in paid), "left": left, "spend": spend, "ai": ai, "contribution": left - spend - ai}


def campaigns():
    return [(c, contribution(c)) for c in Campaign.objects.all()]

