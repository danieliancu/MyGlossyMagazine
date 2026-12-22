"""Working days in the UK, one rule for every date we say or check: Monday to Friday, without the bank holidays of England and Wales
(config/bank_holidays.json). The printer and Royal Mail follow them. A date worked out with it is still an estimate."""
import json
from datetime import date, timedelta
from functools import lru_cache

from django.conf import settings


@lru_cache(maxsize=1)
def holidays():
    raw = json.loads((settings.BASE_DIR / "config" / "bank_holidays.json").read_text("utf-8"))
    return frozenset(date.fromisoformat(d) for d in raw["england-and-wales"])


def known_until():
    """The last day the list knows about: past it, only weekends are left out."""
    return max(holidays())


def is_working(day):
    return day.weekday() < 5 and day not in holidays()


def move(day, count):
    """The working day `count` working days after `day`, or before it when `count` is negative."""
    step = timedelta(days=1 if count >= 0 else -1)
    left = abs(count)
    while left:
        day += step
        left -= is_working(day)
    return day
