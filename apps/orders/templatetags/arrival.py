"""When a printed copy usually arrives, in words: for one paid now, or as it was worked out when an order was paid."""
from django import template
from django.utils import timezone

from apps.orders import offers

register = template.Library()


@register.simple_tag
def arriving():
    return offers.arrival_words()


@register.filter
def arrives(order):
    """'' for an order paid before the window was kept, or not paid yet."""
    if not order or not order.arrives_from or not order.arrives_by:
        return ""
    return offers.arrival_words((order.new_estimate, order.new_estimate) if order.new_estimate else (order.arrives_from, order.arrives_by))


@register.filter
def overdue(order):
    """Sent, not said to have arrived, and the last day we said is past: then the customer may tell us it has not come.
    Nothing is marked lost or delivered by itself."""
    from apps.orders.delays import promised

    day = order and order.shipped_at and not order.delivered_at and promised(order)
    return bool(day) and timezone.localdate() > day
