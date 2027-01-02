"""The chat of a spread: the only place, besides the words under the photographs, where the owner tells us facts.

Optional everywhere. What is told is kept (issue.edits["told"], by the spread's role, so it stays with its pages when the
magazine is made again) and answered by code, never by a model: a short reply, or a pointer to the right button when the
message is about something else. Only "Write it with this" asks the Writer, for this spread alone, a few times at most.
"""
import re
import uuid

from django.db import transaction
from django.utils import timezone

from apps.layouts import registry
from apps.layouts.schema import Content
from apps.rendering.text import plain

from . import binding, copy_editor
from .brief import SAID, WHOLE, facts
from .composer import AUTOMATIC
from .models import Unit
from .services import EditError, FIXED_ROLES, elsewhere, lock_issue, refresh, shortened, snapshot

REWRITES = 3        # times a spread is written again from its chat
KEPT = 30           # messages kept for one spread

GOT_IT = ""         # a fact is simply kept: it shows in the chat, with no reply
FOR_ALL = "Noted for the whole magazine. Press “Write it with this” on the pages you want written again."
# What the chat does not do, found by plain words in the languages we write: the button that does it. Not kept as a fact.
ELSEWHERE = [
    (r"\b(price|cost|pay|paid|payment|order|deliver\w*|shipping|post|courier|pre[tț]|cost[aă]|pl[aă]t\w*|comand\w*|livr\w*|curier|prix|livraison|preis|lieferung|prezzo|spedizione|precio|env[ií]o)\b",
     "For the price, the print and the delivery, see Get your Magazine at the top of the page, or My Magazines once you have paid."),
    (r"\b(crop|zoom|rotate|swap|replace|bigger photo|smaller photo|decup\w*|rote[sș]te|schimb[aă] poza|înlocu\w*)\b",
     "To change a photograph, click it on the page: you can replace, crop or move it there."),
    (r"\b(layout|arrangement|aranjament\w*|a[sș]ezare\w*|mise en page)\b",
     "To arrange these pages another way, use More layouts above them."),
    (r"\b(font|colou?r|culoare|culori)\b",
     "Colours and type come with the look: Cover style changes the cover’s colours."),
]
WHOLE_CUES = r"\b(whole magazine|every page|all (the )?pages|in the magazine|toat[aă] revista|toate paginile|în revist[aă]|tout le magazine|toutes les pages|ganze[nm]? magazin|alle seiten|tutta la rivista|toda la revista)\b"
QUESTION = r"^\s*(how|can|could|where|when|what|why|do|does|is|are|cât|cum|pot|unde|când|ce|de ce|se poate|combien|comment|wie|kann|wo|cuánto|cómo|dónde|quanto|come|dove)\b"


def chats(unit):
    """Whether this spread has a chat: not the cover, the contents, the letter or the back, which are ours."""
    return Content.model_validate(unit.content).role not in FIXED_ROLES


def messages(issue, role):
    return list(((issue.edits or {}).get("told") or {}).get(role, []))


def rewrites_left(issue, role):
    return max(REWRITES - ((issue.edits or {}).get("told_writes") or {}).get(role, 0), 0)


def answer(text):
    """(kept, reply): the fixed reply to a message, and whether it is a fact to keep (None), one for the whole magazine
    (WHOLE) or not kept at all (False)."""
    low = text.lower()
    asked = "?" in low or re.match(QUESTION, low)
    for cue, reply in ELSEWHERE:
        if asked and re.search(cue, low) and len(low.split()) <= 14:     # a short question about something else, not a story
            return False, reply
    if re.search(WHOLE_CUES, low):
        return WHOLE, FOR_ALL
    return None, GOT_IT


def _save(issue, told):
    issue.edits = {**(issue.edits or {}), "told": {k: v for k, v in told.items() if v}}
    issue.save(update_fields=["edits"])


@transaction.atomic
def tell(issue, unit, text):
    """Keep what the owner told us about this spread. Returns the reply. Nothing is written yet."""
    text = " ".join(str(text).split())[:SAID]
    if not text:
        raise EditError("Write something first.")
    content = Content.model_validate(unit.content)
    if content.role in FIXED_ROLES:
        raise EditError("These pages are ours: tell us about the others.")
    issue = lock_issue(issue)
    kept, reply = answer(text)
    if kept is False:
        return reply
    role = WHOLE if kept == WHOLE else content.role
    told = dict((issue.edits or {}).get("told") or {})
    told[role] = [*told.get(role, []), {"id": uuid.uuid4().hex[:10], "text": text, "at": timezone.now().isoformat(timespec="seconds"),
                                        "photos": photos_of(content),
                                        **({"from": content.role} if role == WHOLE else {})}][-KEPT:]
    _save(issue, told)
    return reply


@transaction.atomic
def forget(issue, unit, message):
    """Take back one message of this spread's chat (or one for the whole magazine told here). The words already written stay."""
    issue = lock_issue(issue)
    role = Content.model_validate(unit.content).role
    told = dict((issue.edits or {}).get("told") or {})
    for key in (role, WHOLE):
        told[key] = [m for m in told.get(key, []) if m.get("id") != message]
    _save(issue, told)


def photos_of(content):
    """The photographs of a spread when something was told about it, to know later whether they are still there."""
    return sorted({p.asset_id for p in content.photos.values()})


SAME = 0.5          # of the photographs a message was told beside: fewer of them still on the spread, and it may no longer match


def stale(message, content):
    """Whether the photographs this message was told beside have mostly left the spread (the magazine made again with
    other photos, photos moved). A message from before photos were noted is taken as it is."""
    then = set(message.get("photos") or [])
    return bool(then) and len(then & set(photos_of(content))) < SAME * len(then)


def shown(issue, unit):
    """[{id, text, whole, stale}] what the chat shows: this spread's messages, then those for the whole magazine, wherever they
    were told: any spread may be written with them."""
    content = Content.model_validate(unit.content)
    role = content.role
    return [{"id": m["id"], "text": m["text"], "whole": False, "stale": stale(m, content)} for m in messages(issue, role)] + [  # its own first
        {"id": m["id"], "text": m["text"], "whole": True, "stale": False} for m in messages(issue, WHOLE)]


@transaction.atomic
def keep(issue, unit, message):
    """It still holds for the photographs now on the spread: noted beside them, the mark goes."""
    issue = lock_issue(issue)
    content = Content.model_validate(unit.content)
    told = dict((issue.edits or {}).get("told") or {})
    told[content.role] = [m | {"photos": photos_of(content)} if m.get("id") == message else m for m in told.get(content.role, [])]
    _save(issue, told)


def ours(content):
    """The places of this spread whose words we write from its chat: our words and the blind text, never the owner's own,
    the captions, the automatic lines (folios, running heads) or the places only the owner fills."""
    template = registry.get_template(content.template_id)
    found = []
    for e in template.texts:
        s = e.slot
        if e.own_only or s.startswith(("caption_", "running", "folio")) or s in AUTOMATIC or s in content.edited or s in content.said:
            continue
        source = content.sources.get(s)
        if s in content.placeholder or s in content.bare or (content.texts.get(s) and (source is None or source.origin in ("ours", "design"))):
            found.append(e)
    return found


def _places(issue, unit, content, said, notes=None):
    from apps.analysis import writer
    from apps.analysis.photos import ai_reports
    from apps.library.models import Photo
    from .composer import own_words
    reports = ai_reports(issue)
    photos = list(Photo.objects.filter(pk__in=[p.asset_id for p in content.photos.values()]))
    spoken = own_words({str(p.pk): p.caption for p in photos if p.caption}, issue.edits)
    pictures = [p for p in ({k: v for k, v in (("owner_says", spoken.get(str(p.pk), "")), ("seen", reports.get(p.sha256, {}).get("description", ""))) if v}
                            for p in photos) if p]
    angle = writer.plan_of(issue, content.role)[1]
    places = []
    for e in ours(content):
        if notes is not None and e.slot not in notes:
            continue
        # as long as the story first wrote it: the sample text the page was made with (a headline of 109 characters of
        # room is still a headline of about 40), only running text a little longer for what was told, never past its room
        size = len(content.placeholder.get(e.slot) or "") or len(plain(content.texts.get(e.slot, ""))) or round((e.capacity or 200) * 0.6)
        longest = round(size * 1.1)
        if e.slot.startswith("body"):
            longest = min(longest + sum(len(f) for f in said), round((e.capacity or longest) * 0.9))
        kind = f"{content.role.split('_')[-1]} {e.slot.replace('_', ' ')}" + (", paragraph 1 of 1" if e.slot.startswith("body") else "")
        places.append({"key": e.slot, "kind": kind, "shortest": min(round(size * 0.9), longest), "longest": max(longest, 8), "pictures": pictures,
                       "told": said, **({"angle": angle} if angle else {}), **({"note": notes[e.slot]} if notes else {})})
    return places, pictures


def _echoes(issue, unit, found):
    """The Copy Editor, once: the new words of this spread read against the rest of the magazine. {slot: reason}"""
    texts = []
    for other in issue.units.order_by("first_page"):
        mine = other.pk == unit.pk
        for slot, text in (found.items() if mine else (other.content.get("texts") or {}).items()):
            if text and not slot.startswith(("caption_", "running", "folio")):
                article = f"{other.pk}:{re.sub(r'_[0-9]+$', '', slot)}"       # body and body_2 read as one piece
                texts.append((f"{'new:' if mine else ''}{other.pk}:{slot}", article, slot.replace("_", " "), str(text)))
    owned = " ".join([issue.title, *facts(issue.edits)])
    sent = copy_editor.echoes(texts, owned, issue.language)
    return {k.rsplit(":", 1)[1]: why for k, why in sent.items() if k.startswith("new:")}


def write(issue, unit):
    """The Writer, for this spread alone: its places written again from what the owner told us in its chat, the
    photographs and the plan kept in the magazine; the Copy Editor reads them once against the others and what it sends
    back is written once more. A magazine with one author has its author and its reader for it. Charged to the owner, a few times per spread. Returns (units that look different, how many
    texts were written)."""
    from apps.analysis import writer
    from apps.jobs.models import Job
    from apps.library.models import Photo

    from . import author
    content = Content.model_validate(unit.content)
    # its own messages; without any, those for the whole magazine (beside its own, the Writer has these from writer._context)
    said = facts(issue.edits, content.role) or facts(issue.edits, WHOLE)
    if content.role in FIXED_ROLES:
        raise EditError("These pages are ours.")
    if not said:
        raise EditError("Tell us something about these pages first.")
    if not rewrites_left(issue, content.role):
        raise EditError(f"These pages were written again {REWRITES} times already: you can still change any text by clicking it.")
    if issue.jobs.filter(status__in=[Job.QUEUED, Job.RUNNING]).exists():
        raise EditError("Your magazine is being made: try again in a moment.")
    places, pictures = _places(issue, unit, content, said)
    if not places:
        raise EditError("There are no words of ours on these pages to write again: the ones there are your own.")
    others = [t for u in issue.units.exclude(pk=unit.pk) for t in (u.content.get("texts") or {}).values() if t]
    try:
        with writer.budget.charged_to("Owner"):            # asked by the owner, from the spread's chat
            if author.writes(issue):
                found = author.anew(issue, unit, places, list(Photo.objects.filter(pk__in=[p.asset_id for p in content.photos.values()])))
            else:
                found = writer.write_story(issue, places, pictures, others)
                notes = _echoes(issue, unit, found) if found else {}
                # one round, as the desk does, with what the Proofreader finds neither in the photographs nor told
                found = writer.mended(issue, places, found, lambda why: writer.write_story(
                    issue, _places(issue, unit, content, said, why)[0], pictures, others), notes,
                    elsewhere(issue, unit), [p["asset_id"] for p in (unit.content.get("photos") or {}).values() if p.get("asset_id")])
    except (writer.budget.BudgetExhausted, writer.ProviderError) as exc:
        raise EditError("We couldn't write the words just now.") from exc
    with transaction.atomic():
        issue = lock_issue(issue)
        unit = Unit.objects.select_for_update().get(pk=unit.pk)
        content = Content.model_validate(unit.content)
        open_ = {e.slot for e in ours(content)}
        done = 0
        for slot, text in found.items():
            if slot not in open_:
                continue                                    # the owner wrote it in between: theirs stays
            content.texts[slot] = shortened(issue, unit, slot, text) or text      # the blind text stays aside: the size of the place
            content.bare = [s for s in content.bare if s != slot]
            binding.record(content, slot, "ours", facts=[f"told:{content.role}"])
            done += 1
        if not done:
            raise EditError("We couldn't write the words just now.")
        unit.content = content.model_dump(mode="json")
        unit.save(update_fields=["content"])
        counted = dict((issue.edits or {}).get("told_writes") or {})
        counted[content.role] = counted.get(content.role, 0) + 1
        issue.edits = {**(issue.edits or {}), "told_writes": counted}
        issue.save(update_fields=["edits"])
        changed = refresh(issue)
        snapshot(issue, f"We wrote {'page' if unit.span == 1 else 'pages'} {unit.label} with what you told us")
        return [*changed, unit], done
