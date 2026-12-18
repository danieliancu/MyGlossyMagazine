"""Amounts for the admin: the AI is billed in dollars, the admin shows pounds."""
from django.conf import settings
from django.db.models import Count, Q, Sum

PAID = ~Q(ai_costs__state="released")           # a released reservation cost nothing


def pounds(micro_usd):
    """£ with three decimals, from millionths of a dollar."""
    return f"£{(micro_usd or 0) / 1_000_000 * settings.USD_TO_GBP:,.3f}"


def exact(micro_usd, estimated=0):
    """One amount in pounds. What is too small for three decimals says so, it was not free."""
    small = 0 < (micro_usd or 0) / 1_000_000 * settings.USD_TO_GBP < 0.0005
    return ("<£0.001" if small else pounds(micro_usd)) + (", partly estimated" if estimated else "")


def with_costs(rows):
    """Jobs or magazines, each with what its AI requests cost: in all, for looking at photos and for writing."""
    return rows.annotate(
        ai_all=Sum("ai_costs__micro_usd", filter=PAID), ai_requests=Count("ai_costs", filter=PAID),
        ai_photo=Sum("ai_costs__micro_usd", filter=PAID & Q(ai_costs__purpose="photo")),
        ai_text=Sum("ai_costs__micro_usd", filter=PAID & Q(ai_costs__purpose="text")),
        ai_single=Sum("ai_costs__micro_usd", filter=PAID & Q(ai_costs__job=None)),
        ai_estimated=Count("ai_costs", filter=Q(ai_costs__state__in=("reserved", "uncertain"))))
