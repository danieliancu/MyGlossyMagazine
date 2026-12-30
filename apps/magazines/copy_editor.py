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
AT_MOST = 18        # texts written again in one story, in its one second pass: a bound on what that pass may cost
OFTEN = 5           # times in a magazine of PER words: a word of meaning said more often is the magazine leaning on it ("aproape" 20 times, Our Wedding)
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


# a list that tells nobody: "cineva aranjează, cineva așteaptă, cineva privește", also across a full stop and with its
# "else" ("cineva a ales, cineva a tăiat. Altcineva a strâns hârtia": Christmas Party)
NOBODY = re.compile(r"\b(someone|somebody|cineva|quelqu'un|jemand|alguien|qualcuno)\b(?:[^.;:]{0,40}\b\1\b){2}", re.I)
SOMEBODY = re.compile(r"\b(?:someone|somebody|someone else|altcineva|cineva|quelqu'un|jemand|alguien|qualcuno)\b", re.I)
NOBODY_SPAN = 160   # characters: three of them this close are a list of nobody
# a machine describing a picture names a thing "an object" and a person "an adult": a magazine says what or who it is,
# or leaves it out (Christmas Party: "un obiect roșu", "mâna unui adult")
VISION = {
    "en": r"\b(?:an?|the) (?:\w+ )?(?:object|item|adult|person|individual)s?\b",
    "ro": r"\b(?:un|unui|o|unei|niște|câteva|câțiva) (?:\w+ )?(?:obiect|obiecte|obiectul|adult|adulți|adultului|persoană|persoane|persoanei|individ)\b",
    "fr": r"\b(?:un|une|des|l') ?(?:\w+ )?(?:objet|objets|adulte|adultes|personne|individu)\b",
    "de": r"\b(?:ein|eine|einen|einem|einer)\s(?:\w+ )?(?:objekt|gegenstand|erwachsene[rn]?|person)\b",
    "es": r"\b(?:un|una|unos|unas) (?:\w+ )?(?:objeto|objetos|adulto|adultos|persona|individuo)\b",
    "it": r"\b(?:un|una|uno|degli|alcuni) (?:\w+ )?(?:oggetto|oggetti|adulto|adulti|persona|individuo)\b",
}


def nobody(text):
    """Three “someone” close together, whatever their form ("cineva", "altcineva"), even across sentences: the words."""
    found = list(SOMEBODY.finditer(text))
    for i in range(len(found) - 2):
        if found[i + 2].end() - found[i].start() <= NOBODY_SPAN:
            return text[found[i].start():found[i + 2].end()]
    return ""


def seen_by_a_machine(text, language="en"):
    """The words that call a thing an object or a person an adult, as a machine describing a picture does, or ""."""
    low = " ".join(re.sub(r"[^\w']+", " ", text.lower()).split())
    found = re.search(VISION.get(language, VISION["en"]), low)
    return found.group(0) if found else ""


# the same empty formulas whatever form their verb takes ("nu e nevoie", "nu era nevoie", "nu cere vorbe mari"): matched
# on the text as flat() reads it, its punctuation turned to spaces ("dintr-o" is "dintr o")
ROOTS = {
    "en": (r"\b(?:there is |there was |there's )?no need (?:for|of|to)\b", r"\b(?:does not|doesn't|did not|didn't) (?:need|take|ask for) (?:much|many|words|more)\b",
           r"\bfrom hand to hand\b", r"\b(?:finds?|found) (?:its|their|his|her) (?:place|purpose|way)\b", r"\beach (?:with|in) (?:its|their) own (?:place|purpose|way)\b",
           # words not needed, and what speaks for itself (Christmas: "their closeness needs no words")
           r"\b(?:needs?|needed) no (?:words|explanation|introduction)\b", r"\b(?:no|without) words? (?:is |are |were |was )?(?:needed|necessary)\b",
           r"\b(?:do|does|did)(?: not|n't) need (?:words|to say|to be told)\b", r"\b(?:nobody|no one) (?:has|had|needs|needed) to (?:tell|ask|say|show)\b",
           r"\bspeaks? (?:volumes|for (?:itself|themselves))\b", r"\bsays? (?:it all|everything|more than words)\b", r"\bbeyond words\b",
           # time stopped, the fairy tale, the new chapter, the moment never forgotten
           r"\btime (?:seems?|seemed) to (?:stop|stand still|slow)\b", r"\btime (?:stops|stopped|stood still)\b", r"\bfrozen in time\b",
           r"\blike (?:a scene )?(?:in|from|out of) a (?:fairy ?tale|film|movie|dream|storybook)\b", r"\bstraight out of a\b",
           r"\b(?:a|the) (?:new|next) chapter\b", r"\bhappily ever after\b", r"\bonce in a lifetime\b", r"\bunforgettable\b",
           r"\b(?:moments?|days?|nights?) to remember\b", r"\bmemories (?:that )?(?:will )?last(?:ing)? (?:a|for a) lifetime\b", r"\bcherished memories\b",
           # the words a machine writes by: magic, symphony, testament, tapestry, what is clear
           r"\bthe magic of\b", r"\bpure magic\b", r"\ba (?:symphony|tapestry|celebration|feast) of\b", r"\b(?:a |is a )?testament to\b",
           r"\btapestry\b", r"\bwithout (?:a )?doubt\b", r"\bit(?: is|'s) (?:clear|evident|obvious) that\b", r"\bone thing is (?:certain|sure)\b",
           r"\bneedless to say\b", r"\bevery (?:single |little )?detail\b", r"\bthe (?:little|small|simple) things\b", r"\bat the (?:very )?heart of\b",
           r"\bthe (?:very )?essence of\b", r"\bmore than just\b", r"\bin a world where\b", r"\bcomes? full circle\b", r"\blove (?:is|was) in the air\b",
           r"\bbreathtaking\b", r"\bnestled\b", r"\bdelves?\b"),
    "ro": (r"\bnu (?:e|este|era|a fost|mai e|mai este|mai era) nevoie\b", r"\bnu (?:cere|cer|cerea|cereau|trebuie|trebuia) (?:mult|multe|nimic|vorbe|cuvinte)\b",
           r"\b(?:dintr o|din) mână în (?:alta|mână)\b", r"\b(?:își|și) găse(?:ște|sc|șteau|a|au|ască|sește|sesc) (?:rostul|locul|drumul)\b",
           r"\b(?:își|și) (?:a|au) găsit (?:rostul|locul|drumul)\b", r"\bfiecare (?:cu|își are) (?:rostul|locul|rolul) (?:lui|ei|său)\b", r"\b(?:își|și) are rostul\b",
           # nevoia care nu e (Christmas: "Apropierea lor nu are nevoie de vorbe", "Nimeni nu pare să aibă nevoie să le dea indicații")
           r"\bnu (?:are|au|avea|aveau|a avut|au avut|mai are|mai au|pare să aibă|par să aibă|părea să aibă|păreau să aibă) nevoie\b",
           r"\b(?:nimeni|nimic) nu (?:trebuie|trebuia|a trebuit) să (?:le |i |îi |o |îl |ne )?(?:spună|arate|ceară|explice|cheme|dea)\b",
           r"\bfără să (?:fie|fi fost) nevoie\b", r"\bfără (?:prea multe |multe )?(?:vorbe|cuvinte)\b", r"\bdincolo de (?:vorbe|cuvinte)\b",
           r"\b(?:vorbește|vorbesc|vorbea|vorbeau) de la sine\b", r"\b(?:spune|spun|spunea|spuneau) (?:totul|mai mult decât (?:orice|o mie de|multe))\b",
           # timpul oprit, basmul, capitolul nou, ce nu se uită
           r"\btimpul (?:pare|părea) să (?:stea|se oprească|încetinească)\b", r"\btimpul (?:stă|stătea|a stat) în loc\b", r"\btimpul se (?:oprește|oprea|a oprit)\b",
           r"\bca (?:într o|într un|în) (?:poveste|basm|film|vis|povești)\b", r"\bde poveste\b",
           r"\b(?:un nou capitol|un capitol nou|o nouă etapă|un nou început)\b", r"\b(?:momente|clipe|amintiri|o zi|zile|seară|o seară) de neuitat\b",
           r"\bamintiri pentru (?:o viață|toată viața)\b", r"\bo zi ca nicio alta\b",
           # cuvintele după care scrie o mașină: magia, simfonia, atmosfera, ce e clar
           r"\b(?:magia|farmecul) (?:momentului|sărbătorilor|zilei|serii|clipei|crăciunului|unei|unui)\b",
           r"\bo (?:simfonie|explozie|paletă|poveste|lecție) de (?:culori|emoții|arome|sentimente|lumini|iubire|dragoste|răbdare)\b",
           r"\bo poveste de (?:iubire|dragoste)\b", r"\b(?:atmosfera|aerul|spiritul) (?:de sărbătoare|sărbătorilor|crăciunului|festiv)\b",
           r"\bemoția (?:momentului|clipei|zilei)\b", r"\b(?:au|are|avem|aveau|a avut|au avut|vor avea) parte de\b", r"\btot ce înseamnă\b",
           r"\bcu (?:siguranță|certitudine)\b", r"\bfără (?:nicio )?îndoială\b", r"\b(?:e|este|era) (?:clar|evident|limpede) că\b",
           r"\bun lucru e sigur\b", r"\bnu (?:e|este) de mirare\b", r"\bnu întâmplător\b", r"\bfiecare detaliu\b",
           r"\bdetaliile fac (?:diferența|totul)\b", r"\blucrurile (?:mărunte|simple|mici) (?:fac|contează|sunt)\b", r"\bîn toată (?:splendoarea|frumusețea)\b",
           r"\bdin tot sufletul\b", r"\bîn inima (?:sărbătorii|zilei|familiei|poveștii)\b", r"\bde la sine înțeles\b"),
    "fr": (r"\bpas besoin de\b", r"\bde main en main\b", r"\b(?:trouve(?:nt)?|a trouvé|ont trouvé) (?:sa|leur) place\b",
           r"\b(?:se passe|se passent|se passaient) de (?:mots|paroles|commentaires)\b", r"\bsans (?:un mot|mots|paroles)\b", r"\bau delà des mots\b",
           r"\bparle(?:nt)? d[ '’](?:lui|elle|eux|elles) m[eê]mes?\b", r"\b(?:dit|disent) tout\b",
           r"\ble temps (?:semble |semblait )?(?:s[ '’]arr[eê]ter|s[ '’]arr[eê]te|s[ '’]est arr[eê]té|suspendu|figé)\b", r"\bcomme dans (?:un conte|un film|un r[eê]ve)\b",
           r"\b(?:un )?nouveau (?:chapitre|départ)\b", r"\b(?:moments|souvenirs|instants|une journée|un jour) (?:inoubliables?|magiques?)\b",
           r"\bla magie (?:de|du|des)\b", r"\bune (?:symphonie|explosion|palette) de\b", r"\bun (?:véritable )?témoignage de\b",
           r"\b(?:sans|nul) doute\b", r"\bil est (?:clair|évident) que\b", r"\bchaque détail\b", r"\bles petites choses\b", r"\bau c[oœ]ur (?:de|du|des)\b",
           r"\bune histoire d[ '’]amour\b", r"\bà couper le souffle\b"),
    "de": (r"\bbraucht es nicht\b", r"\bvon hand zu hand\b", r"\b(?:findet|finden|fand|fanden) (?:seinen|ihren) platz\b",
           r"\bbrauch(?:t|en|te|ten) (?:es )?keine (?:worte|erklärung)\b", r"\bohne (?:viele )?worte\b", r"\bspricht für sich\b",
           r"\bsag(?:t|en|te|ten) (?:alles|mehr als tausend worte)\b", r"\bdie zeit (?:scheint |schien )?(?:still ?zu ?stehen|steht still|stand still|bleibt stehen|anzuhalten)\b",
           r"\bwie (?:im|in einem) (?:märchen|film|traum)\b", r"\bein neues kapitel\b", r"\bunvergessliche[nmrs]? (?:momente|augenblicke|erinnerungen|tag|abend)\b",
           r"\bder zauber (?:des|der)\b", r"\beine (?:symphonie|sinfonie|explosion) (?:aus|von|der)\b", r"\bzeugnis (?:von|für|davon)\b",
           r"\bohne zweifel\b", r"\bes ist (?:klar|offensichtlich) dass\b", r"\bjedes (?:kleine )?detail\b", r"\bdie kleinen dinge\b",
           r"\beine liebesgeschichte\b", r"\batemberaubend\b"),
    "es": (r"\bno hace(?:n)? falta\b", r"\bde mano en mano\b", r"\b(?:encuentra(?:n)?|encontró|encontraron) su (?:lugar|sitio)\b",
           r"\bsin (?:mediar )?palabras?\b", r"\bmás allá de las palabras\b", r"\bhabla(?:n)? por s[ií] (?:mism[oa]s?|sol[oa]s?)\b", r"\b(?:lo )?dice(?:n)? todo\b",
           r"\bel tiempo (?:parece |parecía )?(?:detenerse|se detiene|se detuvo|se paró)\b", r"\bcomo (?:en|de) (?:un )?(?:cuento|película|sueño)\b",
           r"\bun nuevo (?:capítulo|comienzo)\b", r"\b(?:momentos|recuerdos|instantes|un día|una noche) inolvidables?\b", r"\bla magia (?:de|del)\b",
           r"\buna (?:sinfonía|explosión|paleta) de\b", r"\b(?:un )?(?:fiel )?testimonio de\b", r"\bsin (?:lugar a )?duda\b", r"\b(?:está|es) (?:claro|evidente) que\b",
           r"\bcada detalle\b", r"\blas pequeñas cosas\b", r"\buna historia de amor\b", r"\bque quita el aliento\b"),
    "it": (r"\bnon serve\b", r"\bdi mano in mano\b", r"\b(?:trova(?:no)?|ha trovato|hanno trovato) il (?:suo|loro) posto\b",
           r"\bnon (?:servono|c[ '’]è bisogno di) parole\b", r"\bsenza (?:bisogno di )?parole\b", r"\boltre le parole\b", r"\bparla(?:no)? da s[eé]\b",
           r"\bdice(?:no)? tutto\b", r"\bil tempo (?:sembra |sembrava )?(?:fermarsi|si ferma|si è fermato|sospeso)\b",
           r"\bcome in (?:una favola|un film|un sogno)\b", r"\bun nuovo (?:capitolo|inizio)\b", r"\b(?:momenti|ricordi|attimi|un giorno|una serata) indimenticabil[ei]\b",
           r"\bla magia (?:del|della|dei|di)\b", r"\buna (?:sinfonia|esplosione|tavolozza) di\b", r"\b(?:una )?testimonianza di\b",
           r"\bsenza (?:alcun )?dubbio\b", r"\bè (?:chiaro|evidente) che\b", r"\bogni (?:piccolo )?dettaglio\b", r"\ble piccole cose\b",
           r"\buna storia d[ '’]amore\b", r"\bmozzafiato\b"),
}
# people called by how they look or where they stand ("cealaltă femeie", "the woman beside her"): a magazine says who
# they are to the people it is about, only when told ("her aunt"), or "someone dear"
STRANGERS = {
    "en": r"\b(?:the other|another|an? (?:older|young|elderly)?\s?)(?:woman|man|lady|gentleman)\b|\bthe (?:woman|man|lady|gentleman|girl|boy) (?:beside|next to|in|with|on|at|near)\b",
    "ro": r"\b(?:cealaltă|celălalt|o altă|un alt|o|unei|una|un|unui) (?:femeie|femei|doamnă|doamne|bărbat|bărbați|domn)\b|"
          r"\b(?:femeia|bărbatul|doamna|domnul|fata|băiatul) (?:de lângă|din stânga|din dreapta|cu|în|de alături)\b",
    "fr": r"\b(?:l autre|une autre|une) femme\b|\b(?:l autre|un autre|un) homme\b|\bla femme (?:à côté|en)\b",
    "de": r"\b(?:die andere|eine andere|eine) frau\b|\b(?:der andere|ein anderer|ein) mann\b",
    "es": r"\b(?:la otra|otra|una) mujer\b|\b(?:el otro|otro|un) hombre\b",
    "it": r"\b(?:l altra|un altra|una) donna\b|\b(?:l altro|un altro|un) uomo\b",
}


def stranger(text, language="en"):
    """The words that call somebody by how they look or where they stand, or ""."""
    low = " ".join(re.sub(r"[^\w]+", " ", text.lower()).split())
    found = re.search(STRANGERS.get(language, STRANGERS["en"]), low)
    return found.group(0) if found else ""


def flat(text, language="en"):
    """The first formula of a report, or of a page that could be any page, in this text, or ""."""
    low = " ".join(re.sub(r"[^\w'’]+", " ", text.lower()).split())      # "On this page, Teodora": the comma is no word
    if found := NOBODY.search(text):
        return found.group(0)
    if found := nobody(text):
        return found
    if listed := next((f for f in FLAT.get(language, ()) + (FLAT["en"] if language != "en" else ()) if f" {f} " in f" {low} "), ""):
        return listed
    found = next((m for rx in ROOTS.get(language, ()) if (m := re.search(rx, low))), None)
    return found.group(0) if found else ""


# The turns a machine leans on, counted over the whole magazine: past the number a writer would use, the next text with
# one is sent back (once, like everything here). Only constructions that are certain, never a guess at meaning.
PER = 1500         # words: the numbers of TICS hold for a magazine this long, and grow with a longer one
TICS = {
    "en": (("not … but", r"\bnot\b[^.;:]{1,80}?\bbut\b", 2), ("without", r"\bwithout\b", 4), ("natural", r"\bnatural(ly)?\b", 1),
           ("close", r"\bclose\b", 5)),
    "ro": (("nu … ci", r"\bnu\b[^.;:]{1,80}?\bci\b", 2), ("fără să", r"\bfără să\b", 4), ("iar", r"\biar\b", 10),
           ("firesc", r"\bfiresc\w*", 1), ("aproape", r"\baproape\b", 6), ("sprijin", r"\bsprijin\w*", 3),
           ("lângă", r"\blângă\b", 8), ("felul în care", r"\bfelul în care\b", 2)),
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
    thrice_sent = {}                                    # spread -> the one text sent back from it for a word said thrice
    length = max(1.0, sum(len(words(t)) for *_, t in texts) / PER)       # a longer magazine may use each turn more often
    tics = [(name, re.compile(rx, re.I), round(most * length)) for name, rx, most in TICS.get(language, TICS["en"])]
    counted = {name: 0 for name, _, _ in tics}
    overall, often = {}, round(OFTEN * length)          # every word of meaning over the whole magazine
    tic_words = {stem(name) for name, _, _ in tics if " " not in name}     # counted as a turn already ("aproape")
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
                # two subheads sharing a word ("Priviri care se caută", "Priviri numai ale lor") a reader minds less than a
                # word said twenty times: they never take the places of the round before those (Our Wedding)
                reasons.append((0 if "subhead" not in kind else 2, f"is built like the headline “{short_}” of another page: find a title of its own"))
            headlines.setdefault(plain, article)
        if re.search(r"\btip( \d+)?$", kind) and (SPOKEN.search(text) or SPOKEN_ANYWHERE.search(text)):     # a badge's words
            reasons.append((0, "speaks to the reader: state the small fact itself, as a magazine does"))
        if who := stranger(text, language):
            reasons.append((1, f"calls someone “{who}”, by how they look or where they stand: say who they are to these people "
                               "only when told, otherwise “someone dear”"))
        elif seen := seen_by_a_machine(text, language):
            reasons.append((1, f"says “{seen}”, as a machine describing a picture does: name what or who it is, or leave it out"))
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
                # one text of a spread at most is sent back for it: a page about the sisters says "surorile" more than
                # twice, and ten of its paragraphs would take every place from an empty formula (Christmas Home, pages 4-5)
                if spread not in thrice_sent or thrice_sent[spread] == key:
                    thrice_sent[spread] = key
                    reasons.append((1, f"says “{low_}” a third time on these pages: say it once, and the rest another way"))
        worst = ""                                      # the word of meaning this text says past what a magazine may
        for x in WORD.findall(text):
            low_ = x.lower()
            if x[0].isupper() and low_ != w[0] or len(low_) < 5 or low_ in COMMON or low_ in PLAIN or low_ in own:
                continue
            st = stem(low_)
            overall[st] = overall.get(st, 0) + 1
            if overall[st] > often and not worst and st not in tic_words:
                worst = f"{low_}|{overall[st] - 1}"
        if worst:
            word_, times = worst.split("|")
            reasons.append((1, f"says “{word_}”, which the magazine already has {times} times: say it another way"))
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


def _plain(word):
    return "".join(c for c in unicodedata.normalize("NFD", word.lower()) if unicodedata.category(c) != "Mn")


def sign_of(thing):
    """How a thing is known in a text: {"digits": its numbers}, or {"root": the beginning of its longest word}. The editor's
    list looks for the same signs in the words on the pages (magazine.js)."""
    if digits := re.findall(r"\d+", thing):
        return {"digits": digits}
    longest = _plain(max(WORD.findall(thing), key=len, default=""))
    return {"root": longest[:max(4, len(longest) - 2)]}         # "galat" of Galați, Galațiului, Galațiul


def unnamed(things, texts):
    """Of the things the owner gave as names, place and date (brief.landmarks), those no text of the magazine names. A thing
    with numbers is named when its numbers are there ("24 septembre" by "24 septembrie"), one of words when its longest word
    is, whatever its ending ("Galați", "Galațiului")."""
    said = " ".join(texts)
    told, numbers = {_plain(x) for x in WORD.findall(said)}, set(re.findall(r"\d+", said))
    missing = []
    for thing in things:
        sign = sign_of(thing)
        if "digits" in sign:
            if not all(d in numbers for d in sign["digits"]):
                missing.append(thing)
        elif sign["root"] and not any(w.startswith(sign["root"]) for w in told):
            missing.append(thing)
    return missing


# the joining words of each language, that a cover may hold more than once without it reading as a word said again
COVER_FREE = set("""
the and for but not are was has had her his its our out who how why yet nor off from with into onto
din sub cea cel cei cele sau dar mai său sale lui lor ale care cum pentru prin spre fără până după este sunt era are fie unei unui una unul
les des une pour par avec dans sur sous mais qui que est sont son ses leur aux
der die das den dem des ein eine und mit für von auf aus bei ist sind sich ihr ihre
los las una con por para del que sus muy
gli della delle dei con per che una sul nel dal
""".split())


def names(owned):
    """The owner's names (who, where, which feast: the words they wrote with a capital), free to come again on a cover; the
    rest of their words count there like ours (Last Christmas: "Un Crăciun acasă" given, "Fetele acasă" and "Surori, acasă")."""
    return {x.lower() for x in WORD.findall(owned) if x[:1].isupper()}


def cover_echoes(lines, owned=""):
    """How many words of meaning a cover says again, each time it does: of two covers, the one that repeats less."""
    own, seen, again = names(owned), set(), 0
    for _, text in lines:
        for st in {stem(x.lower()) for x in WORD.findall(text) if len(x) >= 3 and x.lower() not in COMMON
                   and x.lower() not in COVER_FREE and x.lower() not in own}:
            again += st in seen
            seen.add(st)
    return again


def cover_repeats(lines, owned="", language="en"):
    """`lines`: [(slot, text)] of a cover in reading order. Returns {slot: reason} for every line that says again a word of
    meaning of an earlier line ("Sărut tandru", "Un sărut, apoi zâmbete": Our Wedding), the owner's words apart: a cover
    is read at one glance, so each word is said once on it. Also the badly built ones a reader notices there."""
    own, seen, found = names(owned), {}, {}
    for slot, text in lines:
        mine = {}
        for x in WORD.findall(text):
            low_ = x.lower()
            # short words of meaning ("loc") and the little words a glance still sees twice ("lângă", "toate") count here:
            # Christmas had "Un loc", "Nina are loc", "Un nou loc" and "Lângă familie", "Lângă toate", "Lângă Nina"
            if len(low_) >= 3 and low_ not in COMMON and low_ not in COVER_FREE and low_ not in own:
                mine.setdefault(stem(low_), low_)
        again, why = next((word_ for st, word_ in mine.items() if st in seen), ""), []
        if again:
            why.append(f"says “{again}”, which the cover already has in “{seen[stem(again)]}”: each word once on a cover")
        if who := stranger(text, language):
            why.append(f"calls someone “{who}”: name who they are, or leave them out")
        if len(words(text)) > 2 and (formula := flat(text, language)):
            why.append(f"says “{formula}”, an empty formula: say what is there instead")
        if why:
            found[slot] = "; ".join(why)
        for st in mine:
            seen.setdefault(st, text)
    return found


def _hits(term, text, language):
    """How often a text says what a note named: a turn by its pattern ("iar"), a phrase as written, a word by its stem."""
    tic = next((rx for name, rx, _ in TICS.get(language, TICS["en"]) if name == term), None)
    if tic:
        return len(re.findall(tic, text, re.I))
    low = " ".join(re.sub(r"[^\w'’]+", " ", text.lower()).split())
    if " " in term:
        return f" {low} ".count(f" {term.lower()} ")
    return sum(stem(w) == stem(term) for w in words(text))


def worse(new, old, why, language="en"):
    """Whether the words written again say more of what the note sent back (each “…” it names) than the words before:
    then the earlier ones stay. Alike, the new ones stay (Christmas: “iar” asked away, and written again three times)."""
    named = re.findall(r"“([^”]+)”", why)
    if not named:
        return False
    return sum(_hits(t, new, language) for t in named) > sum(_hits(t, old, language) for t in named)


def thinned(texts, language="ro"):
    """`texts`: [(key, text)] in the order of the magazine. The joining “, iar” kept while the magazine is under the number a
    writer would use (TICS); past it each one starts a sentence of its own (unjoined). Returns {key: text} of those changed.
    Certain in Romanian grammar; other languages are left as they are."""
    if language != "ro":
        return {}
    most = next(m for name, _, m in TICS["ro"] if name == "iar")
    most = round(most * max(1.0, sum(len(words(t)) for _, t in texts) / PER))
    seen, changed = 0, {}
    for key, text in texts:
        mine = len(re.findall(r",\s+iar\s+\w", text, re.I))
        if mine and seen + mine > most:
            keep = max(0, min(1, most - seen))
            if (mended := unjoined(text, language, keep)) != text:
                changed[key] = mended
            seen += keep
        else:
            seen += mine
    return changed
