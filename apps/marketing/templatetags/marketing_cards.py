"""The figures on the Marketing page of the admin: one large card a section."""
from datetime import timedelta

from django import template
from django.db.models import Q, Sum
from django.urls import reverse
from django.utils import timezone

register = template.Library()

DAYS = 30     # the visits counted on the Sources card


def _now(today):
    """Within its dates today: no start, or begun; no end, or not over."""
    return (Q(starts__isnull=True) | Q(starts__lte=today)) & (Q(ends__isnull=True) | Q(ends__gte=today))


@register.simple_tag
def marketing_cards():
    from ..admin import setup
    from ..models import Campaign, Discount, MarketingSettings, Visit

    today = timezone.localdate()
    campaigns, discounts = Campaign.objects.all(), Discount.objects.all()
    ids, keys = setup(MarketingSettings.get())
    done, todo = sum(n["done"] for n in ids + keys), sum(not n["done"] for n in ids + keys)
    visits = Visit.objects.filter(day__gt=today - timedelta(days=DAYS)).aggregate(n=Sum("count"))["n"] or 0
    return [
        {"title": "Campaigns", "icon": "campaign", "value": campaigns.filter(_now(today)).count(), "unit": "running",
         "note": f"{campaigns.count()} in all", "href": reverse("admin:marketing_campaign_changelist"),
         "add": reverse("admin:marketing_campaign_add")},
        {"title": "Discounts", "icon": "sell", "value": discounts.filter(_now(today), active=True).count(), "unit": "working",
         "note": f"{discounts.count()} in all, used {discounts.aggregate(n=Sum('used'))['n'] or 0} times",
         "href": reverse("admin:marketing_discount_changelist"), "add": reverse("admin:marketing_discount_add")},
        {"title": "Services & keys", "icon": "key", "value": done, "unit": f"of {done + todo}", "alert": bool(todo),
         "note": f"{todo} to do" if todo else "Nothing to do", "href": reverse("admin:marketing_marketingsettings_changelist")},
        {"title": "Sources", "icon": "travel_explore", "value": visits, "unit": "visits",
         "note": f"to the public pages, last {DAYS} days", "href": reverse("admin:marketing_visit_changelist")},
    ]
