"""The Proofreader, in our words: the names the owner gave us are spelled as the owner spells them. A word one letter away
from one of their names ("Anna" for "Ana", "Mihail" for "Mihai") is taken for it. Without AI.

Only a name is a name: what the owner wrote under "Names, place and date" and the names in the chats. A title or a story
has other words with a capital letter ("Our Wedding", "Vara", "Marea"), and those are nobody's name. A name takes endings
in many languages ("Andreei", "Emmas", "Lenas"), and one more letter at the end can be somebody else ("Dan", "Dana"): a
word that differs only there is left alone."""
import re

NAME = re.compile(r"\b[^\W\d_][^\W\d_'’-]{2,}\b")
SHORTEST = 4        # letters: shorter names are too easily another word
ENDINGS = set("aeiouyăâîșsmn")       # letters that a case, a plural or another name ends in
STARTS = re.compile(r"(?:^|[.!?…:]|\n)[\s\"“”„»«'’(–—-]*$")
MONTHS = set("""january february march april june july august september october november december
ianuarie februarie martie aprilie iunie iulie septembrie octombrie noiembrie decembrie
janvier février mars avril juin juillet août septembre octobre novembre décembre
januar februar märz juni juli oktober dezember enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre
gennaio febbraio aprile maggio giugno luglio settembre ottobre dicembre janeiro fevereiro março maio junho julho setembro outubro novembro dezembro
januari februari maart mei augustus""".split())


def names(owned):
    """The owner's names: their words with a capital letter, as they wrote them."""
    return {w for w in NAME.findall(owned) if w[:1].isupper() and len(w) >= SHORTEST - 1 and w.lower() not in MONTHS}


def _slip(name, word):
    """How `word` differs from `name`, by one letter: "" (not at all, or by more), "doubled" (one letter written twice, or once
    instead of twice) or "letter". An ending is no slip."""
    if name == word or abs(len(name) - len(word)) > 1:
        return ""
    if len(name) == len(word):
        apart = [i for i, (x, y) in enumerate(zip(name, word)) if x != y]
        return "letter" if len(apart) == 1 and apart[0] < len(name) - 1 else ""
    short, long_ = sorted((name, word), key=len)
    at = next((i for i, (x, y) in enumerate(zip(short, long_)) if x != y), len(short))
    if long_[:at] + long_[at + 1:] != short:
        return ""
    if at and long_[at] == long_[at - 1]:
        return "doubled"
    if at == len(short) and (len(name) > len(word) or long_[at] in ENDINGS):
        return ""
    return "letter"


def spelled(text, owned_names, said=""):
    """The text with the owner's names spelled their way. `said`: everything else the owner wrote; their words are right."""
    if not owned_names:
        return text
    lower, right = {n.lower() for n in owned_names}, {w.lower() for w in NAME.findall(said)}

    def fix(match):
        word = match.group(0)
        low = word.lower()
        if not word[:1].isupper() or low in lower or low in right or len(word) < SHORTEST:
            return word
        near = [(n, slip) for n in owned_names if n[0].lower() == low[0] and (slip := _slip(n.lower(), low))]
        if len(near) != 1 or near[0][1] != "doubled" and STARTS.search(text[:match.start()]):
            return word                     # any word has a capital letter at the start of a sentence
        return near[0][0]
    return NAME.sub(fix, text)
