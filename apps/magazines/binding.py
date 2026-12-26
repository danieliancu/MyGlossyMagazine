"""Editorial content binding: what each text of a page is (a headline, an article, a side story...) and what it was written
from, so that a change of photographs marks the words that may no longer fit them, and only those. No AI here: what is
known for certain is which photographs a text was written from and whether they are still on its spread.

A text's sources live in Content.sources (apps/layouts/schema.py, TextSource). They add to edited, said and placeholder,
which stay what they were."""
import hashlib
import re

from apps.layouts.schema import TextSource

from .composer import AUTOMATIC
OWN = {"masthead", "issue_label", "date_label", "number", "contents_title"}      # the magazine's own lines, not written from photos

# the meaning of a place, whatever a collection calls it or draws it as: a Wedding badge and a Travel box are both side stories
KINDS = (
    (r"tip_title(_\d+)?", "side_story_title"), (r"tip(_\d+)?", "side_story"),
    (r"caption_.+", "caption"), (r"body(_\d+)?", "article"), (r"standfirst(_\d+)?", "standfirst"),
    (r"headline(_\d+)?", "headline"), (r"quote(_\d+)?", "pull_quote"), (r"kicker(_\d+)?", "kicker"),
    (r"teaser_\w+_note", "cover_line_note"), (r"teaser_\w+", "cover_line"), (r"subtitle(_more)?", "cover_subtitle"),
    (r"glance(_title)?", "at_a_glance"), (r"line(_\d+)?", "line"),
)


def kind(slot):
    """What a place holds, as an editor would name it: the same for every collection."""
    return next((name for pattern, name in KINDS if re.fullmatch(pattern, slot)), "text")


def partner(slot):
    """The other half of an editorial group, whose meaning depends on this one: a side story's title and its words, a cover
    line and the note beneath it. None when the place stands alone."""
    if found := re.fullmatch(r"tip_title(_\d+)?", slot):
        return f"tip{found[1] or ''}"
    if found := re.fullmatch(r"tip(_\d+)?", slot):
        return f"tip_title{found[1] or ''}"
    if found := re.fullmatch(r"(teaser_\w+?)_note", slot):
        return found[1]
    if slot.startswith("teaser_"):
        return f"{slot}_note"
    return None


def fingerprint(photos):
    """The same for the same photographs in any order: crops, turns and moves inside a frame leave it alone."""
    return hashlib.sha256("|".join(sorted(set(photos))).encode()).hexdigest()[:16] if photos else ""


def on_spread(content):
    """The photographs of this page or spread, by asset id."""
    return [p.asset_id for p in content.photos.values()]


def record(content, slot, origin, scope="spread", photos=None, facts=()):
    """Note what the words now in `slot` come from. `photos` None: those of the spread. A cover's lines speak for the whole
    magazine, whatever photograph stands behind them."""
    photos = on_spread(content) if photos is None else list(photos)
    if content.role == "cover" and scope == "spread":
        scope = "issue"
    content.sources[slot] = TextSource(kind=kind(slot), scope=scope, photos=photos, facts=list(facts), origin=origin,
                                       seen=fingerprint(photos))


def edited_by_owner(content, slot):
    """What the owner wrote: theirs, or theirs over words we wrote for them, which is never again freely replaced."""
    before = content.sources.get(slot)
    origin = "theirs_on_ours" if before and before.origin in ("ours", "design", "theirs_on_ours") and content.texts.get(slot) else "theirs"
    record(content, slot, origin)


def _guessed(content, slot, own_words):
    """Sources for a text written before they were kept: a starting point from what the page already knows."""
    if slot in content.edited:
        origin, scope = "theirs", "spread"
    elif slot in content.said:
        origin, scope = "theirs", "photo"
    elif slot in OWN or content.role == "cover" or content.texts.get(slot) in own_words:
        origin, scope = "design", "independent"
    elif slot in content.placeholder:            # the story is written where blind text stood
        origin, scope = "ours", "spread"
    else:                                        # set when the page was made: its date, the contents, a chapter's name
        origin, scope = "derived", "issue"
    record(content, slot, origin, scope)
    content.sources[slot].inferred = True


def recheck(content, template, own_words=()):
    """Bring the sources of every text of this page up to date with its photographs. A text written from a photograph
    that has left the spread is to be reviewed; it comes back when that photograph does. A text the owner kept stays kept
    until its photographs change again. Captions and the words of a photograph follow their photograph on their own.
    Returns whether anything changed. `own_words`: the look's lines and the design's fixed words."""
    before = {s: t.model_dump() for s, t in content.sources.items()}
    slots = {e.slot for e in template.texts} - AUTOMATIC
    content.sources = {s: t for s, t in content.sources.items() if s in slots and content.texts.get(s)}
    here, current = set(on_spread(content)), fingerprint(on_spread(content))
    for slot in sorted(slots):
        if not content.texts.get(slot):
            continue
        if slot not in content.sources:
            _guessed(content, slot, set(own_words))
        source = content.sources[slot]
        if slot.startswith("caption_"):            # a caption belongs to its photograph wherever it goes
            placed = content.photos.get(slot.removeprefix("caption_"))
            source.scope, source.photos, source.status, source.reason = "photo", [placed.asset_id] if placed else [], "valid", ""
            continue
        if slot in content.said or source.scope in ("independent", "issue") or source.origin == "design":
            continue
        gone = [p for p in source.photos if p not in here]
        if source.status == "confirmed":
            if source.seen != current:
                source.status, source.reason = "review", "photo_gone"
        elif gone:
            source.status, source.reason = "review", "photo_gone"
        elif source.status == "review" and source.reason == "photo_gone":
            source.status, source.reason = "valid", ""
    for slot, source in content.sources.items():   # a title and the words it names are read together
        other = content.sources.get(partner(slot) or "")
        if source.status == "review" and other and other.status == "valid" and other.origin != "design":
            other.status, other.reason = "review", source.reason
    return before != {s: t.model_dump() for s, t in content.sources.items()}


def keep(content, slot):
    """The owner looked at it and keeps it as it is, for these photographs."""
    source = content.sources.get(slot)
    if source is None:
        return False
    source.status, source.reason, source.seen = "confirmed", "", fingerprint(on_spread(content))
    other = content.sources.get(partner(slot) or "")
    if other and other.status == "review":
        other.status, other.reason, other.seen = "confirmed", "", source.seen
    return True


def to_review(content):
    """{slot: reason} of the texts to look at again."""
    return {s: t.reason or "review" for s, t in content.sources.items() if t.status == "review"}
