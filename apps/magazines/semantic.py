"""The search by meaning: which pages answer what somebody typed, also when they use other words or misspell them.

Everything is worked out here, from config/search.json (what each page is also called) and config/meanings.json (which words
mean nearly the same). Nothing that is typed leaves the server."""
import json
import math
import re
import unicodedata
from functools import lru_cache

from django.conf import settings

MOST = 8
SMALL = frozenset("""a about all am an and any are as at be by can do does for from get give has have her his how i in into is it its
    like look looking magazine magazines make making me my need photo photos picture pictures of on or our some something that the their them there these they thing
    things this to us want was we what when where which who will with would you your""".split())
NAME, ALSO, TEXT = 1.0, 0.6, 0.12                  # a word in the name of a page counts most, one in the line under it least
MEANT = 0.8                                        # another word for it
CLOSE = 0.3                                        # of the best answer: what is further away is left out


def plain(text):
    """ "Mother’s Day" is "mothers day", "Crème" is "creme" """
    text = re.sub(r"['’]", "", "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)).lower())
    return " ".join(re.findall(r"[^\W_]+", text))


@lru_cache(maxsize=20000)
def stem(word):
    """Marry, marries and married are one word; so are bake and baking."""
    for end, put in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        rest = word[:-len(end)] + put
        if word.endswith(end) and not word.endswith("ss") and len(rest) >= 3 and re.search("[aeiouy]", rest):
            word = rest[:-1] if len(rest) > 3 and end in ("ing", "ed") and rest[-1] == rest[-2] and rest[-1] not in "lsz" else rest
            break
    return re.sub("y$", "i", re.sub("e$", "", word)) if len(word) > 3 else word


def slips(a, b, most):
    """How many letters are wrong, missing, too many or swapped between two words; None for more than `most`."""
    if abs(len(a) - len(b)) > most:
        return None
    before, row = None, list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        older, before, row = before, row, [i]
        for j, y in enumerate(b, 1):
            cost = min(before[j] + 1, row[j - 1] + 1, before[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                cost = min(cost, older[j - 2] + 1)
            row.append(cost)
        if min(row) > most:
            return None
    return row[-1] if row[-1] <= most else None


def alike(typed, word):
    """0 to 1: the same word, another form of it, or the beginning of it while somebody is still typing."""
    if typed == word:
        return 1
    if stem(typed) == stem(word):
        return 0.95
    return 0.85 if word.startswith(typed) else 0


def misspelt(typed, word):
    """0 to 1: the word somebody meant, also when it is not finished yet."""
    if len(typed) < 4 or len(word) < 4 or typed[0] != word[0] and len(typed) < 6:
        return 0
    most = 1 if len(typed) < 7 else 2
    whole = slips(typed, word, most)
    if whole is not None:
        return 0.75 - 0.15 * whole + 0.15
    begun = min((n for k in (-1, 0, 1) if len(typed) + k < len(word) and (n := slips(typed, word[:len(typed) + k], 1)) is not None), default=None)
    return 0.5 if begun is not None and len(typed) > 4 else 0


@lru_cache(maxsize=1)
def meanings():
    """{word or phrase: the words it stands for}, from {"words of our pages": "another word, a phrase, ..."}"""
    found = {}
    for ours, others in json.loads((settings.BASE_DIR / "config" / "meanings.json").read_text("utf-8")).items():
        for other in others.split(","):
            found.setdefault(plain(other), set()).update(plain(ours).split())
    return found


@lru_cache(maxsize=4096)
def meant(typed, fits):
    """{word of our pages: how surely it is meant} for one word that was typed. `fits`: alike or misspelt."""
    sure = {}
    for other, ours in meanings().items():
        if " " not in other and (typed == other or len(typed) > 2) and (how := fits(typed, other)):
            for word in ours:
                sure[word] = max(sure.get(word, 0), how * MEANT)
    return sure


def _best(entry, typed, fits):
    """How well one word that was typed suits one page."""
    best = 0
    for weight, words in entry["_in"]:
        if weight == TEXT and (fits is misspelt or len(typed) < 4):
            continue
        for word in words:
            best = max(best, weight * fits(typed, word))
    return max([best, *(weight * how for ours, how in meant(typed, fits).items() for weight, words in entry["_in"]
                        if weight != TEXT and any(stem(ours) == stem(word) for word in words))])


def prepared(entry):
    """A page with its words taken apart, once."""
    name = plain(entry["name"]).split()
    telling = [w for w in name if w not in SMALL] or name
    return entry | {"_in": [(NAME - 0.05 * min(len(telling) - 1, 3), telling), (ALSO, plain(entry["words"]).split()),
                            (TEXT, [w for w in plain(f"{entry['group']} {entry['text']}").split() if w not in SMALL])]}


def find(question, entries):
    """The pages that answer the question, the best first. `entries`: from prepared()."""
    said = plain(question[:60])
    asked = []                                     # one {position of the page: how well it suits} for each word
    for phrase, ours in meanings().items():        # "tie the knot" means more than its words
        if " " in phrase and f" {phrase} " in f" {said} ":
            said = f" {said} ".replace(f" {phrase} ", " ").strip()
            if suits := {i: s for i, e in enumerate(entries) if (s := max(_best(e, word, alike) for word in ours))}:     # no page may be about it
                asked.append(suits)
    words = list(dict.fromkeys(said.split()))
    words = [w for w in words if w not in SMALL] or ([] if asked else words)
    for word in words:
        for fits in (alike, misspelt):             # a slip is only looked for in a word that says nothing as it stands
            suits = {i: s for i, e in enumerate(entries) if (s := _best(e, word, fits))}
            if suits:
                asked.append(suits)
                break
    scores = {}
    for suits in asked:
        rare = math.log(1 + len(entries) / len(suits))                  # "gift" suits many pages, "grandma" only a few
        for i, s in suits.items():
            scores[i] = scores.get(i, 0) + s * rare
    ranked = sorted(scores, key=lambda i: -scores[i])
    return [entries[i] for i in ranked if scores[i] >= CLOSE * scores[ranked[0]]][:MOST]
