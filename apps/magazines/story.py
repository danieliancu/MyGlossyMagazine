"""Write my story: words for exactly those places that show sample text, as long as the sample text is.

The pages are composed first, so every text is written for the photographs beside it and for the room it has. What has
been written is kept with the magazine: the same place with the same photographs, voice and details is never paid for
twice. What cannot be written or made to fit is not told to the customer: it is kept for the admin, and the place keeps
the whole sentences that fit, or stays empty in print.
"""
import json
import time
import hashlib
import re
from typing import TypedDict
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.db import connection

from apps.access import budget
from apps.analysis import writer
from apps.layouts import registry
from apps.layouts.resolver import resolve
from apps.newsroom import team
from apps.rendering.text import HEAD, split_to_fit

from . import binding, copy_editor, looks, proofreader
from .brief import landmarks, pillars
from .composer import against_blind, stays_inside, bare_places, caption_key, fill, keeps_cover_shape, no_more_than_blind, own_words, trimmed, unhung
from .placeholder import Filler

KEPT = 900          # texts remembered per magazine, enough for several templates and sizes
ENOUGH = 0.95       # of the room: a shorter article is asked for once more
PARAGRAPH = 360     # characters. Articles are written in paragraphs, whose length a model can keep to
ATTEMPTS = 5        # only what does not take the room of the blind text is asked for again
NEARLY = 0.85      # of the sample text's length: short words as long as that fill their place, whatever their line breaks
SHORTER = 0.6       # of the sample's length: the title of a page that comes again in the magazine (the Layout Designer's)
PLANNED = 2         # pages still to be written before the Editor-in-Chief plans the story
CALL = 11000         # characters written in one request, so that a long magazine does not run into the time limit


def note(pic, spoken, text):
    """What is known about a photograph, for the writer: what the owner says first, then what was seen."""
    return {k: v for k, v in (("owner_says", spoken.get(pic.id, "")), ("seen", text), ("details", list(pic.details))) if v}


def base(slot):
    """A second place of a kind is written as the first: body_2 as running text, tip_2 as a tip."""
    return re.sub(r"_\d+$", "", slot)


def stamp(issue):
    """What every text of this magazine depends on besides its place: the prompts, the voice and what was told."""
    told = json.dumps([writer.told.pillars(issue.brief), *writer.told.facts(issue.edits, writer.told.WHOLE)], sort_keys=True, ensure_ascii=False)
    return f"v{writer.PROMPT_VERSION}|{issue.voice}|{issue.look}|{hashlib.sha256(told.encode()).hexdigest()[:12]}"


def places(pages, design, pics, spoken, language, tone="drama", edits=None):
    """[(page, text element, requests)] for every lorem ipsum on these pages, apart from captions. An article is several
    requests, one for each paragraph. What the owner told us in a spread's chat goes with every text of it ("told")."""
    by_id, found = {p.id: p for p in pics}, []
    for page in pages:
        content = page.content
        if content.role == "cover" and language != "en":
            continue            # its look's lines are samples there, and the cover is written on its own (cover_lines), once
        said = writer.told.facts(edits, content.role)
        heard = {"told": said} if said else {}
        shown = [by_id[p.asset_id] for p in content.photos.values() if p.asset_id in by_id]
        wanted = [e for e in registry.get_template(content.template_id).texts if (filler := content.placeholder.get(e.slot))
                  and e.slot != "person" and not e.slot.startswith("caption_") and e.slot not in content.edited and not content.texts.get(e.slot)]
        # the paragraphs of all the running texts of a page or spread are counted together: a photograph is told once
        # on it, not again at the top of the next column (Teo&Carlos, pages 6, 8 and 12)
        total = sum(_parts(content.placeholder[e.slot])[2] for e in wanted if base(e.slot) == "body")
        before = 0
        for e in wanted:
            filler = content.placeholder.get(e.slot)
            name = re.sub(r"^title", "headline", e.slot) if e.style in TITLE_STYLES else e.slot     # a "title" set as one is a headline
            size, kind = len(filler), f"{content.role.split('_')[-1]} {name.replace('_', ' ')}"
            if e.slot == "headline" and content.variation % 2:   # a page that came before: a shorter title, set larger
                size = max(round(size * SHORTER), 8)
            key = hashlib.sha256("|".join([design, content.role, e.slot, str(size), tone, language, *said, *(
                f"{p.sha}{spoken.get(p.id, '')}" for p in shown)]).encode()).hexdigest()[:24]
            described = [(p, n) for p in shown if (n := note(p, spoken, p.description))]
            common = {"pictures": [n for _, n in described], "_photos": [p.id for p in shown]}     # _photos: for the Proofreader only
            if base(e.slot) == "body":
                heads, size, parts = _parts(filler)
                seen = common["pictures"]           # each paragraph has its own picture, so they do not circle around one
                # fewer pictures than paragraphs: only the first paragraph of each picture sees it; the others tell the day
                # around them, so that one photograph is not described in four paragraphs (Luxury's, its dance)
                at = lambda i, b=before: (b + i) * len(seen) // total
                own_ = lambda i, b=before: bool(seen) and (b + i == 0 or at(i) != at(i - 1))
                before += parts
                requests = [heard | {"pictures": seen[at(i):][:1] if own_(i) else [],
                             "_photos": [p.id for p, _ in described[at(i):][:1]]} | {
                    "key": f"{key}:{i}", "kind": f"{kind}, paragraph {i + 1} of {parts}" + ("" if own_(i) or not seen else ", the day around it"),
                    "shortest": round(size / parts), "longest": round(size / parts * 1.15)} for i in range(parts)]
                for n in range(min(len(heads), parts - 1), 0, -1):       # a subhead before every other paragraph, not the first
                    at = round(n * parts / (min(len(heads), parts - 1) + 1))
                    requests.insert(at, {"key": f"{key}:h{n}", "kind": f"{kind}, subhead before part {at + 1}", "head": True,
                                         "shortest": 8, "longest": 26, "pictures": [], "_photos": []})
            elif base(e.slot) == "tip_title":        # its sample is one of the design's titles: ours names the badge's detail
                requests = [common | heard | {"key": key, "kind": kind, "shortest": 6, "longest": max(min(e.capacity or 20, 26), size)}]
            else:
                requests = [common | heard | {"key": key, "kind": kind, "shortest": round(size * 0.9), "longest": max(round(size * 1.1), 12)}]
            found.append((page, e, requests))
    return found


def _parts(filler):
    """The subheads of an article's sample, the room left for its words, and in how many paragraphs they are written."""
    heads = [line for line in filler.split("\n") if line.startswith(HEAD)]
    size = len(filler) - sum(len(line) + 1 for line in heads)
    return heads, size, max(round(size / PARAGRAPH), 1)


# the words that tie what follows to the word before, in every language we write: a title is never cut just before one
BINDS = {"of", "al", "a", "ai", "ale", "celui", "celei", "celor", "lui", "de", "du", "des", "der", "del", "di", "della",
         "dei", "degli", "delle", "dello"}
# the longer words that lead into what follows: a title never ends on one ("Florile trec prin")
BEFORE = {"prin", "pentru", "spre", "către", "despre", "după", "între", "lângă", "peste", "fără", "dintre", "printre",
          "with", "from", "into", "over", "under", "after", "before", "through", "about", "between", "towards", "without",
          "avec", "pour", "dans", "sans", "vers", "mit", "für", "nach", "über", "unter", "ohne", "zwischen", "para", "entre",
          "sobre", "desde", "hacia", "sin", "con", "per", "verso", "senza", "sopra", "sotto", "tra", "fra"}
LITTLE = 3          # letters: a title does not end on a word this short ("and", "of", "în", "cu")


def cut_title(text):
    """Shorter forms of a title, longest first: up to its first pause (a comma, a colon, a dash), then a word fewer at a
    time, never ending on a little word and never shorter than two words."""
    text = " ".join(text.split()).strip(" .")
    found = []
    first = re.split(r"\s*[,:;–—]\s*|\s+-\s+", text)[0]
    if first != text and len(first.split()) >= 2:
        found.append(first)
    words = text.split()
    for n in range(len(words) - 1, 1, -1):
        if words[n].lower().strip(",;:") in BINDS:         # "Florile trec prin palmele | celui mic": the noun keeps its own
            continue
        cut = words[:n]
        while len(cut) > 2 and len(cut[-1].strip(",;:")) <= LITTLE:
            cut = cut[:-1]
        found.append(" ".join(cut).rstrip(",;:–—-"))
    last = lambda t: t.split()[-1].strip(",;:").lower()
    ends_well = lambda t: t == first or len(last(t)) > LITTLE and last(t) not in BINDS | BEFORE    # a whole clause may end as it does
    return list(dict.fromkeys(t for t in found if t and t != text and ends_well(t)))


def badge_title(content, setting, page, slot, text, design_id, language="en", words=""):
    """A badge's title that takes its place: the one written, or the longest beginning of it that fits (cut_title), or else
    the longest beginning of the badge's own words that does: a badge tells a true detail of this magazine and is titled by
    it, never by the design's sample titles ("Ce am reținut", Christmas Party), which are only the editor's options. A badge
    with words never stands without its title (Christmas Home, pages 8-9). "" if none fits."""
    from .composer import fits_in
    template = registry.get_template(content.template_id)
    ok = lambda t: bool(t) and fits_in(template, content, setting, page, slot, t)
    text = " ".join((text or "").split()).strip(" .")
    if ok(text):
        return text
    if found := next((t for t in cut_title(text) if ok(t)), ""):
        return found
    words = " ".join((words or "").split()).strip(" .")
    return next((t for t in cut_title(re.split(r"[,;:.]", words)[0]) if ok(t)), "")


def badge_titles(content, setting, page, design_id, language="en", written=None):
    """Every badge of the page whose words are printed gets a title that fits (badge_title); a badge whose words are not
    there loses the title we gave it, which would stand alone (Christmas Party, page 3: "Titlu delicat" over nothing).
    `written`: {slot: the title written for it}, when one was. Returns the slots changed."""
    given = []
    for slot in [s for s in registry.get_template(content.template_id).text_slots if re.fullmatch(r"tip_title(_\d+)?", s)]:
        words = content.texts.get(slot.replace("tip_title", "tip"))
        now = content.texts.get(slot)
        if slot in content.edited and now:
            continue                                    # the owner's own title
        if not words:
            if now and slot not in content.placeholder:
                content.texts[slot] = ""
                given.append(slot)
            continue
        if now and not (written and slot in written) and badge_title(content, setting, page, slot, now, design_id, language, words) == now:
            continue
        if title := badge_title(content, setting, page, slot, (written or {}).get(slot) or now or "", design_id, language, words):
            content.texts[slot] = title
            content.placeholder.pop(slot, None)
            given.append(slot)
    return given


def glanced(text):
    """The list "at a glance" as written, "Date: 14 June | Place: the old mill", with the name of each line above it."""
    rows = [part.partition(":") for part in text.split("|")]
    return "\n".join(f"{HEAD}{name.strip()}\n{value.strip()}" if value.strip() else name.strip() for name, _, value in rows if name.strip())


def summary(pics):
    """The magazine in a few words, for texts that see only their own pictures."""
    seen = list(dict.fromkeys(p.setting for p in pics if p.setting))
    return {"pictures": len(pics), **({"settings": seen[:5]} if seen else {})}


def portions(requests):
    """The requests in portions of at most CALL characters; an article is never divided. Texts about the whole magazine (the
    cover, the contents, the back) go in portions of their own: they are sent every photograph, and a page written beside
    them told of one that is not on it (Maria Boca: the keyboard of page 3 in the badge of pages 6-7)."""
    apart = [[r for r in requests if writer.wide([r]) == whole] for whole in (False, True)]
    for some in apart:
        yield from _portions(some)


def _portions(requests):
    portion, size, article = [], 0, None
    for r in requests:
        mine = r["key"].rpartition(":")[0] if "paragraph" in r["kind"] else None
        if portion and size + r["longest"] > CALL and (mine is None or mine != article):
            yield portion
            portion, size = [], 0
        portion.append(r)
        size, article = size + r["longest"], mine
    if portion:
        yield portion


def captions_for(pics, spoken, language):
    return [{"key": caption_key(p, language), "kind": "caption", "shortest": 15, "longest": 55, "pictures": [note(p, {}, p.description)]}
            for p in pics if p.description and p.id not in spoken]


def without_echoes(known, requests):
    """Paragraphs of one article: each near its length, without the sentences that an earlier one has already said."""
    said = set()
    for r in (r for r in requests if not r.get("head")):
        kept = []
        for sentence in re.split(r"(?<=[.!?…])\s+", known.get(r["key"], "")):
            if sentence and (plain := sentence.lower().strip()) not in said:
                said.add(plain)
                kept.append(sentence)
        if r["key"] in known:
            text, most = " ".join(kept), 1.1 * r["longest"]
            known[r["key"]] = split_to_fit(text, lambda t: len(t) <= most, whole_sentences=True)[0] if len(text) > most else text


class Writing(TypedDict):
    """Where the writing of a story stands, kept at every step: plain words and numbers only."""
    known: dict           # key -> the words written for it
    fresh: list           # keys written in this run: only those are asked for again
    queue: list           # the portions still to be sent to the writer
    portions: int         # how many there were at first: how far this writing is
    spare: dict           # key -> [words that did not fit, the length wanted]: kept if the next ones are no nearer
    problem: str          # what stopped the writing (the budget used up): nothing more is asked
    missed: str           # a writer that did not answer, twice: the rest goes on, and its places are asked again
    attempt: int
    poor: list            # indexes of the places not filled well
    done: bool
    crowded: list         # [pages, slot, reason]: texts the Art Director could not clear of another text or of a face
    plan: dict            # the Editor-in-Chief's: {"thread", "angles": {page: angle}}, asked for once
    rounds: int           # rounds of the desk: the notes are answered once
    notes: dict           # key -> {"from", "why", "shorter"}: what the Copy Editor and the Art Director ask of the Writer
    returned: dict        # key -> the words sent back with a note: they stay if no better ones come
    desk: list            # every note of this run, [from, pages, slot, why], for the dashboard
    wrong: dict           # key -> {"sentences", "why"}: what still tells of something that is not on its page, to be taken out
    first: dict           # key -> its first words, which were right: they stand instead of a worse second version


STOPPED = "We couldn't write your story just now. Try Write the inside pages again in a few minutes."


TITLE_STYLES = ("chapter_title", "feature_headline")
RETRY_AFTER = 3     # seconds before a writer that did not answer is asked again, once
WRITERS = 3         # portions of the story written at the same time


NAMED_IN = ("standfirst", "subtitle")      # where the owner's names, place and date are named: the first article's opening line


def _where_named(wanted):
    """The request where the reader learns who, where and when: the standfirst of the first article inside the magazine,
    or else the first paragraph of its first article. None when the story has neither."""
    inside = [(page, e, requests) for page, e, requests in wanted if page.content.role not in ("cover", "back")]
    first = next((requests[0] for _, e, requests in inside if base(e.slot) in NAMED_IN), None)
    return first or next((requests[0] for _, e, requests in inside if base(e.slot) == "body"), None)


def _outcome(work, requests):
    """(words, None), or ({}, the error) when the writer could not be asked or did not answer."""
    try:
        return work(requests), None
    except writer.budget.BudgetExhausted as exc:
        return {}, exc
    except writer.ProviderError:
        # a connection that dropped once (Christmas Party: APIConnectionError) is asked again once, after a breath
        time.sleep(RETRY_AFTER)
        try:
            return work(requests), None
        except (writer.budget.BudgetExhausted, writer.ProviderError) as exc:
            return {}, exc


def take_out(wanted, known, wrong, first, put):
    """What still tells of something that is not on its page, after it was written again: a badge goes with its title, an
    article loses the sentence, a headline gives way to a subhead of its article (or, in tell, to the caption of its first
    photograph). `first`: first words that were right, back in their place.
    Returns what was done, as notes of the desk."""
    done = []
    known |= first

    def emptied(page, slot):
        """No words and no blind text in this place, now and when the magazine is opened again."""
        page.content.texts.pop(slot, None)
        page.content.placeholder.pop(slot, None)
        page.content.bare = sorted({*page.content.bare, slot})
    for page, e, requests in wanted:
        mine = [r for r in requests if r["key"] in wrong and known.get(r["key"])]
        for r in mine:
            known[r["key"]] = writer.cleared(known[r["key"]], wrong[r["key"]])
            if not known[r["key"]]:
                del known[r["key"]]
            done.append(["Proofreader", str(page.first_page), e.slot, f"Taken out, still wrong when written again: it {wrong[r['key']]['why']}."])
        if mine and base(e.slot) == "body":             # the title of a part whose paragraphs are gone goes too
            for r, after in zip(requests, [*requests[1:], None]):
                if r.get("head") and not (after and not after.get("head") and known.get(after["key"])):
                    known.pop(r["key"], None)
        if mine or any(r["key"] in first for r in requests):
            put(page, e, requests)
        if mine and base(e.slot) == "tip" and not page.content.texts.get(e.slot):
            title = e.slot.replace("tip", "tip_title", 1)
            for other, t, rs in wanted:
                if other is page and t.slot == title:
                    known.pop(rs[0]["key"], None)
            emptied(page, title)                        # and its circle, shown only with words (shown_with)
        if mine and base(e.slot) not in ("body", "headline") and not page.content.texts.get(e.slot):
            emptied(page, e.slot)
    for page, e, requests in wanted:
        if e.slot == "headline" and requests[0]["key"] in wrong and not page.content.texts.get(e.slot):
            for other, body, rs in wanted:
                head = next((r for r in rs if r.get("head") and known.get(r["key"])), None) if other is page and base(body.slot) == "body" else None
                if head:
                    known[requests[0]["key"]] = known.pop(head["key"])      # never the same line twice on a page
                    put(page, e, requests)
                    put(page, body, rs)
                    break
    return done


def tell(issue, pages, design, pics, setting, captions, again=False, progress=None):
    """Put the story into the pages. Returns '', or STOPPED when no words at all could be written: a place or two that
    did not fit is not told to the customer (the admin sees writing_failures), a story that is not there at all is."""
    spoken, told = own_words(captions, issue.edits), pillars(issue.brief)
    filler = Filler(looks.cover_words(issue.look, issue.language))
    for page in pages:
        page.content.bare = []
    for page in pages:              # the story goes where blind text stands: no place of the page is left without it
        fill(registry.get_template(page.content.template_id), page.content, setting, page.first_page, filler)
    wanted, lines = places(pages, design, pics, spoken, issue.language, stamp(issue), issue.edits), captions_for(pics, spoken, issue.language)
    things = landmarks(issue.brief)         # names, place and date: named in the magazine at least once
    named_at = _where_named(wanted)
    if things and named_at:
        named_at["name_here"] = things
    asked = [r for _, _, requests in wanted for r in requests] + lines
    known = {} if again else {r["key"]: issue.copy[r["key"]] for r in asked if r["key"] in issue.copy}
    everything = [n for p in pics if (n := note(p, spoken, p.caption))]
    by_id, spare, problem, fresh = {p.id: p for p in pics}, {}, "", set()

    def put(page, e, requests):
        """Whether the place is filled well."""
        page.content.texts.pop(e.slot, None)
        whole = "\n".join(f"{HEAD}{known[r['key']]}" if r.get("head") else glanced(known[r["key"]]) if base(e.slot) == "glance" else known[r["key"]]
                          for r in requests if known.get(r["key"]))
        place = page.content, setting, page.first_page, e.slot
        text = no_more_than_blind(*place, trimmed(registry.get_template(page.content.template_id), page.content, setting, page.first_page, e, whole))
        if not text and whole and (e.style in TITLE_STYLES or base(e.slot) == "headline"):
            # a title never stays empty in print: the longest beginning of it that takes the place (cut_title)
            text = next((t for t in cut_title(whole) if no_more_than_blind(*place, t)), "")
        if text and base(e.slot) == "body":     # an article never closes on the title of a part that is not there
            text = unhung(text)
        if text and base(e.slot) != "body":     # what the fitting left of a line: one sentence ends as every line does
            text = writer.finish(text, requests[0]["kind"])
        if text:
            page.content.texts[e.slot] = text
            # what it was written from: the photographs its requests were written for (a paragraph, its own), the owner's facts
            written_from = list(dict.fromkeys(a for r in requests if known.get(r["key"]) for a in r.get("_photos", ())))
            shown = written_from if base(e.slot) == "body" and written_from else binding.on_spread(page.content)
            binding.record(page.content, e.slot, "ours", "spread", shown, [f"brief:{k}" for k, v in told.items() if v]
                           + [f"note:{a}" for a in shown if spoken.get(a)])
        if base(e.slot) == "body":
            return len(whole) >= ENOUGH * len(page.content.placeholder[e.slot])
        return bool(text) and fits(page, e, text)

    def fits(page, e, text):
        """Short words fill their place when they take its room, or when they are as long as the sample text and only
        break into fewer lines: where a line breaks is not in the writer's hands."""
        room = against_blind(page.content, setting, page.first_page, e.slot, text)
        wanted = len(page.content.placeholder.get(e.slot, "")) * (SHORTER if e.slot == "headline" and page.content.variation % 2 else 1)
        return room == 0 or (room < 0 and base(e.slot) != "body" and len(text) >= NEARLY * wanted)

    # The writing is a graph of the newsroom: ask for what is missing, write it a portion at a time, set it into the
    # pages, and ask again for what did not take its place. Within a job every step is a checkpoint: a job run again
    # after a stop keeps the words the stopped run had already paid for.
    from apps.newsroom.run import END, START, Run, StateGraph, thread_of
    run = Run(thread_of(issue, "write"))
    earlier = run.earlier()
    known |= earlier.get("known", {})
    fresh |= set(earlier.get("fresh", ()))

    say = progress or (lambda stage, f=0, message="": None)     # who in the newsroom is at work, for the customer
    page_of = {r["key"]: page.first_page for page, _, requests in wanted for r in requests}
    owner_names = proofreader.names(" ".join([told.get("details", ""), *writer.told.names(issue.edits)]))
    owner_said = " ".join([issue.title, *map(str, told.values()), *writer.told.facts(issue.edits), *spoken.values()])

    def far(state, f=0.0):
        """How far the story is, 0 to 1. The first writing takes the most; every text asked for again (it did not take its
        place) and the one answer to the desk have a part of their own, so the bar goes on through them."""
        if state["rounds"]:
            return 0.85 + 0.12 * f
        n = state["attempt"]
        return 0.08 + 0.57 * f if not n else 0.65 + 0.15 * (n - 1 + f) / (ATTEMPTS - 1)

    again_ = lambda state: bool(state["attempt"] or state["rounds"])

    def plan(state):
        """The Editor-in-Chief: one small call that gives the magazine its red thread and every page its angle, before a
        word is written. Only when most of the story is still to be written; a plan made before is kept."""
        if state["plan"]:
            return {}
        missing = {page_of[r["key"]] for r in asked if r["key"] not in state["known"] and r["key"] in page_of}
        if len(missing) < PLANNED:
            return {}
        say(team.THREADING, 0.0)
        pages_ = {}
        for page, e, requests in wanted:
            if page.first_page in missing:
                entry = pages_.setdefault(page.first_page, {"page": page.first_page, "texts": [], "pictures": requests[0]["pictures"]})
                entry["texts"].append(requests[0]["kind"].split(",")[0])
        try:
            return {"plan": writer.plan_story(issue, list(pages_.values()))}
        except (writer.budget.BudgetExhausted, writer.ProviderError):
            return {}                       # the story is written without a plan, as before


    def ask(state):
        """The Editor-in-Chief gives out the work: what is missing, a portion at a time; a text sent back from the desk goes
        with its note, and shorter when it was asked to be."""
        if not again_(state):
            say(team.PLANNING, 0.05)
        missing = []
        for r in asked:
            if r["key"] in state["known"]:
                continue
            if note := state["notes"].get(r["key"]):
                f = note.get("shorter", 1)
                r = r | {"note": note["why"], "shortest": max(round(r["shortest"] * f), 6), "longest": max(round(r["longest"] * f), 8)}
            missing.append(r)
        return {"fresh": sorted(set(state["fresh"]) | {r["key"] for r in missing}),     # what was written before stays as it is
                "queue": (queue := [list(p) for p in portions(missing)]), "portions": len(queue)}

    def write(state):
        """The Writer: up to WRITERS portions at a time, side by side (one after the other where settings.AI workers is 1).
        Portions written together do not see each other's beginnings; the Copy Editor reads them all afterwards."""
        def tell_(left):
            total = max(state["portions"], left, 1)
            say(team.POLISHING if again_(state) else team.WRITING, far(state, 1 - left / total),
                f"{left} part{'s' if left > 1 else ''} to go" if left and not again_(state) else "")
        tell_(len(state["queue"]))
        plan_ = state["plan"] or (issue.newsroom or {}).get("plan") or {}     # this run's plan, or the one kept
        angles = plan_.get("angles", {}) if state["plan"] else {
            page.first_page: a for page in pages if (a := plan_.get("by_role", {}).get(page.content.role))}
        written = list(state["known"].values())

        def one(requests):
            asked_by = sorted({n["from"] for r in requests if (n := state["notes"].get(r["key"]))})
            with budget.charged_to(" + ".join(asked_by) or "Writer"):      # a note answered is the cost of who sent it
                return _one(requests)

        def _one(requests):
            portion = [r | ({"angle": a} if (a := angles.get(page_of.get(r["key"])) or angles.get(str(page_of.get(r["key"])))) else {})
                       for r in requests]
            words = writer.write_story(issue, portion, everything, written, summary(pics), plan_.get("thread", ""))
            if settings.AI.get("line_edit") and words:      # the Line Editor: the flat sentences of what was just written, once
                try:
                    words |= writer.line_edit(issue, portion, words)
                except writer.ProviderError:
                    pass
            return words

        def apart(requests):
            try:
                return one(requests)
            finally:
                connection.close()

        batch = state["queue"][:WRITERS if settings.AI["workers"] > 1 else 1]
        found, problem_, missed = {}, "", ""
        if len(batch) == 1:
            outcomes = [_outcome(one, batch[0])]
            tell_(len(state["queue"]) - 1)
        else:
            with ThreadPoolExecutor(len(batch)) as pool:
                outcomes = []
                for outcome in pool.map(lambda r: _outcome(apart, r), batch):      # said from here, as each one comes back
                    outcomes.append(outcome)
                    tell_(len(state["queue"]) - len(outcomes))
        for words, exc in outcomes:
            if exc is None:
                found |= words
            elif not isinstance(exc, writer.budget.BudgetExhausted):
                missed = missed or f"No answer from the writer: {exc}"      # the other portions go on; place() asks it again
            elif not problem_:
                problem_ = "Our writing budget was used up" if isinstance(exc, writer.budget.BudgetExhausted) \
                    else f"No answer from the writer: {exc}"
        if problem_:
            return {"known": state["known"] | found, "queue": [], "problem": problem_}
        return {"known": state["known"] | found, "queue": state["queue"][len(batch):], **({"missed": missed} if missed else {})}

    def place(state):
        nonlocal known                              # put() reads the words from here
        say(team.POLISHING if again_(state) else team.FITTING, far(state, 1))
        known, spare, fresh = dict(state["known"]), {}, set(state["fresh"])
        for key, (text, size) in state["spare"].items():    # of two that are not right, the one nearer to its length
            if abs(len(text) - size) < abs(len(known.get(key, "")) - size):
                known[key] = text
        for key, text in state["returned"].items():     # sent back from the desk and not written again
            known.setdefault(key, text)
            sent = state["notes"].get(key) or {}
            why = "" if sent.get("misfit") else sent.get("why", "")     # its first words told of what is not there
            if known[key] != text and why and copy_editor.worse(known[key], text, why, issue.language):
                known[key] = text                       # written again with more of what was asked away: the earlier words stay
        for key in fresh & set(known):                  # the Proofreader: the owner's names spelled as they spell them,
            # and a joining “, iar” once at most in a paragraph (copy_editor.unjoined): ours to mend, never the Writer's again
            known[key] = copy_editor.unjoined(proofreader.spelled(known[key], owner_names, owner_said), issue.language)
        # past the number a writer would use in the whole magazine, a joining “, iar” starts a sentence of its own
        known |= copy_editor.thinned([(r["key"], known[r["key"]]) for _, _, requests in wanted for r in requests
                                      if r["key"] in fresh and known.get(r["key"])], issue.language)
        for _, e, requests in wanted:
            if base(e.slot) == "body":
                without_echoes(known, requests)
            elif known.get(requests[0]["key"], "").strip(" .").lower() == issue.title.strip().lower():
                del known[requests[0]["key"]]       # the title stands there already
        shorter = {k for k, n in state["notes"].items() if n.get("shorter")}     # asked to be shorter: never too short
        poor = [i for i, (page, e, requests) in enumerate(wanted) if not put(page, e, requests)
                and any(r["key"] in fresh and r["key"] not in shorter for r in requests)]
        done = bool(state["problem"] or not poor or state["attempt"] == ATTEMPTS - 1)
        if not done:
            for i in poor:
                e, requests = wanted[i][1], wanted[i][2]
                for r in requests:
                    if base(e.slot) != "body" or len(known.get(r["key"], "")) < r["shortest"]:
                        spare[r["key"]] = [known.pop(r["key"], ""), (r["shortest"] + r["longest"]) / 2]
        return {"known": known, "spare": spare, "poor": poor, "done": done, "attempt": state["attempt"] + (not done)}

    def drawn_pages():
        seen = set()
        for page, _, _ in wanted:
            if id(page) not in seen:
                seen.add(id(page))
                yield page, (str(page.first_page) if page.span == 1 else f"{page.first_page}–{page.first_page + page.span - 1}"), \
                    resolve(page.content, setting, page.first_page)

    def misfits(keys):
        """The Proofreader: of these texts, those that tell of something neither on their page nor told by the owner."""
        pages_ = {}
        for page, e, requests in wanted:
            texts = [(r["key"], r["kind"], state_words[r["key"]]) for r in requests if r["key"] in keys and state_words.get(r["key"])]
            if texts and page.content.role != "cover":          # the cover's lines are titles of what is inside
                whole = writer.wide(requests)
                shown = [by_id[p.asset_id] for p in page.content.photos.values() if p.asset_id in by_id]
                entry = pages_.setdefault(id(page), {"elsewhere": [] if whole else [p.caption for p in pics if p not in shown and p.caption],
                                                     "told": writer.told.facts(issue.edits, page.content.role), "texts": [],
                                                     "photos": [p.id for p in (pics if whole else shown)],
                                                     "pictures": [n for p in (pics if whole else shown) if (n := note(p, spoken, p.description))]})
                entry["texts"] += texts
        return writer.misfits(issue, list(pages_.values()))

    state_words = {}

    def desk(state):
        """Where the newsroom works together. The Copy Editor reads the whole story (texts that begin alike, repeat a
        headline or a turn of phrase) and the Art Director every page (a text too close to another or over a face, with no
        room for a discreet step). What they ask of the Writer goes as a note with its reason and is answered once,
        whatever the magazine has cost (the Budget Manager only tells admin who spent it); whatever is left after that is noted for us."""
        say(team.CHECKING, 1 if state["rounds"] else 0.8)
        fresh, known_ = set(state["fresh"]), state["known"]
        state_words.clear()
        state_words.update(known_)
        seen_ = []                                      # [pages, slot, why, key or None] of every page the Art Director looked at
        for page, pages_, drawn in drawn_pages():
            for slot, why in [*((s_, "too close to another text") for s_ in drawn.crowded), *((s_, "over a face in the photograph") for s_ in drawn.over_face)]:
                found = next((requests for p, e, requests in wanted if p is page and e.slot == slot), None)
                key = found[-1]["key"] if found else None           # of an article, its last paragraph
                seen_.append([pages_, slot, why, key if key in fresh and known_.get(key) else None])
        answered = bool(state["rounds"] or state["problem"])
        art_notes = {} if answered else {key: {"from": "Art Director", "why": f"It was {why}: write it about a quarter shorter.",
                                               "shorter": 0.75, "at": [pages_, slot]} for pages_, slot, why, key in seen_ if key}
        left = [[pages_, slot, f"{why[:1].upper()}{why[1:]}, with no room for a discreet step"
                 + (" even after the Writer's shorter version" if answered and key else "")]
                for pages_, slot, why, key in seen_ if answered or not key]
        if answered:                                    # the notes were answered: what is left is for us
            # only what was written again is read again; what is still wrong is taken out, or gives way to first words that were right
            wrong = {} if state["problem"] else misfits({k for k in state["returned"] if k in fresh})
            first = {k: state["returned"][k] for k in wrong if state["notes"].get(k) and not state["notes"][k].get("misfit")}
            return {"notes": {}, "crowded": left, "wrong": {k: w for k, w in wrong.items() if k not in first}, "first": first}
        texts = [(r["key"], f"{page.first_page}:{e.slot}", r["kind"], known_[r["key"]])
                 for page, e, requests in wanted for r in requests if known_.get(r["key"])]
        owned = " ".join([issue.title, *map(str, told.values())])
        where = {r["key"]: [str(page.first_page), e.slot] for page, e, requests in wanted for r in requests}
        copy_notes = {k: {"from": "Copy Editor", "why": f"It {why}." if ":" in why else f"It {why}: write it otherwise.", "at": where.get(k, ["", ""])}
                      for k, why in copy_editor.echoes(texts, owned, issue.language).items() if k in fresh and k not in art_notes}
        if things and named_at and (missing := copy_editor.unnamed(things, [t for *_, t in texts])):
            # what the owner gave as names, place and date and no text names: the Copy Editor asks it where the reader
            # learns who, where and when (Our Wedding: "Galați" and "24 septembre" nowhere)
            key = named_at["key"]
            if key in fresh and key not in art_notes:
                why = f"It does not name {', '.join(f'“{m}”' for m in missing)}, which the owner gave: name each here once in a sentence of its own, the names spelled as the owner wrote them"
                earlier_ = copy_notes.get(key, {}).get("why", "")
                copy_notes[key] = {"from": "Copy Editor", "why": f"{earlier_[:-1]}; {why[0].lower()}{why[1:]}." if earlier_ else f"{why}.",
                                   "at": where.get(key, ["", ""])}
        notes = art_notes | copy_notes
        told_of = [[n["from"], *n["at"], n["why"]] for n in notes.values()]
        for key, wrong in misfits(fresh).items():       # the Proofreader: every text against the photographs beside it
            mine = {"from": "Proofreader", "why": writer.misfit_note(wrong), "at": where.get(key, ["", ""]), "misfit": True}
            told_of.append(["Proofreader", *mine["at"], mine["why"]])
            notes[key] = notes.get(key, {}) | mine | ({"why": f"{notes[key]['why']} {mine['why']}"} if key in notes else {})
        # the Budget Manager holds nothing back: every note is answered, and what it cost is charged to who asked for it
        if notes:
            say(team.POLISHING, 0.85, f"{len(notes)} text{'s' if len(notes) != 1 else ''} to write again")
        return {"rounds": 1, "notes": notes, "returned": {k: known_[k] for k in notes}, "crowded": left,
                "known": {k: v for k, v in known_.items() if k not in notes},
                "desk": told_of}

    graph = StateGraph(Writing)
    for node in (plan, ask, write, place, desk):
        graph.add_node(node.__name__, run.step(node))
    graph.add_edge(START, "plan")
    graph.add_edge("plan", "ask")
    graph.add_conditional_edges("ask", lambda s: "write" if s["queue"] else "place", ["write", "place"])
    graph.add_conditional_edges("write", lambda s: "write" if s["queue"] else "place", ["write", "place"])
    graph.add_conditional_edges("place", lambda s: "desk" if s["done"] else "ask", ["desk", "ask"])
    graph.add_conditional_edges("desk", lambda s: "ask" if s["notes"] else END, ["ask", END])
    final = run.invoke(graph, {"known": known, "fresh": sorted(fresh), "queue": [], "portions": 0, "spare": {}, "problem": "", "missed": "", "attempt": 0, "poor": [],
                               "done": False, "crowded": [], "plan": earlier.get("plan") or {},
                               "rounds": earlier.get("rounds", 0), "notes": {}, "returned": earlier.get("returned", {}),
                               "desk": earlier.get("desk", []), "wrong": {}, "first": {}})
    known, problem = final["known"], final["problem"] or final.get("missed", "")
    taken = take_out(wanted, known, final.get("wrong") or {}, final.get("first") or {}, put)
    poor = [(wanted[i][1], wanted[i][2]) for i in final["poor"]]
    for page, e, requests in wanted:                # a headline that failed three times: the caption of the first picture
        if e.slot == "headline" and not page.content.texts.get(e.slot):
            first = next((by_id[p.asset_id] for p in page.content.photos.values() if p.asset_id in by_id), None)
            if first and (text := known.get(caption_key(first, issue.language))):
                known[requests[0]["key"]] = text
                put(page, e, requests)
    for page in {id(p): p for p, _, _ in wanted}.values():     # a badge with words never stands without its title
        for slot in badge_titles(page.content, setting, page.first_page, design, issue.language,
                                 {e.slot: known.get(rs[0]["key"], "") for p, e, rs in wanted if p is page and base(e.slot) == "tip_title"}):
            if not page.content.texts.get(slot):
                continue                                # taken away over a badge with no words: nothing to bind
            shown = binding.on_spread(page.content)
            binding.record(page.content, slot, "ours", "spread", shown, [f"brief:{k}" for k, v in told.items() if v]
                           + [f"note:{a}" for a in shown if spoken.get(a)])
    setting.suggested.update({p.id: known[key] for p in pics if (key := caption_key(p, issue.language)) in known})
    issue.copy = dict([*(i for i in issue.copy.items() if i[0] not in known), *known.items()][-KEPT:])
    missed = {id(e) for e, _ in poor}
    issue.writing_failures = [*([{"reason": problem}] if problem else []), *({
        "pages": str(page.first_page) if page.span == 1 else f"{page.first_page}–{page.first_page + page.span - 1}", "slot": e.slot,
        "reason": "Kept the whole sentences that fit" if page.content.texts.get(e.slot) else "Nothing fitted: empty in print"}
        for page, e, _ in wanted if id(e) in missed and not (page.content.texts.get(e.slot) and (
            fits(page, e, page.content.texts[e.slot]) if base(e.slot) != "body" else against_blind(
                page.content, setting, page.first_page, e.slot, page.content.texts[e.slot]) == 0)))]
    issue.writing_failures += [{"pages": pages_, "slot": slot, "reason": reason} for pages_, slot, reason in final["crowded"]]
    if things and named_at and (missing := copy_editor.unnamed(things, [t for t in known.values() if t])):
        page_, e_ = next((p, e) for p, e, rs in wanted if named_at in rs)
        issue.writing_failures += [{"pages": str(page_.first_page) if page_.span == 1 else f"{page_.first_page}–{page_.first_page + page_.span - 1}", "slot": e_.slot,
                                    "reason": f"Not named anywhere: {', '.join(missing)}"}]
    issue.writing_failures += [{"pages": str(page.first_page), "slot": slot, "reason": "No words and no blind text: never written"}
                               for page in pages for slot in bare_places(registry.get_template(page.content.template_id), page.content, setting, filler)]
    plan_ = final["plan"] or (issue.newsroom or {}).get("plan") or {}     # kept in the magazine: every later rewrite writes from it
    angles = {str(k): v for k, v in plan_.get("angles", {}).items()}
    role_of = {str(page.first_page): page.content.role for page in pages}
    by_role = {**plan_.get("by_role", {}), **{role_of[k]: v for k, v in angles.items() if k in role_of}}
    issue.newsroom = {**(issue.newsroom or {}), "plan": {"thread": plan_.get("thread", ""), "angles": angles, "by_role": by_role},
                      "desk": [*final["desk"], *taken]}
    type(issue).objects.filter(pk=issue.pk).update(copy=issue.copy, writing_failures=issue.writing_failures, newsroom=issue.newsroom)
    if problem and not any(page.content.texts.get(e.slot) for page, e, _ in wanted):
        return STOPPED
    return ""          # the customer is told nothing: the admin sees writing_failures


COVER_TRIES = 3     # the cover lines are asked for again only where they did not take their place exactly
LONGER = 1.25       # times the sample: words no longer than that stand whole where they stay inside their place
NOT_ON_COVER_DESK = {"masthead", "person", "number", "issue_label", "date_label"}     # the name, its number and date: never read as lines


class CoverWriting(TypedDict):
    """Where the writing of a cover stands: plain words only."""
    found: dict           # slot -> a line that takes its place
    missing: dict         # slot -> the line there now, whose room a new one has to take
    closest: dict         # slot -> a line in the magazine's language that is not too long (any_room)
    tried: dict           # slot -> the last line written for it
    retold: dict          # slot -> a note for a line that said the magazine's name: asked for anew
    tries: int
    notes: dict           # slot -> what the Copy Editor asks of the Writer
    returned: dict        # slot -> the line sent back: it stays if no better one comes
    rounds: int           # the Copy Editor reads the cover once
    desk: list            # [from, page, slot, why] of every note, for the dashboard


def kind_of(slot):
    """What a line of the cover is, for the writer: its headline, its subtitle, the title of one of its sections, or the line
    under that title (so each section title and its line read as a pair). Every kind starts with "cover", so the writer sees
    every picture, and names a display line, so it is set in sentence case."""
    section = re.fullmatch(r"teaser_(\w+?)(_note)?", slot)
    if section:
        return f"cover teaser {section[1]} line, under its section title" if section[2] else f"cover teaser {section[1]}, a section title"
    if slot == "person_note":
        return "cover line under the name of the person celebrated, which stands above it: never the name again"
    return "cover subtitle" if slot.startswith("subtitle") else f"cover {slot.replace('_', ' ')}"


def cover_lines(issue, content, setting, page, pics, spoken, lines, chapters=(), any_room=False):
    """Edit > Write the cover. `chapters`: the titles of the magazine's chapters, which its section titles announce. `lines`: {slot: the line that stands there now}, whose room each new line has to take:
    the same type size and the same lines, or a line nearly as long; a line that sizes itself to its words may also be set
    smaller, while it stays large, or larger within the height it has now. Returns {slot: text} for those that did; the others
    keep their line. `any_room`: the look's lines are in another language than the magazine, so a line that never took the
    room exactly is still better in the magazine's language than left as it was, when it is not too long for its place.
    Raises writer.ProviderError or BudgetExhausted when nothing could be asked."""
    by_id = {p.id: p for p in pics}
    shown = [by_id[p.asset_id] for p in content.photos.values() if p.asset_id in by_id]
    everything = [n for p in pics if (n := note(p, spoken, p.caption))]
    trial = content.model_copy(update={"placeholder": content.placeholder | lines,
                                       "texts": {s: t for s, t in content.texts.items() if s not in lines},
                                       "edited": [s for s in content.edited if s not in lines]})

    def fits(slot, text):
        room = against_blind(trial, setting, page, slot, text)
        return room == 0 or (room < 0 and len(text) >= NEARLY * len(lines[slot])) or keeps_cover_shape(trial, setting, page, slot, text)

    # The cover is written as a small graph of the newsroom: the Writer writes its lines (asked again only where they did
    # not take their place), then the Copy Editor reads them together, once: a word of meaning said twice on the cover
    # ("Sărut tandru", "Un sărut, apoi zâmbete") goes back with its note, and a line that comes back no better keeps its
    # first words.
    from apps.newsroom.run import END, START, Run, StateGraph
    order = [e.slot for e in registry.get_template(content.template_id).texts]
    owned = " ".join([issue.title, *map(str, pillars(issue.brief).values())])

    def write(state):
        found, missing, closest, tried = dict(state["found"]), dict(state["missing"]), dict(state["closest"]), dict(state["tried"])
        notes, retold = state["notes"], dict(state.get("retold") or {})
        asked = [{"key": slot, "kind": kind_of(slot), "shortest": round(len(line) * 0.9), "longest": max(round(len(line) * 1.1), 12),
                  "pictures": [n for p in shown if (n := note(p, spoken, p.description))],
                  **({"inside": list(chapters)} if slot.startswith("teaser") and chapters else {}),     # what the section announces
                  **({"note": notes[slot]} if slot in notes else {"note": retold[slot]} if slot in retold else {})}
                 for slot, line in missing.items()]
        try:
            if notes:
                with budget.charged_to("Copy Editor"):      # a note answered is the cost of who sent it
                    written = writer.write_story(issue, asked, everything, [*found.values(), *content.texts.values()], summary(pics))
            else:
                written = writer.write_story(issue, asked, everything, [*found.values(), *content.texts.values()], summary(pics))
        except (writer.budget.BudgetExhausted, writer.ProviderError):
            if not notes:
                raise
            written = {}                                # the lines sent back keep their first words
        for slot, text in written.items():
            if slot in missing and text.strip(" .").lower() == issue.title.strip().lower():
                # the magazine's name, which the masthead shows already: asked once more, for a line of its own (Christmas
                # Home: its headline stayed "The big day" in English)
                retold[slot] = (f"It said the magazine's name “{issue.title}”, which the masthead shows already: "
                                "give this place a line of its own.")
            elif slot in missing:
                tried[slot] = text
                if fits(slot, text):
                    found[slot] = text
                    del missing[slot]
                elif any_room and text.strip() and against_blind(trial, setting, page, slot, text) <= 0:
                    closest[slot] = text
        return {"found": found, "missing": missing, "closest": closest, "tried": tried, "retold": retold,
                "tries": COVER_TRIES if notes else state["tries"] + 1}

    def desk(state):
        if state["rounds"]:                             # the notes were answered, once
            found = {**{s: t for s, t in state["returned"].items() if s not in state["closest"]}, **state["found"]}
            # read once more by us, without the Writer: a line written again that brings a word the cover has already
            # (Christmas Party: "Cu drag, acasă", then "Cu grijă, acasă") gives way to its first words when those repeat less
            standing = {s: t for s, t in content.texts.items() if s not in lines and s not in NOT_ON_COVER_DESK and t}

            def repeats(chosen):
                on_ = {**standing, **state["closest"], **chosen}
                return copy_editor.cover_echoes([(s, on_[s]) for s in order if on_.get(s)], owned)
            for s, first in state["returned"].items():
                if s in found and found[s] != first and repeats({**found, s: first}) < repeats(found):
                    found[s] = first
            return {"found": found, "missing": {s: l for s, l in state["missing"].items() if s not in found}, "notes": {}}
        found, on = state["found"], {**state["closest"], **state["found"]}      # every line ours that will stand there
        standing = {s: t for s, t in content.texts.items() if s not in lines and s not in NOT_ON_COVER_DESK and t}
        read = [(s, on.get(s) or standing.get(s)) for s in order if on.get(s) or standing.get(s)]
        notes = {s: f"It {why}: write it otherwise." for s, why in copy_editor.cover_repeats(read, owned, issue.language).items() if s in on}
        if any_room:        # a line still in the look's language (Christmas Party: "The party" on a Romanian cover): asked once more
            notes |= {s: f"It is still “{lines[s]}”, the sample's words in another language: write a line of the magazine's "
                         f"own, in its language, no longer than these." for s in state["missing"] if s not in on}
        if not notes:
            return {"rounds": 1, "notes": {}}
        # what stays on the cover, so that a line written again does not bring one of its words back
        kept = [t for s, t in read if s not in notes]
        if kept:
            notes = {s: f"{why} The cover keeps “{'”, “'.join(kept)}”: use none of their words." for s, why in notes.items()}
        return {"rounds": 1, "notes": notes, "returned": {s: on[s] for s in notes if s in on},
                "found": {s: t for s, t in found.items() if s not in notes},
                "closest": {s: t for s, t in state["closest"].items() if s not in notes},
                "missing": {**state["missing"], **{s: lines[s] for s in notes}}, "tries": COVER_TRIES - 1,
                "desk": [["Copy Editor", str(page), s, why] for s, why in notes.items()]}

    graph = StateGraph(CoverWriting)
    for node in (write, desk):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "write")
    graph.add_conditional_edges("write", lambda s: "write" if s["missing"] and s["tries"] < COVER_TRIES else "desk", ["write", "desk"])
    graph.add_conditional_edges("desk", lambda s: "write" if s["notes"] else END, ["write", END])
    final = Run(None).invoke(graph, {"found": {}, "missing": dict(lines), "closest": {}, "tried": {}, "retold": {}, "tries": 0, "notes": {},
                                     "returned": {}, "rounds": 0, "desk": []})
    found, missing, closest, tried = final["found"], final["missing"], final["closest"], final["tried"]
    if final["desk"]:                                   # for the dashboard, with the inside pages' notes
        issue.newsroom = {**(issue.newsroom or {}), "desk": [*(issue.newsroom or {}).get("desk", []), *final["desk"]]}
        type(issue).objects.filter(pk=issue.pk).update(newsroom=issue.newsroom)
    if any_room:                # never left in the look's language: a line too long is cut as a title is (cut_title)
        for slot in [s for s in missing if s not in closest and s in tried]:
            # the words as they were written first: "Chipuri dragi" is a hair wider than the sample it was measured by and
            # stands well in its place, and a line of two words has no shorter form (Ziua mea: "A year in pictures" stayed)
            cuts = [tried[slot], *cut_title(tried[slot])]
            if cut := next((t for t in cuts if fits(slot, t) or against_blind(trial, setting, page, slot, t) <= 0), "") or \
                    next((t for t in ([cuts[0]] if len(cuts[0]) <= LONGER * len(lines[slot]) else []) + cuts[:0:-1]
                          if stays_inside(trial, setting, page, slot, t)), ""):   # smaller, but ours
                closest[slot] = cut
    return found | {slot: text for slot, text in closest.items() if slot in missing}
