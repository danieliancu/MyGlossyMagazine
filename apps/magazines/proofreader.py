"""The Proofreader, in our words: the names the owner gave us are spelled as the owner spells them. A word one letter away
from one of their names ("Anna" for "Ana", "Mihail" for "Mihai") is taken for it. Without AI."""
import re

NAME = re.compile(r"\b[^\W\d_][^\W\d_'’-]{2,}\b")
SHORTEST = 4        # letters: shorter names are too easily another word


def names(owned):
    """The owner's names: their words with a capital letter, as they wrote them."""
    return {w for w in NAME.findall(owned) if w[:1].isupper() and len(w) >= SHORTEST - 1}


def _one_apart(a, b):
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    short, long_ = sorted((a, b), key=len)
    return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))


def spelled(text, owned_names):
    """The text with the owner's names spelled their way."""
    if not owned_names:
        return text
    lower = {n.lower(): n for n in owned_names}

    def fix(match):
        word = match.group(0)
        if not word[:1].isupper() or word.lower() in lower or len(word) < SHORTEST:
            return word
        near = [n for low, n in lower.items() if len(n) >= SHORTEST - 1 and low[0] == word[0].lower() and _one_apart(low, word.lower())]
        return near[0] if len(near) == 1 else word
    return NAME.sub(fix, text)
