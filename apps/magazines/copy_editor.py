"""The Copy Editor: reads the whole story once it is written and finds what a reader would notice twice, without AI:
two texts that begin alike, two headlines that say the same, a turn of phrase used on two pages, a word that comes back on
page after page as the image of the magazine, and the flat formulas of a report ("is part of", "offers") where a magazine
says what is seen. Only the later text of each is written again, once; what the owner told us (names, places) may come
back as often as it is needed."""
import re
import unicodedata

WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?")
OPENING = 3         # words: two texts that begin with the same three words begin alike
LONG = 4            # letters: a word that carries meaning, as against "the", "and", "with"
AT_MOST = 8         # texts written again in one story: a bound on what the second pass may cost
MOTIF = 4           # pages: a word on a fourth page is the magazine leaning on one image
# the formulas of a report, by language: a magazine says what is there instead ("the tiles were painted by hand")
FLAT = {
    "en": ("is part of", "are part of", "plays a role", "offers a", "offers an", "provides a", "serves as", "a sense of",
           "in the same measure", "at the same time", "it is worth", "stands as", "a variety of", "a range of"),
    "ro": ("face parte din", "fac parte din", "joacă un rol", "oferă o", "oferă un", "își are", "își au", "în aceeași măsură",
           "în același timp", "păstrează legătura cu", "se desfășoară", "un sentiment de", "o varietate de", "merită să"),
    "fr": ("fait partie de", "font partie de", "joue un rôle", "offre un", "offre une", "un sentiment de", "à la fois",
           "dans la même mesure", "une variété de"),
    "de": ("ist teil", "sind teil", "spielt eine rolle", "bietet eine", "bietet einen", "ein gefühl von", "zugleich",
           "eine vielzahl von"),
    "es": ("forma parte de", "forman parte de", "juega un papel", "ofrece un", "ofrece una", "una sensación de",
           "al mismo tiempo", "una variedad de"),
    "it": ("fa parte di", "fanno parte di", "gioca un ruolo", "offre un", "offre una", "un senso di", "allo stesso tempo",
           "una varietà di"),
}
# the long little words of each language, that come back on every page without being an image
PLAIN = set("""
there their where which while about after before every other another again still never always often under above
between through around without within across along among because before behind beside beyond during almost little
fiecare pentru printre dintre între despre după până unde lângă spre toate toată toți altă altul alte aceeași același
acest această aceste acești acolo atunci când cum care căre doar încă deja foarte mult multe puțin fără către
asupra decât dincolo înainte după-amiaza rămâne rămân devine devin poate pot fost este sunt avea aveau rând
chaque entre après avant toujours encore jamais depuis pendant comme aussi autre autres leurs dans sous
zwischen nach immer wieder schon durch unter über einer einem einen diese dieser jeder ohne seine ihre
entre después antes siempre todavía nunca desde durante sobre otras otros cada cuando donde
sempre ancora dopo prima mentre senza sopra sotto ogni altri altre quando dove questo questa
""".split())
# a side story states a fact: words that speak to the reader or give advice, in the languages we write
SPOKEN = re.compile(r"^\W*(for you|you|your|try|don't miss|remember|pentru voi|pentru tine|voi |tu |încercați|nu ratați|"
                    r"amintiți|pour vous|vous|n'oubliez|für euch|für sie|ihr |para vosotros|para ti|per voi|per te)\b", re.I)
ENDINGS = ("urilor", "ului", "elor", "ilor", "ele", "ile", "uri", "ul", "lor", "es", "ii", "s", "a", "e", "i", "u")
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


def stem(word):
    """A word without its accents and its usual endings, so that "scară", "scara" and "scările" are one."""
    plain = "".join(c for c in unicodedata.normalize("NFD", word.lower()) if unicodedata.category(c) != "Mn")
    for ending in ENDINGS:
        if plain.endswith(ending) and len(plain) - len(ending) >= 4:
            return plain[:-len(ending)]
    return plain


def flat(text, language="en"):
    """The first formula of a report in this text, or ""."""
    low = " ".join(text.lower().split())
    return next((f for f in FLAT.get(language, ()) + (FLAT["en"] if language != "en" else ()) if f" {f} " in f" {low} "), "")


def motifs(text, owned):
    """The words that carry the image of a text: not a name (written with a capital inside a sentence), not the owner's."""
    found = set()
    for i, w in enumerate(WORD.findall(text)):
        low = w.lower()
        if i and w[0].isupper() or len(low) < 5 or low in COMMON or low in PLAIN or low in owned:
            continue
        found.add(stem(low))
    return found


def echoes(texts, owned="", language="en"):
    """`texts`: [(key, article, kind, text)] in the order of the magazine, `article` the same for paragraphs of one
    article (they are one piece and read on from each other). `owned`: the owner's words (title, brief), which are free
    to come back. Returns {key: reason} for the later text of every pair that a reader would notice."""
    own = set(words(owned))
    found, openings, headlines, used, images, leaned = {}, {}, {}, {}, {}, set()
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
        if not reason and re.search(r"\btip( \d+)?$", kind) and SPOKEN.search(text):     # "letter tip": a badge's words
            reason = "speaks to the reader: state the small fact itself, as a magazine does"
        if not reason and len(w) > OPENING and (formula := flat(text, language)):
            reason = f"says “{formula}”, the words of a report: say what is there instead"
        if len(w) > OPENING:                             # every text counts for the images, whatever else it is sent back for
            page = str(article).split(":")[0]           # the columns of one page are one piece
            for m in sorted(motifs(text, own)):
                images.setdefault(m, [])
                if page not in images[m]:
                    images[m].append(page)
                if len(images[m]) == MOTIF and images[m][-1] == page and not reason and m not in leaned:
                    leaned.add(m)
                    word = next(x for x in WORD.findall(text) if stem(x.lower()) == m)
                    reason = f"leans again on “{word.lower()}”, as {len(images[m]) - 1} other pages do: find another image"
        if reason:
            found[key] = reason
        if len(found) >= AT_MOST:
            break
    return found
