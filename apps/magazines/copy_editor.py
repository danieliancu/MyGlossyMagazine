"""The Copy Editor: reads the whole story once it is written and finds what a reader would notice twice, without AI:
two texts that begin alike, two headlines that say the same, a turn of phrase used on two pages. Only the later text of
each pair is written again, once; what the owner told us (names, places) may come back as often as it is needed."""
import re

WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?")
OPENING = 3         # words: two texts that begin with the same three words begin alike
LONG = 4            # letters: a word that carries meaning, as against "the", "and", "with"
AT_MOST = 8         # texts written again in one story: a bound on what the second pass may cost
COMMON = {
    "that", "this", "with", "from", "have", "were", "they", "them", "their", "there", "then", "than", "when", "where",
    "what", "which", "while", "into", "onto", "over", "under", "about", "after", "before", "each", "every", "some", "more",
    "most", "much", "many", "only", "just", "also", "still", "even", "very", "been", "being", "will", "would", "could",
    "should", "your", "yours", "ours", "here", "these", "those", "such", "both", "other", "another", "once", "again",
}


def words(text):
    return [w.lower() for w in WORD.findall(text)]


def _meaningful(word, owned):
    return len(word) >= LONG and word not in COMMON and word not in owned


def phrases(text, owned):
    """The text's turns of phrase: three words in a row of which at least two carry meaning that the owner did not give."""
    found, w = set(), words(text)
    for i in range(len(w) - 2):
        three = w[i:i + 3]
        if sum(_meaningful(x, owned) for x in three) >= 2:
            found.add(" ".join(three))
    return found


def echoes(texts, owned=""):
    """`texts`: [(key, article, kind, text)] in the order of the magazine, `article` the same for paragraphs of one
    article (they are one piece and read on from each other). `owned`: the owner's words (title, brief), which are free
    to come back. Returns {key: reason} for the later text of every pair that a reader would notice."""
    own = set(words(owned))
    found, openings, headlines, used = {}, {}, {}, {}
    for key, article, kind, text in texts:
        w = words(text)
        if not w:
            continue
        reason = ""
        if "headline" in kind or "subhead" in kind:
            plain = " ".join(w)
            if plain in headlines and headlines[plain] != article:
                reason = "the same headline as another page"
            headlines.setdefault(plain, article)
        if not reason and len(w) > OPENING:
            start = " ".join(w[:OPENING])
            if start in openings and openings[start] != article:
                reason = "begins like another text"
            openings.setdefault(start, article)
        if not reason and len(w) > OPENING:
            mine = phrases(text, own)
            again = next((p for p in sorted(mine) if p in used and used[p] != article), "")
            if again:
                reason = f"says “{again}” again"
            for p in mine:
                used.setdefault(p, article)
        if reason:
            found[key] = reason
        if len(found) >= AT_MOST:
            break
    return found
