"""Where printed magazines can be ordered. The countries are ticked in the admin; everywhere else there is the PDF."""
import json
from functools import lru_cache

from django.conf import settings

from .models import Country

WITH_THE = {"AE", "BS", "CD", "CF", "DO", "GB", "GM", "IM", "KM", "MV", "NL", "PH", "US"}
MOST_NAMED = 3


@lru_cache(maxsize=1)
def names():
    """{code: name} of every country, from config/countries.json."""
    return json.loads((settings.BASE_DIR / "config" / "countries.json").read_text("utf-8"))


def said(code):
    """The name as it stands in a sentence: "the United Kingdom", "France"."""
    return ("the " if code in WITH_THE else "") + names().get(code, code)


def prints_in(code):
    """Whether a printed magazine can be ordered there, as it is ticked now."""
    return Country.objects.filter(code=code, prints=True).exists()


def places():
    """{names: every country we print for, text: the same in a few words, or "" when there is none}"""
    found = [said(code) for code in Country.objects.filter(prints=True).order_by("name").values_list("code", flat=True)]
    few = " and ".join([", ".join(found[:-1]), found[-1]] if len(found) > 1 else found)
    return {"names": found, "text": few if len(found) <= MOST_NAMED else f"{len(found)} countries"}
