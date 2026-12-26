"""Write my story: words for exactly those places that show sample text, as long as the sample text is.

The pages are composed first, so every text is written for the photographs beside it and for the room it has. What has
been written is kept with the magazine: the same place with the same photographs, voice and details is never paid for
twice. What cannot be written or made to fit is not told to the customer: it is kept for the admin, and the place keeps
the whole sentences that fit, or stays empty in print.
"""
import json
import hashlib
import re
from typing import TypedDict

from apps.analysis import writer
from apps.layouts import registry
from apps.layouts.resolver import resolve
from apps.rendering.text import HEAD, split_to_fit

from . import binding, looks
from .brief import pillars
from .composer import against_blind, bare_places, caption_key, fill, keeps_cover_shape, no_more_than_blind, own_words, trimmed
from .placeholder import Filler

KEPT = 900          # texts remembered per magazine, enough for several templates and sizes
ENOUGH = 0.95       # of the room: a shorter article is asked for once more
PARAGRAPH = 360     # characters. Articles are written in paragraphs, whose length a model can keep to
ATTEMPTS = 5        # only what does not take the room of the blind text is asked for again
NEARLY = 0.85      # of the sample text's length: short words as long as that fill their place, whatever their line breaks
CALL = 11000         # characters written in one request, so that a long magazine does not run into the time limit


def note(pic, spoken, text):
    """What is known about a photograph, for the writer: what the owner says first, then what was seen."""
    return {k: v for k, v in (("owner_says", spoken.get(pic.id, "")), ("seen", text), ("details", list(pic.details))) if v}


def base(slot):
    """A second place of a kind is written as the first: body_2 as running text, tip_2 as a tip."""
    return re.sub(r"_\d+$", "", slot)


def stamp(issue):
    """What every text of this magazine depends on besides its place: the prompts, the voice and what was told."""
    told = json.dumps(writer.told.pillars(issue.brief), sort_keys=True, ensure_ascii=False)
    return f"v{writer.PROMPT_VERSION}|{issue.voice}|{issue.look}|{hashlib.sha256(told.encode()).hexdigest()[:12]}"


def places(pages, design, pics, spoken, language, tone="drama"):
    """[(page, text element, requests)] for every lorem ipsum on these pages, apart from captions. An article is several
    requests, one for each paragraph."""
    by_id, found = {p.id: p for p in pics}, []
    for page in pages:
        content = page.content
        shown = [by_id[p.asset_id] for p in content.photos.values() if p.asset_id in by_id]
        for e in registry.get_template(content.template_id).texts:
            filler = content.placeholder.get(e.slot)
            if not filler or e.slot.startswith("caption_") or e.slot in content.edited or content.texts.get(e.slot):
                continue
            size, kind = len(filler), f"{content.role.split('_')[-1]} {e.slot.replace('_', ' ')}"
            key = hashlib.sha256("|".join([design, content.role, e.slot, str(size), tone, language, *(
                f"{p.sha}{spoken.get(p.id, '')}" for p in shown)]).encode()).hexdigest()[:24]
            common = {"pictures": [n for p in shown if (n := note(p, spoken, p.description))]}
            if base(e.slot) == "body":
                heads = [line for line in filler.split("\n") if line.startswith(HEAD)]
                size -= sum(len(line) + 1 for line in heads)
                parts = max(round(size / PARAGRAPH), 1)
                seen = common["pictures"]           # each paragraph has its own picture, so they do not circle around one
                requests = [{"pictures": seen[i * len(seen) // parts:][:1]} | {"key": f"{key}:{i}", "kind": f"{kind}, paragraph {i + 1} of {parts}",
                                      "shortest": round(size / parts), "longest": round(size / parts * 1.15)} for i in range(parts)]
                for n in range(min(len(heads), parts - 1), 0, -1):       # a subhead before every other paragraph, not the first
                    at = round(n * parts / (min(len(heads), parts - 1) + 1))
                    requests.insert(at, {"key": f"{key}:h{n}", "kind": f"{kind}, subhead before part {at + 1}", "head": True,
                                         "shortest": 8, "longest": 26, "pictures": []})
            elif base(e.slot) == "tip_title":        # its sample is one of the design's titles: ours names the badge's detail
                requests = [common | {"key": key, "kind": kind, "shortest": 6, "longest": max(min(e.capacity or 20, 26), size)}]
            else:
                requests = [common | {"key": key, "kind": kind, "shortest": round(size * 0.9), "longest": max(round(size * 1.1), 12)}]
            found.append((page, e, requests))
    return found


def glanced(text):
    """The list "at a glance" as written, "Date: 14 June | Place: the old mill", with the name of each line above it."""
    rows = [part.partition(":") for part in text.split("|")]
    return "\n".join(f"{HEAD}{name.strip()}\n{value.strip()}" if value.strip() else name.strip() for name, _, value in rows if name.strip())


def summary(pics):
    """The magazine in a few words, for texts that see only their own pictures."""
    seen = list(dict.fromkeys(p.setting for p in pics if p.setting))
    return {"pictures": len(pics), **({"settings": seen[:5]} if seen else {})}


def portions(requests):
    """The requests in portions of at most CALL characters; an article is never divided."""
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
    spare: dict           # key -> [words that did not fit, the length wanted]: kept if the next ones are no nearer
    problem: str
    attempt: int
    poor: list            # indexes of the places not filled well
    done: bool
    crowded: list         # [pages, slot]: texts the art director could not keep clear of another by a discreet step


STOPPED = "We couldn't write your story just now. Try Pages > Rewrite my story again in a few minutes."


def tell(issue, pages, design, pics, setting, captions, again=False):
    """Put the story into the pages. Returns '', or STOPPED when no words at all could be written: a place or two that
    did not fit is not told to the customer (the admin sees writing_failures), a story that is not there at all is."""
    spoken, told = own_words(captions, issue.edits), pillars(issue.brief)
    filler = Filler(looks.cover_words(issue.look))
    for page in pages:              # the story goes where blind text stands: no place of the page is left without it
        fill(registry.get_template(page.content.template_id), page.content, setting, page.first_page, filler)
    wanted, lines = places(pages, design, pics, spoken, issue.language, stamp(issue)), captions_for(pics, spoken, issue.language)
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
        if text:
            page.content.texts[e.slot] = text
            shown = binding.on_spread(page.content)          # what it was written from: these photographs, the owner's facts
            binding.record(page.content, e.slot, "ours", "spread", shown, [f"brief:{k}" for k, v in told.items() if v]
                           + [f"note:{a}" for a in shown if spoken.get(a)])
        if base(e.slot) == "body":
            return len(whole) >= ENOUGH * len(page.content.placeholder[e.slot])
        return bool(text) and fits(page, e, text)

    def fits(page, e, text):
        """Short words fill their place when they take its room, or when they are as long as the sample text and only
        break into fewer lines: where a line breaks is not in the writer's hands."""
        room = against_blind(page.content, setting, page.first_page, e.slot, text)
        return room == 0 or (room < 0 and base(e.slot) != "body" and len(text) >= NEARLY * len(page.content.placeholder.get(e.slot, "")))

    # The writing is a graph of the newsroom: ask for what is missing, write it a portion at a time, set it into the
    # pages, and ask again for what did not take its place. Within a job every step is a checkpoint: a job run again
    # after a stop keeps the words the stopped run had already paid for.
    from apps.newsroom.run import END, START, Run, StateGraph, thread_of
    run = Run(thread_of(issue, "write"))
    earlier = run.earlier()
    known |= earlier.get("known", {})
    fresh |= set(earlier.get("fresh", ()))

    def ask(state):
        missing = [r for r in asked if r["key"] not in state["known"]]
        return {"fresh": sorted(set(state["fresh"]) | {r["key"] for r in missing}),     # what was written before stays as it is
                "queue": [list(p) for p in portions(missing)]}

    def write(state):
        try:
            words = writer.write_story(issue, state["queue"][0], everything, list(state["known"].values()), summary(pics))
        except (writer.budget.BudgetExhausted, writer.ProviderError) as exc:
            return {"queue": [], "problem": "Our writing budget was used up" if isinstance(exc, writer.budget.BudgetExhausted)
                    else f"No answer from the writer: {exc}"}
        return {"known": state["known"] | words, "queue": state["queue"][1:]}

    def place(state):
        nonlocal known                              # put() reads the words from here
        known, spare, fresh = dict(state["known"]), {}, set(state["fresh"])
        for key, (text, size) in state["spare"].items():    # of two that are not right, the one nearer to its length
            if abs(len(text) - size) < abs(len(known.get(key, "")) - size):
                known[key] = text
        for _, e, requests in wanted:
            if base(e.slot) == "body":
                without_echoes(known, requests)
            elif known.get(requests[0]["key"], "").strip(" .").lower() == issue.title.strip().lower():
                del known[requests[0]["key"]]       # the title stands there already
        poor = [i for i, (page, e, requests) in enumerate(wanted) if not put(page, e, requests) and any(r["key"] in fresh for r in requests)]
        done = bool(state["problem"] or not poor or state["attempt"] == ATTEMPTS - 1)
        if not done:
            for i in poor:
                e, requests = wanted[i][1], wanted[i][2]
                for r in requests:
                    if base(e.slot) != "body" or len(known.get(r["key"], "")) < r["shortest"]:
                        spare[r["key"]] = [known.pop(r["key"], ""), (r["shortest"] + r["longest"]) / 2]
        return {"known": known, "spare": spare, "poor": poor, "done": done, "attempt": state["attempt"] + (not done)}

    def art(state):
        """The art director: every page as it will be drawn, its texts clear of each other (layouts/spacing.py does it
        on every page, also after the customer's own changes); what could not be cleared is noted for us."""
        found, seen = [], set()
        for page, _, _ in wanted:
            if id(page) in seen:
                continue
            seen.add(id(page))
            pages_ = str(page.first_page) if page.span == 1 else f"{page.first_page}–{page.first_page + page.span - 1}"
            found += [[pages_, slot] for slot in resolve(page.content, setting, page.first_page).crowded]
        return {"crowded": found}

    graph = StateGraph(Writing)
    for node in (ask, write, place, art):
        graph.add_node(node.__name__, run.step(node))
    graph.add_edge(START, "ask")
    graph.add_conditional_edges("ask", lambda s: "write" if s["queue"] else "place", ["write", "place"])
    graph.add_conditional_edges("write", lambda s: "write" if s["queue"] else "place", ["write", "place"])
    graph.add_conditional_edges("place", lambda s: "art" if s["done"] else "ask", ["art", "ask"])
    graph.add_edge("art", END)
    final = run.invoke(graph, {"known": known, "fresh": sorted(fresh), "queue": [], "spare": {}, "problem": "", "attempt": 0, "poor": [],
                               "done": False, "crowded": []})
    known, problem = final["known"], final["problem"]
    poor = [(wanted[i][1], wanted[i][2]) for i in final["poor"]]
    for page, e, requests in wanted:                # a headline that failed three times: the caption of the first picture
        if e.slot == "headline" and not page.content.texts.get(e.slot):
            first = next((by_id[p.asset_id] for p in page.content.photos.values() if p.asset_id in by_id), None)
            if first and (text := known.get(caption_key(first, issue.language))):
                known[requests[0]["key"]] = text
                put(page, e, requests)
    setting.suggested.update({p.id: known[key] for p in pics if (key := caption_key(p, issue.language)) in known})
    issue.copy = dict([*(i for i in issue.copy.items() if i[0] not in known), *known.items()][-KEPT:])
    missed = {id(e) for e, _ in poor}
    issue.writing_failures = [*([{"reason": problem}] if problem else []), *({
        "pages": str(page.first_page) if page.span == 1 else f"{page.first_page}–{page.first_page + page.span - 1}", "slot": e.slot,
        "reason": "Kept the whole sentences that fit" if page.content.texts.get(e.slot) else "Nothing fitted: empty in print"}
        for page, e, _ in wanted if id(e) in missed and not (page.content.texts.get(e.slot) and (
            fits(page, e, page.content.texts[e.slot]) if base(e.slot) != "body" else against_blind(
                page.content, setting, page.first_page, e.slot, page.content.texts[e.slot]) == 0)))]
    issue.writing_failures += [{"pages": pages_, "slot": slot, "reason": "Too close to another text, with no room for a discreet step"}
                               for pages_, slot in final["crowded"]]
    issue.writing_failures += [{"pages": str(page.first_page), "slot": slot, "reason": "No words and no blind text: never written"}
                               for page in pages for slot in bare_places(registry.get_template(page.content.template_id), page.content, setting, filler)]
    type(issue).objects.filter(pk=issue.pk).update(copy=issue.copy, writing_failures=issue.writing_failures)
    if problem and not any(page.content.texts.get(e.slot) for page, e, _ in wanted):
        return STOPPED
    return ""          # the customer is told nothing: the admin sees writing_failures


COVER_TRIES = 3     # the cover lines are asked for again only where they did not take their place exactly


def kind_of(slot):
    """What a line of the cover is, for the writer: its headline, its subtitle, the title of one of its sections, or the line
    under that title (so each section title and its line read as a pair). Every kind starts with "cover", so the writer sees
    every picture, and names a display line, so it is set in sentence case."""
    section = re.fullmatch(r"teaser_(\w+?)(_note)?", slot)
    if section:
        return f"cover teaser {section[1]} line, under its section title" if section[2] else f"cover teaser {section[1]}, a section title"
    return "cover subtitle" if slot.startswith("subtitle") else f"cover {slot.replace('_', ' ')}"


def cover_lines(issue, content, setting, page, pics, spoken, lines, chapters=()):
    """Edit > Write the cover. `chapters`: the titles of the magazine's chapters, which its section titles announce. `lines`: {slot: the line that stands there now}, whose room each new line has to take:
    the same type size and the same lines, or a line nearly as long; a line that sizes itself to its words may also be set
    smaller, while it stays large, or larger within the height it has now. Returns {slot: text} for those that did; the others
    keep their line. Raises writer.ProviderError or BudgetExhausted when nothing could be asked."""
    by_id = {p.id: p for p in pics}
    shown = [by_id[p.asset_id] for p in content.photos.values() if p.asset_id in by_id]
    everything = [n for p in pics if (n := note(p, spoken, p.caption))]
    trial = content.model_copy(update={"placeholder": content.placeholder | lines,
                                       "texts": {s: t for s, t in content.texts.items() if s not in lines},
                                       "edited": [s for s in content.edited if s not in lines]})

    def fits(slot, text):
        room = against_blind(trial, setting, page, slot, text)
        return room == 0 or (room < 0 and len(text) >= NEARLY * len(lines[slot])) or keeps_cover_shape(trial, setting, page, slot, text)

    found, missing = {}, dict(lines)
    for _ in range(COVER_TRIES):
        asked = [{"key": slot, "kind": kind_of(slot), "shortest": round(len(line) * 0.9), "longest": max(round(len(line) * 1.1), 12),
                  "pictures": [n for p in shown if (n := note(p, spoken, p.description))],
                  **({"inside": list(chapters)} if slot.startswith("teaser") and chapters else {})}     # what the section announces
                 for slot, line in missing.items()]
        written = writer.write_story(issue, asked, everything, [*found.values(), *content.texts.values()], summary(pics))
        for slot, text in written.items():
            if slot in missing and text.strip().lower() != issue.title.strip().lower() and fits(slot, text):
                found[slot] = text
                del missing[slot]
        if not missing:
            break
    return found
