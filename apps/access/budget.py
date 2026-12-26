"""Ceilings on AI spending. The estimated cost is reserved in the same transaction that checks the ceiling, so
simultaneous requests can never go over it together."""
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from .models import AICost, BudgetLock


class BudgetExhausted(Exception):
    """The ceiling would be passed. Nothing was sent."""


def micro_usd(input_tokens, output_tokens, cached_tokens=0):
    """USD per million tokens equals micro-USD per token. Rounded up. `cached_tokens`: of the input, those the service had
    kept from an earlier request with the same beginning, billed at its lower price."""
    cached = min(cached_tokens, input_tokens)
    price_cached = settings.AI.get("price_cached", settings.AI["price_input"])
    return int(-(-((input_tokens - cached) * settings.AI["price_input"] + cached * price_cached
                   + output_tokens * settings.AI["price_output"]) // 1))


def _spent(**match):
    return AICost.objects.exclude(state=AICost.RELEASED).filter(**match).aggregate(n=Sum("micro_usd"))["n"] or 0


def reserve(issue, purpose, input_tokens, output_tokens):
    amount = micro_usd(input_tokens, output_tokens)
    paid = issue.access == "unlocked"
    with transaction.atomic():
        BudgetLock.objects.get_or_create(pk=1)
        BudgetLock.objects.select_for_update().get(pk=1)
        day = timezone.now() - timedelta(days=1)
        ceilings = [(_spent(created_at__gte=day, paid=paid), settings.AI_BUDGET["paid_daily" if paid else "free_daily"]),
                    (_spent(), settings.AI_BUDGET["total"]),
                    (_spent(issue=issue), settings.AI_BUDGET["per_magazine"])]
        if any(spent + amount > ceiling * 1_000_000 for spent, ceiling in ceilings):
            raise BudgetExhausted
        return AICost.objects.create(issue=issue, job=getattr(issue, "building", None), purpose=purpose, paid=paid, micro_usd=amount, model=settings.AI["model"],
                                     campaign=((issue.came_from or {}).get("campaign") or "") if issue else "")


def over_target(micro_usd):
    """The Budget Manager: whether a magazine has cost more than the newsroom's target. Only a warning in admin: the
    magazine goes on, the hard ceiling is AI_BUDGET["per_magazine"]."""
    return (micro_usd or 0) > settings.AI_BUDGET["newsroom_target"] * 1_000_000


def settle(entry, input_tokens, output_tokens, cached_tokens=0):
    AICost.objects.filter(pk=entry.pk).update(
        state=AICost.SETTLED, micro_usd=micro_usd(input_tokens, output_tokens, cached_tokens),
        input_tokens=input_tokens, output_tokens=output_tokens)


def release(entry):
    """The request certainly cost nothing, for example because it was refused."""
    AICost.objects.filter(pk=entry.pk).update(state=AICost.RELEASED)


def uncertain(entry):
    """No answer came back. It may have been billed, so the reserved amount keeps counting."""
    AICost.objects.filter(pk=entry.pk).update(state=AICost.UNCERTAIN)


def report(issue=None):
    rows = AICost.objects.exclude(state=AICost.RELEASED)
    rows = rows.filter(issue=issue) if issue else rows
    return {purpose: {"usd": (rows.filter(purpose=purpose).aggregate(n=Sum("micro_usd"))["n"] or 0) / 1e6,
                      "requests": rows.filter(purpose=purpose).count()} for purpose in (AICost.PHOTO, AICost.TEXT)}
