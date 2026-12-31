"""What we cannot see in the photographs: four pillars, all optional, and the voice the story is written in.

We never invent names, places, dates or occasions, so what is told here is the only way they get into the texts.
Nothing here is ever required: an empty answer simply leaves the story to the photographs.
"""
import re
from datetime import date

from .collections import find

LONGEST = 300
OCCASIONS = ("occasion", "theme")       # groups whose page names a kind of magazine; styles (Vintage, Luxury...) do not

# "more": the example under the field. It follows the category chosen on the way in, see questions().
QUESTIONS = [
    {"id": "about", "ask": "Who or what is this magazine about?", "more": "Our family, the girls and their grandparents"},
    {"id": "for_whom", "ask": "Who’s it for?", "more": "For Grandma, who could not come"},
    {"id": "happened", "ask": "What happened?", "more": "A sentence is enough: the day the girls learned to swim"},
    {"id": "details", "ask": "Any names, places or dates to include?", "more": "Ana, Ioana, Brașov, summer 2026"},
]
# By category: only what differs from the questions above. Plain rules, no call to a model.
EXAMPLES = {
    "travel": {"about": "Our first family holiday in Mamaia", "happened": "The ferry was late, so we watched the sunset from the pier",
               "details": "Mamaia, Constanța, August 2026"},
    "wedding": {"about": "Ana and Mihai’s wedding", "happened": "It rained, so we moved the first dance into the barn",
                "details": "Ana, Mihai, Sibiu, 14 June 2026"},
    "birthday": {"about": "Emma’s 40th birthday", "happened": "The cake slid off the table before the candles were lit",
                 "details": "Emma, Anna, Tom, Cornwall, July 2026"},
    "new-baby": {"about": "The first weeks with Maya", "for_whom": "For Maya, when she is older", "happened": "She slept through her first night on the twelfth try",
                 "details": "Maya, born 3 March 2026"},
    "first-year": {"about": "Luca’s first year", "for_whom": "For Luca, one day", "happened": "His first steps were towards the dog",
                   "details": "Luca, Cluj, 2025 to 2026"},
    "anniversary": {"about": "Twenty years of Dan and Elena", "happened": "We went back to the café where we met",
                    "details": "Dan, Elena, Iași, 1996 to 2026"},
    "christmas": {"about": "Christmas at Grandma’s", "happened": "The tree fell over twice and stayed up the third time",
                  "details": "Grandma Rodica, Brașov, December 2026"},
    "graduation": {"about": "Ioana’s graduation", "happened": "Her name was read out wrong, and she laughed all the way to the stage",
                   "details": "Ioana, University of Bucharest, July 2026"},
    "mothers-day": {"about": "Our mum", "for_whom": "For Mum", "happened": "She taught all of us to ride a bike in the same park",
                    "details": "Mum, Herăstrău Park"},
    "fathers-day": {"about": "Our dad", "for_whom": "For Dad", "happened": "He still fixes everything with the same red screwdriver",
                    "details": "Dad, the garage in Ploiești"},
    "valentines": {"about": "The two of us", "for_whom": "For you", "happened": "We missed the last train and walked home talking",
                   "details": "Andrei, Maria, Vienna, February 2026"},
    "easter": {"about": "Easter in the village", "happened": "The children painted more eggs than we could eat",
               "details": "Grandpa’s house, Maramureș, April 2026"},
    "retirement": {"about": "Mr Ionescu’s forty years at school", "happened": "His last class gave him a standing ovation",
                   "details": "Mr Ionescu, Liceul Sf. Sava, 1986 to 2026"},
    "family": {"about": "The Popescu family", "happened": "The summer Ioana learned to ride a bike behind her dad",
               "details": "Dan, Ana, Maria, Ioana, Brașov, 2026"},
    "pets": {"about": "Max, our dog", "happened": "He stole a whole sandwich at the picnic and looked proud of it",
             "details": "Max, Cișmigiu Park"},
    "sports": {"about": "Our under-12 football team", "happened": "We won the final on penalties in the rain",
               "details": "FC Rapid juniors, May 2026"},
    "food-and-friends": {"about": "Sunday lunches with friends", "happened": "Nobody agreed on the recipe, and everyone had seconds",
                         "details": "Anna, Radu, Sofia, our kitchen"},
    "fashion": {"about": "My first collection", "happened": "The last dress was finished an hour before the show",
                "details": "Bucharest Fashion Week, October 2026"},
    "lifestyle": {"about": "A year in our new flat", "happened": "We painted the kitchen three times before we liked it",
                  "details": "Timișoara, 2026"},
}
OLD = {"about": ("occasion", "people"), "happened": ("must_tell",), "details": ("where_and_when",)}      # the questions before the pillars

VOICES = [
    {"id": "editorial", "name": "Editorial", "line": "Precise observation, the rhythm of a magazine."},
    {"id": "warm", "name": "Warm", "line": "Close and tender, never sugary."},
]
VOICE = "editorial"


def category(look):
    """The kind of magazine chosen on the way in (Travel, Wedding...), or "" for none or a visual style."""
    found = find(look or "")
    return found[1]["name"] if found and found[0]["id"] in OCCASIONS else ""


def mended(text, year=None):
    """What the owner typed, with the slips that can only be one thing put right: a year with a digit too many, read as
    the year it becomes without one digit nearest to this one ("Crăciun 20206" → "Crăciun 2026"). Names and words stay as
    typed: only the Writer, which reads them in their sentence, may mend an obvious slip there."""
    year = year or date.today().year

    def one(m):
        n = m.group(0)
        near = {int(n[:i] + n[i + 1:]) for i in range(len(n))}
        near = [y for y in near if 1900 <= y <= year + 10]
        return str(min(near, key=lambda y: (abs(y - year), -y))) if near else n
    return re.sub(r"(?<!\d)(?:19|20)\d{3}(?!\d)", one, text)


def pillars(brief):
    """The four pillars, whatever form the answers were saved in. Answers from before the pillars are mapped on reading.
    The names, place and date with their certain slips mended (mended)."""
    brief = brief or {}
    if any(q["id"] in brief for q in QUESTIONS):
        return {q["id"]: mended(brief[q["id"]]) if q["id"] == "details" else brief[q["id"]] for q in QUESTIONS if brief.get(q["id"])}
    found = {}
    for pillar, old in OLD.items():
        if text := "; ".join(brief[k] for k in old if brief.get(k)):
            found[pillar] = text
    return found


def answers(post):
    """{pillar: answer} from the form, without the empty ones."""
    return {q["id"]: text for q in QUESTIONS if (text := " ".join(post.get(q["id"], "").split())[:LONGEST])}


def kept(post, brief):
    """What was told before, with the one field we still ask ("details": names, place and date, or anything written
    there) as the form now has it; the other answers of old magazines stay as they were."""
    found = dict(pillars(brief))
    if "details" in post:
        text = " ".join(post.get("details", "").split())[:LONGEST]
        found = {k: v for k, v in found.items() if k != "details"} | ({"details": text} if text else {})
    return found


def landmarks(brief):
    """What the owner wrote in "Names, place and date", one thing at a time ("Teodora", "24 septembre", "Galați"): every
    one is named at least once in the magazine (copy_editor.unnamed)."""
    text = pillars(brief).get("details", "")
    return list(dict.fromkeys(t for part in re.split(r"[,;\n]+|\s+(?:and|și|si|et|und|y|e)\s+", text) if (t := part.strip(" .")) and len(t) > 1))



# Whose magazine it is, for a cover with a name on it (Birthday), found without a model in the words the owner gave.
NAMED = r"([^\W\d_][^\W\d_’'-]+(?:-[^\W\d_]+)?)"
CALLED = re.compile(r"\b(?i:m[aă] numesc|m[aă] cheam[aă]|numele meu (?:e|este)|my name is|i am|i’m|i'm|je m[’']appelle|ich heiße|ich bin|me llamo|soy|"
                    r"mi chiamo|sono|(?:o )?meu nome é|chamo-me|ik heet|ik ben|nazywam się|mam na imię)\s+" + NAMED)
FEAST = re.compile(r"\b(?i:(?:ziua|aniversarea|petrecerea|majoratul)(?: de naștere| de nastere)?( lui)?|birthday (?:of|for)( )?|anniversaire (?:de |d[’'])( )?|"
                   r"geburtstag von( )?|cumpleaños de( )?|compleanno di( )?|aniversário (?:de|da|do)( )?|verjaardag van( )?|urodziny( )?)\s*" + NAMED)
OWNS = re.compile(NAMED + r"(?:[’']s|s)?\s+(?i:birthday|geburtstag|verjaardag|születésnapja)\b")
WHERE = re.compile(r"(?i:\b(?:în|in|la|din|spre|lângă|at|from|near|to|à|en|a|aus|nach|bei|w|do|te|em|no|na))\s+$")
GENITIVE = (("eei", "eea"), ("iei", "ia"), ("ăi", "a"), ("ei", "a"))      # Romanian: "ziua Teodorei" is Teodora's


def person(issue):
    """The first name of whom the magazine celebrates, as it is said by itself ("ziua Teodorei": "Teodora"); "" when the
    owner named nobody. Said outright first ("mă numesc Teodora"), then whose feast it is, then the first name given."""
    from .proofreader import MONTHS, names as capitals

    said = [pillars(issue.brief).get("details", ""), *facts(issue.edits)]
    story = " ".join(str(t) for t in (issue.copy or {}).values())
    middle = {w for text in [*said, story] for w in re.findall(r"(?=[^\W\d_],? " + NAMED + ")", text) if w[:1].isupper()}     # not first in a sentence
    good = lambda w: len(w) > 1 and w[:1].isupper() and not w.isupper() and w.lower() not in MONTHS

    def alone(name, feast=False):
        root = name[:max(3, len(name) - 2)]
        forms = [w for w in middle if w.startswith(root) and len(w) <= len(name) and w != name]
        if feast and issue.language == "ro":
            for ending, whole in GENITIVE:
                if name.endswith(ending):
                    return name[:-len(ending)] + whole
        return min(forms, key=len) if forms and name not in middle else name

    for text in said:
        if (m := CALLED.search(text)) and good(m[1]):
            return m[1]
    for text in said:
        if (m := FEAST.search(text)) and good(m[m.lastindex]):
            return alone(m[m.lastindex], feast=not (m[1] or "").strip())
        if (m := OWNS.search(text)) and good(m[1]):
            return m[1]
    for text in said:
        for m in re.finditer(NAMED, text):
            word = m[1]
            starts = not text[:m.start()].strip() or text[:m.start()].rstrip()[-1:] in ".!?"
            if good(word) and word in capitals(text) and not WHERE.search(text[:m.start()]) and (
                    not starts or word in middle or re.match(r"\s*(?:$|[,;]|\d)", text[m.end():])):
                return alone(word)
    return ""


def questions(look="", brief=None):
    """The pillars with their examples for this category and what was told before."""
    told, examples = pillars(brief), EXAMPLES.get(look or "", {})
    return [q | {"more": examples.get(q["id"], q["more"]), "told": told.get(q["id"], "")} for q in QUESTIONS]


def voice(post):
    chosen = post.get("voice", "")
    return chosen if chosen in {v["id"] for v in VOICES} else VOICE


OLD_CHOICES = {"A trip", "A celebration", "A day out", "A year of us", "Just me", "The two of us", "Family", "Friends",
               "Warm", "Funny", "Calm", "Adventurous"}


def own_words(brief):
    """What the user typed, in the user's words: of answers from before the pillars, not the English choices."""
    brief = brief or {}
    if any(q["id"] in brief for q in QUESTIONS):
        return list(pillars(brief).values())
    found = []
    for key in ("occasion", "people", "where_and_when", "must_tell", "mood"):
        chosen, _, more = brief.get(key, "").partition(": ")
        if not all(c in OLD_CHOICES for c in chosen.split(", ")):
            more = brief.get(key, "")
        if more:
            found.append(more)
    return found


# --- what the owner tells us about a spread, in its chat -----------------------------------------------------------
# The only place, besides the words under the photographs, where the owner gives us facts. Kept in issue.edits["told"]
# by the spread's role, so they stay with its pages when the magazine is made again; "*" holds what is for the whole
# magazine. Nothing here is required.

WHOLE = "*"
SAID = 500          # characters of one message


def facts(edits, role=None):
    """The owner's messages for one spread (its role), or with role None for every spread and the whole magazine."""
    told = (edits or {}).get("told") or {}
    if role is not None:
        return [m["text"] for m in told.get(role, []) if m.get("text")]
    return [m["text"] for messages in told.values() for m in messages if m.get("text")]


def names(edits):
    """The names the owner gave in the chats, found without a model: capitalised words that do not start a sentence.
    Written exactly so wherever they come back in the magazine."""
    found = []
    for text in facts(edits):
        for sentence in re.split(r"(?<=[.!?…:;])\s+", text.strip()):
            for word in re.findall(r"[^\W\d_][\w’'-]*", sentence)[1:]:
                if word[:1].isupper() and word not in found:
                    found.append(word)
    return found[:40]
