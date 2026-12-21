"""When a printed copy usually arrives, in words: for one paid now, or as it was worked out when an order was paid."""
from django import template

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
