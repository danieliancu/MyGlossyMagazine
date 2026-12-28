"""Editorial content binding: each text knows what it was written from, and a change of photographs marks exactly the
words that may no longer match them (v1.2, phase 1). No AI is asked for any of it."""
import pytest

from apps.analysis import writer
from apps.layouts.schema import Content
from apps.library.models import Photo
from apps.magazines import binding, services
from apps.magazines.models import Issue

from .test_texts import made

pytestmark = pytest.mark.django_db


def contents(issue):
    return [(u, Content.model_validate(u.content)) for u in issue.units.order_by("first_page")]


def written(issue, least=1):
    """The inside units with words we wrote and at least `least` photographs."""
    return [(u, c) for u, c in contents(issue) if c.role not in ("cover", "back") and len(c.photos) >= least
            and any(s.origin == "ours" and binding.kind(slot) in ("headline", "article") for slot, s in c.sources.items())]


def reviewed(unit):
    unit.refresh_from_db()
    return binding.to_review(Content.model_validate(unit.content))


def no_writing(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("no words are to be written for this")
    monkeypatch.setattr(writer, "write_story", refuse)
    monkeypatch.setattr(writer, "rewrite", refuse)


@pytest.fixture
def wedding(client, db):
    return made(client, story="1", look="wedding", about="Ana and Mihai, married at the old mill")


def test_every_place_has_one_meaning_for_every_collection_and_a_title_belongs_to_its_words():
    assert [binding.kind(s) for s in ("tip_title_2", "tip", "caption_hero", "body_2", "headline", "teaser_one_note", "teaser_two")] == [
        "side_story_title", "side_story", "caption", "article", "headline", "cover_line_note", "cover_line"]
    assert binding.partner("tip_title_2") == "tip_2" and binding.partner("tip") == "tip_title"
    assert binding.partner("teaser_one") == "teaser_one_note" and binding.partner("teaser_one_note") == "teaser_one"
    assert binding.partner("headline") is None
    assert binding.fingerprint(["b", "a"]) == binding.fingerprint(["a", "b", "a"]) != binding.fingerprint(["a"])


def test_our_story_knows_the_photos_and_the_facts_it_was_written_from(wedding):
    unit, content = written(wedding)[0]
    ours = [s for s in content.sources.values() if s.origin == "ours"]
    spread = {p.asset_id for p in content.photos.values()}
    # every text from all the photographs of the spread, an article's columns each from its own, together all of them
    columns = [s for slot, s in content.sources.items() if s.origin == "ours" and slot.startswith("body")]
    assert ours and all(s.scope == "spread" and set(s.photos) <= spread for s in ours)
    assert all(set(s.photos) == spread for slot, s in content.sources.items() if s.origin == "ours" and not slot.startswith("body"))
    assert not columns or set().union(*(s.photos for s in columns)) == spread
    assert all("brief:about" in s.facts for s in ours) and not any(s.inferred for s in ours)
    cover = next(c for _, c in contents(wedding) if c.role == "cover")
    assert all(s.scope in ("issue", "independent") for s in cover.sources.values())      # the cover speaks for the whole magazine


def test_photos_changing_places_on_one_spread_change_no_words_and_captions_follow_their_photo(wedding, monkeypatch):
    no_writing(monkeypatch)
    unit, content = written(wedding, least=2)[0]
    (a, first), (b, second) = list(content.photos.items())[:2]
    before = dict(content.texts)
    services.replace_photo(wedding, unit, a, Photo.objects.get(pk=second.asset_id))
    unit.refresh_from_db()
    after = Content.model_validate(unit.content)
    assert after.photos[a].asset_id == second.asset_id and after.photos[b].asset_id == first.asset_id
    assert not reviewed(unit) and {s: t for s, t in after.texts.items() if not s.startswith("caption_")} == {
        s: t for s, t in before.items() if not s.startswith("caption_")}
    for slot in (a, b):
        if f"caption_{slot}" in after.sources:
            assert after.sources[f"caption_{slot}"].photos == [after.photos[slot].asset_id]


def test_a_photo_moved_to_another_spread_marks_the_words_of_both_and_only_those(wedding, monkeypatch):
    no_writing(monkeypatch)
    (one, first), (two, second) = written(wedding)[:2]
    others = [u for u, _ in written(wedding)[2:]]
    slot, theirs = next(iter(second.photos.items()))
    services.replace_photo(wedding, one, next(iter(first.photos)), Photo.objects.get(pk=theirs.asset_id))
    marked = {**reviewed(one), **{f"2:{s}": r for s, r in reviewed(two).items()}}
    assert reviewed(one) and reviewed(two) and set(marked.values()) == {"photo_gone"}
    kinds = {binding.kind(s) for s in reviewed(one)} | {binding.kind(s) for s in reviewed(two)}
    assert kinds & {"headline", "article"}
    assert not any(reviewed(u) for u in others)               # the rest of the magazine is left alone
    unit_text = Content.model_validate(Issue.objects.get(pk=wedding.pk).units.get(pk=one.pk).content).texts
    assert all(unit_text[s] for s in reviewed(one))          # marked, never removed or rewritten


def test_a_title_and_the_words_it_names_are_reviewed_together(wedding, monkeypatch):
    no_writing(monkeypatch)
    for unit, content in contents(wedding):
        if content.texts.get("tip") and content.texts.get("tip_title") and content.photos:
            content.sources["tip_title"].photos = []         # a title of no photograph of its own: it goes with its words
            gone = next(iter(content.photos))
            content.photos.pop(gone)
            binding.recheck(content, services.registry.get_template(content.template_id))
            assert content.sources["tip"].status == content.sources["tip_title"].status == "review"
            binding.keep(content, "tip")
            assert content.sources["tip"].status == content.sources["tip_title"].status == "confirmed"
            return
    pytest.skip("no page of this magazine has a side story")


def test_keep_it_holds_until_the_photos_change_again_and_a_crop_never_asks(client, wedding, monkeypatch):
    no_writing(monkeypatch)
    (one, first), (two, second) = written(wedding)[:2]
    services.replace_photo(wedding, one, next(iter(first.photos)), Photo.objects.get(pk=next(iter(second.photos.values())).asset_id))
    slot = next(iter(reviewed(one)))
    page = client.get(f"/magazine/{wedding.pk}/").content.decode()
    assert 'data-review="photo_gone"' in page and ">Keep it</button>" in page and "no longer on this page" in page
    assert client.post(f"/magazine/{wedding.pk}/keep/{one.pk}/", {"slot": slot}).status_code == 200
    assert slot not in reviewed(one) and Content.model_validate(one.content).sources[slot].status == "confirmed"
    hero = next(iter(Content.model_validate(one.content).photos))
    services.set_crop(wedding, one, hero, 0.3, 0.6, 1.4, 90, True)           # moved, enlarged, turned: the words stay kept
    assert slot not in reviewed(one)
    other = next(u for u, c in written(wedding) if u.pk not in (one.pk,))
    photo = Content.model_validate(other.content).photos
    services.replace_photo(wedding, one, hero, Photo.objects.get(pk=next(iter(photo.values())).asset_id))
    assert slot in reviewed(one)                              # its photos changed again: asked again
    assert client.post(f"/magazine/{wedding.pk}/keep/{one.pk}/", {"slot": "masthead"}).status_code == 422


def test_the_owners_words_are_never_changed_only_marked_and_undo_brings_all_back(client, wedding, monkeypatch):
    no_writing(monkeypatch)
    (one, first), (two, second) = written(wedding)[:2]
    slot = next(s for s, t in first.sources.items() if t.origin == "ours" and binding.kind(s) in ("headline", "article"))
    client.post(f"/magazine/{wedding.pk}/text/{one.pk}/", {"slot": slot, "value": "Our own words for this page"})
    one.refresh_from_db()
    assert Content.model_validate(one.content).sources[slot].origin == "theirs_on_ours"
    assert any(e.get("on_ours") for e in Issue.objects.get(pk=wedding.pk).edits["texts"] if e["slot"] == slot)
    services.replace_photo(wedding, one, next(iter(first.photos)), Photo.objects.get(pk=next(iter(second.photos.values())).asset_id))
    one.refresh_from_db()
    assert slot in reviewed(one) and Content.model_validate(one.content).texts[slot] == "Our own words for this page"
    client.post(f"/magazine/{wedding.pk}/undo/")
    one = Issue.objects.get(pk=wedding.pk).units.get(first_page=one.first_page)
    assert slot not in reviewed(one)


def test_a_magazine_from_before_gets_its_sources_as_a_starting_point_never_as_a_check(wedding):
    for unit in wedding.units.all():
        unit.content = {k: v for k, v in unit.content.items() if k != "sources"}
        unit.save(update_fields=["content"])
    services.refresh(wedding)
    for unit, content in contents(wedding):
        texts = {s for s, t in content.texts.items() if t} - services.AUTOMATIC
        tracked = set(content.sources)
        assert tracked <= texts and all(s.inferred and s.status == "valid" for s in content.sources.values())
        assert all(content.sources[s].origin == "theirs" for s in content.edited if s in tracked and not s.startswith("caption_")
                   and content.role != "cover")


def test_the_rewrite_editor_writes_our_words_again_for_the_new_photo_never_the_owners_and_undo_brings_them_back(client, wedding):
    (one, first), (two, second) = written(wedding)[:2]
    ours = [s for s, t in first.sources.items() if t.origin == "ours" and binding.kind(s) in ("headline", "article")]
    theirs, kept = ours[0], ours[1:]
    client.post(f"/magazine/{wedding.pk}/text/{one.pk}/", {"slot": theirs, "value": "Our own words for this page"})
    one.refresh_from_db()
    gone = first.photos[next(iter(first.photos))].asset_id
    services.replace_photo(wedding, one, next(iter(first.photos)), Photo.objects.get(pk=next(iter(second.photos.values())).asset_id))
    flagged = reviewed(one)
    from_it = [s for s in kept if gone in first.sources[s].photos]      # a column written from other photographs stays valid
    assert theirs in flagged and set(from_it) <= set(flagged)
    before = Content.model_validate(one.content).texts
    page = client.get(f"/magazine/{wedding.pk}/").content.decode()
    assert "data-ours" in page and f"/renew/{one.pk}/" in page
    reply = client.post(f"/magazine/{wedding.pk}/renew/{one.pk}/")
    assert reply.status_code == 200 and reply["X-Note"].startswith("We updated ") and reply["X-Note"].isascii()
    one.refresh_from_db()
    after = Content.model_validate(one.content)
    assert after.texts[theirs] == "Our own words for this page" and theirs in reviewed(one)      # theirs: marked, never rewritten
    assert all(after.texts[s] != before[s] and after.sources[s].status == "valid" and after.sources[s].origin == "ours" for s in from_it)
    assert client.post(f"/magazine/{wedding.pk}/renew/{one.pk}/").status_code == 204             # nothing more of ours to do
    client.post(f"/magazine/{wedding.pk}/undo/")
    one = Issue.objects.get(pk=wedding.pk).units.get(first_page=one.first_page)
    assert all(Content.model_validate(one.content).texts[s] == before[s] for s in kept)
