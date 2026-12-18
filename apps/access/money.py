"""Amounts for the admin: the AI is billed in dollars, the admin shows pounds."""
from django.conf import settings


def pounds(micro_usd):
    """£ with three decimals, from millionths of a dollar."""
    return f"£{(micro_usd or 0) / 1_000_000 * settings.USD_TO_GBP:,.3f}"
