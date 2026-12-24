"""When a printed copy usually arrives, in words: for one paid now, or as it was worked out when an order was paid."""
from django import template

from apps.orders import offers

register = template.Library()


@register.simple_tag
def arriving():
    return offers.arrival_words()


@register.filter
def arrives(order):
    """The days the customer has now, in words; '' for an order paid before the window was kept, or not paid yet."""
    from apps.orders.delays import window

    days = order and order.arrives_by and window(order)
    return offers.arrival_words(days) if days else ""


@register.filter
def moved(order):
    """The days are no longer those said at payment: “Now expected” instead of “Usually arrives”."""
    from apps.orders.delays import window

    return bool(order and order.arrives_by) and window(order) != (order.arrives_from, order.arrives_by)

