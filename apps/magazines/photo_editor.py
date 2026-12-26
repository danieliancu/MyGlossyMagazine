"""The Photo Editor: a page with a subject of its own (Wedding's Sweet things, The music, Getting ready) gets the photographs
that show it. What a photograph shows is read from what we already know about it (our description, its details and tags,
the owner's own words for it), so nothing is asked of the AI. The subjects are the look's `themes` in
config/collections.json: for each of its layouts, the words a photograph of that subject is described with."""
import re
from functools import lru_cache

from . import looks

WEIGHT = 4.0        # what a photograph of the page's subject is worth there: more than its turn anywhere in the magazine


@lru_cache(maxsize=32)
def _pattern(words):
    return re.compile(r"\b(?:" + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True)) + r")\b", re.I)


def themes(look):
    """{layout id: (words, ...)} for a look; its version without words (_v) has the same subject."""
    found = {k: tuple(v) for k, v in (looks.looks().get(look or "", {}).get("themes") or {}).items() if v}
    return found | {f"{k}_v": v for k, v in found.items()}


def described(pic, spoken=None):
    """Everything said of a photograph, in one line."""
    return " ".join([pic.description, pic.caption, pic.setting, *pic.details, *pic.tags, (spoken or {}).get(pic.id, "")])


def shows(pic, words, spoken=None):
    """Whether the photograph shows the subject these words name."""
    return bool(words) and bool(_pattern(tuple(words)).search(described(pic, spoken)))


def fits(layouts, pics, look, spoken=None):
    """For each place (the id of its page's layout), for each photograph: 1 where it shows the page's subject."""
    subject = themes(look)
    return [[1.0 if shows(p, subject.get(layout, ()), spoken) else 0.0 for p in pics] for layout in layouts]


def standing(look, pics, spoken=None):
    """For dealing a look's pages: {layout id: 0} for a page whose subject some photograph shows, so it comes first; the
    others keep their turn (1). A page whose subject none shows is not put last: descriptions do not always use our words,
    and the magazine would be left with a few pages without a subject, many times over."""
    return {layout: 0 for layout, words in themes(look).items() if any(shows(p, words, spoken) for p in pics)}


def moments(look):
    """The look's day in order, as words (Wedding: getting ready, the ceremony, the portraits, dinner, the party)."""
    return [tuple(words) for words in (looks.looks().get(look or "", {}).get("moments") or [])]


def moment(pic, look, spoken=None):
    """Which moment of the day the photograph shows, by how many of its words are said of it; None when none is."""
    found = described(pic, spoken)
    counts = [len(_pattern(words).findall(found)) for words in moments(look)]
    return counts.index(max(counts)) if counts and max(counts) else None
