"""Amounts for the admin: the AI is billed in dollars, the admin shows pounds."""
from django.conf import settings
from django.db.models import Count, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce

PAID = ~Q(state="released")           # a released reservation cost nothing


def pounds(micro_usd):
    """£ with three decimals, from millionths of a dollar."""
    return f"£{(micro_usd or 0) / 1_000_000 * settings.USD_TO_GBP:,.3f}"


def exact(micro_usd, estimated=0):
    """One amount in pounds. What is too small for three decimals says so, it was not free."""
    small = 0 < (micro_usd or 0) / 1_000_000 * settings.USD_TO_GBP < 0.0005
    return ("<£0.001" if small else pounds(micro_usd)) + (", partly estimated" if estimated else "")


def with_costs(rows):
    """Jobs or magazines, each with what its AI requests cost: in all, for looking at photos and for writing. Each sum is
    worked out apart, for the rows that are shown: joined, the database would compare the whole of every magazine to group them."""
    from .models import AICost

    owner = {"Issue": "issue", "Job": "job"}[rows.model.__name__]

    def of(what, which):
        return Subquery(AICost.objects.filter(which, **{owner: OuterRef("pk")}).order_by().values(owner).annotate(n=what).values("n"))

    spent = Sum("micro_usd")
    return rows.annotate(
        ai_all=of(spent, PAID), ai_requests=Coalesce(of(Count("pk"), PAID), 0),
        ai_photo=of(spent, PAID & Q(purpose="photo")), ai_text=of(spent, PAID & Q(purpose="text")),
        ai_single=of(spent, PAID & Q(job=None)),
        ai_estimated=Coalesce(of(Count("pk"), Q(state__in=("reserved", "uncertain"))), 0))
