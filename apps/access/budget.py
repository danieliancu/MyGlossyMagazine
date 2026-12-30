"""Ceilings on AI spending. The estimated cost is reserved in the same transaction that checks the ceiling, so
simultaneous requests can never go over it together."""
from contextlib import contextmanager
from contextvars import ContextVar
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


# The Budget Manager knows who spent what: each request is charged to the role at work, or to the owner when the customer
# asked for it. Set where the work starts (a thread of its own sets it again: a new thread does not inherit it).
ROLE = ContextVar("role", default="")
BY_DEFAULT = {AICost.PHOTO: "Photo Editor", AICost.TEXT: "Writer"}


@contextmanager
def charged_to(role):
    token = ROLE.set(role)
    try:
        yield
    finally:
        ROLE.reset(token)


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
                    (_spent(issue=issue), settings.AI_BUDGET["per_magazine"])]
        if any(spent + amount > ceiling * 1_000_000 for spent, ceiling in ceilings):
            raise BudgetExhausted
        return AICost.objects.create(issue=issue, job=getattr(issue, "building", None), purpose=purpose, role=ROLE.get() or BY_DEFAULT.get(purpose, ""), paid=paid, micro_usd=amount, model=settings.AI["model"],
                                     campaign=((issue.came_from or {}).get("campaign") or "") if issue else "")


NEAR = 0.8          # of a day's ceiling: the admin is told before the writing stops


def near():
    """[(what for, share of the ceiling 0..1)] of the last 24 hours, for the ceilings that are nearly reached: past them
    magazines are made without descriptions and texts until the day moves on."""
    day = timezone.now() - timedelta(days=1)
    found = []
    for name, paid, key in (("magazines not paid yet", False, "free_daily"), ("paid magazines", True, "paid_daily")):
        ceiling, spent = settings.AI_BUDGET[key] * 1_000_000, _spent(created_at__gte=day, paid=paid)
        if spent >= NEAR * ceiling:
            found.append((name, spent / ceiling if ceiling else 1))
    return found


def over_target(micro_usd):
    """The Budget Manager: whether a magazine has cost more than the newsroom's target. Only told in admin, with who spent
    it: nothing is held back, every role does its work; the hard ceiling is AI_BUDGET["per_magazine"]."""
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


def by_roles(issues):
    """{magazine id: [(role, micro-USD)], the largest first}: whose work the cost of each was."""
    rows = AICost.objects.filter(issue__in=[i.pk for i in issues]).exclude(state=AICost.RELEASED).order_by().values(
        "issue_id", "role", "purpose").annotate(n=Sum("micro_usd"))
    found = {}
    for r in rows:
        who, mine = r["role"] or BY_DEFAULT.get(r["purpose"], r["purpose"]), found.setdefault(r["issue_id"], {})
        mine[who] = mine.get(who, 0) + (r["n"] or 0)
    return {pk: sorted(mine.items(), key=lambda x: -x[1]) for pk, mine in found.items()}


def by_role(issue):
    """The same of one magazine."""
    return by_roles([issue]).get(issue.pk, [])


def report(issue=None):
    rows = AICost.objects.exclude(state=AICost.RELEASED)
    rows = rows.filter(issue=issue) if issue else rows
    return {purpose: {"usd": (rows.filter(purpose=purpose).aggregate(n=Sum("micro_usd"))["n"] or 0) / 1e6,
                      "requests": rows.filter(purpose=purpose).count()} for purpose in (AICost.PHOTO, AICost.TEXT)}
