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
AT_MOST = 12        # texts written again in one story, in its one second pass: a bound on what that pass may cost
MOTIF = 4           # pages: a word on a fourth page is the magazine leaning on one image
THRICE = 3          # times: a word of meaning said three times on one page or spread ("grija", My Wedding pages 4-5)
# the formulas of a report, by language: a magazine says what is there instead ("the tiles were painted by hand")
FLAT = {
    "en": ("is part of", "are part of", "plays a role", "offers a", "offers an", "provides a", "serves as", "a sense of",
           "in the same measure", "at the same time", "it is worth", "stands as", "a variety of", "a range of",
           "adds a touch", "a festive note", "completes the", "creates an atmosphere", "create a warm", "for ever",
           "forever", "for the rest of their lives", "a day to remember", "we do not know", "we don't know",
           "no need to know", "nobody can tell",
           # the page spoken of, and a day told as weddings in general (Teo&Carlos: "On this page", "A wedding can hold")
           "on this page", "on these pages", "in this photo", "in this picture", "a wedding can", "a wedding takes",
           "a wedding asks", "a wedding day has", "a wedding day can", "weddings bring", "weddings are", "weddings have",
           "weddings can",
           # empty formulas that could close any page: say what these people did instead
           "it doesn't take much", "it does not take much", "finds its place", "find their place", "the day opens",
           "set off together", "walk off together", "everyone finds", "each finds"),
    "ro": ("face parte din", "fac parte din", "joacă un rol", "oferă o", "oferă un", "își are", "își au", "în aceeași măsură",
           "în același timp", "păstrează legătura cu", "se desfășoară", "un sentiment de", "o varietate de", "merită să",
           "completează", "o notă festivă", "adaugă o notă", "creează o atmosferă", "aduc o notă", "aduce o notă",
           "pentru totdeauna", "pentru tot restul vieții", "o zi de neuitat", "le va fi lumină", "nu aflăm", "nu știm dacă",
           "nu știm ce", "nu e nevoie să știm", "nimeni nu poate spune",
           "pe această pagină", "pe pagina aceasta", "în această fotografie", "în fotografia aceasta", "o nuntă poate",
           "o nuntă are", "o nuntă cere", "nunțile aduc", "nunțile sunt", "nunțile au",
           "nu e nevoie de multe", "nu este nevoie de multe", "nu trebuie mult", "își găsește rostul", "își găsesc rostul",
           "își găsește locul", "fiecare își găsește", "ziua se deschide", "pornesc împreună", "pornesc mai departe împreună",
           "se schimbă grija"),
    "fr": ("fait partie de", "font partie de", "joue un rôle", "offre un", "offre une", "un sentiment de", "à la fois",
           "dans la même mesure", "une variété de", "sur cette page", "un mariage peut", "les mariages"),
    "de": ("ist teil", "sind teil", "spielt eine rolle", "bietet eine", "bietet einen", "ein gefühl von", "zugleich",
           "eine vielzahl von", "auf dieser seite", "eine hochzeit kann", "hochzeiten sind"),
    "es": ("forma parte de", "forman parte de", "juega un papel", "ofrece un", "ofrece una", "una sensación de",
           "al mismo tiempo", "una variedad de", "en esta página", "una boda puede", "las bodas"),
    "it": ("fa parte di", "fanno parte di", "gioca un ruolo", "offre un", "offre una", "un senso di", "allo stesso tempo",
           "una varietà di", "in questa pagina", "un matrimonio può", "i matrimoni"),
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
# the same, anywhere in the sentence ("Teodora and Carlos, your day keeps everyone close")
SPOKEN_ANYWHERE = re.compile(r"\b(you|your|yours|voastră|vostru|voștri|voastre|vouă|tine|ta|tău|tale|tăi|vous|votre|vos|"
                             r"euch|euer|eure|dein|deine|vuestro|vuestra|tu|tus|vostro|vostra|tuo|tua)\b", re.I)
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


# a day told as weddings in general, whatever follows: "o nuntă se vede", "într-o nuntă", "weddings bring" (Carlos&Teo)
GENERAL = {
    "en": r"\b(?:a wedding(?: day)?|weddings) (?:can|could|is|are|has|have|takes|take|asks|ask|brings|bring|holds|hold|needs|need|makes|make|becomes|carries|gathers|shows|is about)\b",
    "ro": r"\b(?:o nuntă|într o nuntă|nunțile|la nunți|orice nuntă)\b",
    "fr": r"\b(?:un mariage|les mariages|tout mariage)\b",
    "de": r"\b(?:eine hochzeit|hochzeiten|jede hochzeit)\b",
    "es": r"\b(?:una boda|las bodas|toda boda)\b",
    "it": r"\b(?:un matrimonio|i matrimoni|ogni matrimonio)\b",
}


def in_general(text, language="en"):
    """The words that tell weddings in general instead of this one, or ""."""
    low = " ".join(re.sub(r"[^\w'’]+", " ", text.lower()).split())
    found = re.search(GENERAL.get(language, GENERAL["en"]), low)
    return found.group(0) if found else ""


# a list that tells nobody: "cineva aranjează, cineva așteaptă, cineva privește"
NOBODY = re.compile(r"\b(someone|somebody|cineva|quelqu'un|jemand|alguien|qualcuno)\b(?:[^.;:]{0,40}\b\1\b){2}", re.I)


def flat(text, language="en"):
    """The first formula of a report, or of a page that could be any page, in this text, or ""."""
    low = " ".join(re.sub(r"[^\w'’]+", " ", text.lower()).split())      # "On this page, Teodora": the comma is no word
    if found := NOBODY.search(text):
        return found.group(0)
    return next((f for f in FLAT.get(language, ()) + (FLAT["en"] if language != "en" else ()) if f" {f} " in f" {low} "), "")


# The turns a machine leans on, counted over the whole magazine: past the number a writer would use, the next text with
# one is sent back (once, like everything here). Only constructions that are certain, never a guess at meaning.
PER = 1500         # words: the numbers of TICS hold for a magazine this long, and grow with a longer one
TICS = {
    "en": (("not … but", r"\bnot\b[^.;:]{1,80}?\bbut\b", 2), ("without", r"\bwithout\b", 4), ("natural", r"\bnatural(ly)?\b", 1),
           ("close", r"\bclose\b", 5), ("the woman beside", r"\bthe (woman|man|girl|boy|lady) (beside|next to)\b", 1)),
    "ro": (("nu … ci", r"\bnu\b[^.;:]{1,80}?\bci\b", 2), ("fără să", r"\bfără să\b", 4), ("iar", r"\biar\b", 10),
           ("firesc", r"\bfiresc\w*", 1), ("aproape", r"\baproape\b", 6), ("sprijin", r"\bsprijin\w*", 3),
           ("femeia de lângă", r"\b(femeia|bărbatul|fata|băiatul|doamna|domnul) de lângă\b", 1)),
    "fr": (("ne … pas … mais", r"\bpas\b[^.;:]{1,80}?\bmais\b", 2), ("sans", r"\bsans\b", 4)),
    "de": (("nicht … sondern", r"\bnicht\b[^.;:]{1,80}?\bsondern\b", 2), ("ohne", r"\bohne\b", 4)),
    "es": (("no … sino", r"\bno\b[^.;:]{1,80}?\bsino\b", 2), ("sin", r"\bsin\b", 4)),
    "it": (("non … ma", r"\bnon\b[^.;:]{1,80}?\bma\b", 2), ("senza", r"\bsenza\b", 4)),
}
JOLTS = 3          # short sentences in a row: a text that reads in jolts
SHORT = 6          # words: a short sentence
# A sentence that lists things ("gold paper, pink scissors and a red bauble") is not looked for here: without grammar it
# cannot be told from a warm run of actions ("fingers untie, the grown-ups wait"), and sending those back would cost the
# warmth we want. The Writer's rules keep things from being listed.


def stiff(text):
    """Why a text sounds written rather than told, or "": a run of short sentences that reads in jolts. A person telling
    it joins the thoughts."""
    run = 0
    for s in re.split(r"(?<=[.!?…])\s+", " ".join(text.split())):
        run = run + 1 if s and len(words(s)) <= SHORT else 0
        if run >= JOLTS:
            return "reads in short jolts: join the sentences as somebody telling it would"
    return ""


def motifs(text, owned):
    """The words that carry the image of a text: not a name (written with a capital inside a sentence), not the owner's."""
    found = set()
    for i, w in enumerate(WORD.findall(text)):
        low = w.lower()
        if i and w[0].isupper() or len(low) < 5 or low in COMMON or low in PLAIN or low in owned:
            continue
        found.add(stem(low))
    return found


ALIKE_TITLE = 5     # words: two titles this short that share a word of meaning are read as one title said again


def alike_headline(w, own, others):
    """The other headline this one is built like, or "": both short, and sharing a word that carries meaning (“Toți
    aproape”, “Copiii aproape”), the owner's names apart."""
    if len(w) > ALIKE_TITLE:
        return ""
    mine = {stem(x) for x in w if len(x) >= LONG and x not in own and x not in COMMON and x not in PLAIN}
    return next((h for h, _ in others if len(h.split()) <= ALIKE_TITLE and mine & {
        stem(x) for x in h.split() if len(x) >= LONG and x not in own and x not in COMMON and x not in PLAIN}), "")


def unjoined(text, language="ro", keep=1):
    """The text with the joining “, iar” kept `keep` times at most in each paragraph: past that the thought starts a sentence
    of its own (“…, iar copiii râd” → “…. Copiii râd”). Certain in Romanian grammar, and done by us, never asked of the
    Writer again. Other languages are left as they are."""
    if language != "ro":
        return text

    def one(paragraph):
        seen = [0]

        def cut(m):
            seen[0] += 1
            if seen[0] <= keep:
                return m.group(0)
            after = m.group(2)
            return f". {after[:1].upper()}{after[1:]}"
        return re.sub(r",\s+(iar)\s+(\w)", cut, paragraph, flags=re.I)
    return "\n".join(one(p) for p in text.split("\n"))


def echoes(texts, owned="", language="en"):
    """`texts`: [(key, article, kind, text)] in the order of the magazine, `article` the same for paragraphs of one
    article (they are one piece and read on from each other). `owned`: the owner's words (title, brief), which are free
    to come back. Returns {key: reason} for the later text of every pair that a reader would notice: at most AT_MOST,
    what a reader minds most first (a badge spoken to them, a headline said twice, the words of a report, a turn a machine
    leans on), then texts that begin alike or read in jolts, then a phrase or an image used again. Every text is counted,
    whatever else it is sent back for, so the numbers hold for the whole magazine."""
    own = set(words(owned))
    openings, headlines, used, images, leaned = {}, {}, {}, {}, set()
    on_page, thrice = {}, set()                         # how often each word of meaning comes on each page or spread
    length = max(1.0, sum(len(words(t)) for *_, t in texts) / PER)       # a longer magazine may use each turn more often
    tics = [(name, re.compile(rx, re.I), round(most * length)) for name, rx, most in TICS.get(language, TICS["en"])]
    counted = {name: 0 for name, _, _ in tics}
    candidates = []                                     # (how much a reader minds it, order, key, reason)
    for order, (key, article, kind, text) in enumerate(texts):
        w = words(text)
        if not w:
            continue
        reasons = []                                    # (how much a reader minds it, reason): 0 most
        if "headline" in kind or "subhead" in kind:
            plain = " ".join(w)
            if plain in headlines and headlines[plain] != article:
                reasons.append((0, "repeats the headline of another page"))
            elif len(w) >= 3 and (other := next((h for h, a in headlines.items() if a != article and len(h.split()) >= 3
                                                and (f" {h} " in f" {plain} " or f" {plain} " in f" {h} ")), "")):
                reasons.append((0, f"says again the headline “{other}” of another page"))
            elif short_ := alike_headline(w, own, [(h, a) for h, a in headlines.items() if a != article]):
                reasons.append((0, f"is built like the headline “{short_}” of another page: find a title of its own"))
            headlines.setdefault(plain, article)
        if re.search(r"\btip( \d+)?$", kind) and (SPOKEN.search(text) or SPOKEN_ANYWHERE.search(text)):     # a badge's words
            reasons.append((0, "speaks to the reader: state the small fact itself, as a magazine does"))
        if len(w) > OPENING and (formula := flat(text, language)):
            reasons.append((1, f"says “{formula}”, the words of a report: say what is there instead"))
        elif len(w) > OPENING and (told := in_general(text, language)):
            reasons.append((1, f"tells the day as weddings in general (“{told}”): tell what these people did instead"))
        spread = str(article).split(":")[0]
        counted_here = on_page.setdefault(spread, {})
        for i, x in enumerate(WORD.findall(text)):
            low_ = x.lower()
            if i and x[0].isupper() or len(low_) < 5 or low_ in COMMON or low_ in PLAIN or low_ in own:
                continue
            st = stem(low_)
            counted_here[st] = counted_here.get(st, 0) + 1
            if counted_here[st] == THRICE and (spread, st) not in thrice:
                thrice.add((spread, st))
                reasons.append((1, f"says “{low_}” a third time on these pages: say it once, and the rest another way"))
        heavy = 0                                       # how many of the turns over the limit this text holds
        for name, pattern, most in tics:
            mine = len(pattern.findall(text))
            if mine and counted[name] + mine > most:
                heavy += mine
                reasons.append((1, f"uses “{name}” {mine} times here, and the magazine already has it {counted[name]} times: "
                                   f"keep it once at most, joining the thoughts another way" if mine > 1 and counted[name]
                                else f"uses “{name}” again, as the magazine already has {counted[name]} times: say it another way"
                                if counted[name] else f"uses “{name}” {mine} times, more than a writer would: say it another way"))
            counted[name] += mine
        if len(w) > OPENING:
            start = " ".join(w[:OPENING])
            if start in openings and openings[start] != key:     # paragraphs of one article too: each opens anew
                reasons.append((2, "begins like another text"))
            openings.setdefault(start, key)
        if len(w) > 12 and "headline" not in kind and "glance" not in kind and (why := stiff(text)):
            reasons.append((2, why))
        if len(w) > OPENING:
            mine = phrases(text, own)
            again = next((p for p in sorted(mine) if p in used and used[p] != article), "")
            if again:
                reasons.append((3, f"says “{again}” again"))
            for p in mine:
                used.setdefault(p, article)
            page = str(article).split(":")[0]           # the columns of one page are one piece
            for m in sorted(motifs(text, own)):
                images.setdefault(m, [])
                if page not in images[m]:
                    images[m].append(page)
                if len(images[m]) == MOTIF and images[m][-1] == page and m not in leaned:
                    leaned.add(m)
                    word = next(x for x in WORD.findall(text) if stem(x.lower()) == m)
                    reasons.append((3, f"leans again on “{word.lower()}”, as {len(images[m]) - 1} other pages do: find another image"))
        if reasons:
            minds = min(r[0] for r in reasons)
            reason = "; ".join(r for m, r in reasons if m == minds)          # all a reader minds as much, in one note
            # of the texts a reader minds alike, those with the most turns first: one note takes them all away
            candidates.append((minds, -heavy if minds == 1 else 0, order, key, reason))
    chosen = sorted(candidates)[:AT_MOST]
    return {key: reason for *_, key, reason in sorted(chosen, key=lambda c: c[2])}
