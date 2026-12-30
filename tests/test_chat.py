"""The chat of a spread: the only place, besides the words under the photographs, where the owner tells us facts. Optional,
answered by code, written with only when asked, a few times per spread, and kept when the magazine is made again."""
from apps.analysis import writer
from apps.layouts.schema import Content
from apps.magazines import brief, chat, services

from .conftest import work
from .test_acceptance import send, start, tiny, without_ai  # noqa: F401  (a fixture)
from .test_texts import capture, made


def spread(issue):
    """The first spread with words we wrote and a chat."""
    return next(u for u in issue.units.order_by("first_page")
                if chat.chats(u) and any(Content.model_validate(u.content).texts.get(e.slot) for e in chat.ours(Content.model_validate(u.content))))


def test_the_chat_keeps_what_is_told_answers_by_code_and_points_elsewhere_for_what_it_does_not_do(client, db):
    issue = made(client, look="wedding", story="1")
    unit = spread(issue)
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert 'id="told-open"' in page and f'data-chat="/magazine/{issue.pk}/told/{unit.pk}/"' in page and "data-written" in page
    cover = issue.units.get(first_page=1)
    assert f"/told/{cover.pk}/" not in page and client.get(f"/magazine/{issue.pk}/told/{cover.pk}/").status_code == 404
    url = f"/magazine/{issue.pk}/told/{unit.pk}/"
    shown = client.get(url).content.decode()
    assert "Who is here" in shown and "Write it with this" in shown
    reply = client.post(url, {"text": "Uncle Mihai played the violin until  two in the morning."}).content.decode()
    assert 'class="reply"' not in reply and "Uncle Mihai played the violin until two in the morning." in reply
    reply = client.post(url, {"text": "How much does the printed copy cost?"}).content.decode()
    assert "Get your Magazine" in reply and "How much" not in reply           # not a fact: not kept
    reply = client.post(url, {"text": "Ana and Mihai got married in Sibiu, this is for the whole magazine."}).content.decode()
    assert "For the whole magazine" in reply and "Noted for the whole magazine" in reply
    issue.refresh_from_db()
    role = Content.model_validate(unit.content).role
    assert brief.facts(issue.edits, role) == ["Uncle Mihai played the violin until two in the morning."]
    assert brief.facts(issue.edits, brief.WHOLE) and "Mihai" in brief.names(issue.edits)
    gone = issue.edits["told"][role][0]["id"]
    client.post(url, {"forget": gone})
    issue.refresh_from_db()
    assert not brief.facts(issue.edits, role) and brief.facts(issue.edits, brief.WHOLE)
    assert client.post(url, {"text": "   "}).status_code == 422


def test_write_it_with_this_writes_only_that_spread_from_what_was_told_three_times_at_most_and_undo_keeps_the_chat(client, db, monkeypatch):
    issue = made(client, look="wedding", story="1")
    unit = spread(issue)
    others = {u.pk: u.content["texts"] for u in issue.units.exclude(pk=unit.pk)}
    url = f"/magazine/{issue.pk}/told/{unit.pk}/"
    told = "The rain stopped just as Uncle Mihai began to play."
    client.post(url, {"text": told})
    asked = []
    monkeypatch.setattr("apps.magazines.views.enabled", lambda: True)
    monkeypatch.setattr(writer, "write_story", lambda issue, places, *a, **k: asked.append(places)
                        or {p["key"]: "Uncle Mihai played as the rain stopped." for p in places})
    reply = client.post(url + "write/")
    assert reply.status_code == 200 and "with what you told us" in reply["X-Note"]
    assert asked and all(p["told"] == [told] for p in asked[0])
    before = Content.model_validate(unit.content)
    for p in asked[0]:          # as long as the story first wrote it, not the whole room of the frame (a headline stays a headline)
        if not p["key"].startswith("body") and before.placeholder.get(p["key"]):
            assert p["longest"] <= round(len(before.placeholder[p["key"]]) * 1.1) + 1, p
    unit.refresh_from_db()
    content = Content.model_validate(unit.content)
    assert "Uncle Mihai played as the rain stopped." in content.texts.values()
    assert {u.pk: u.content["texts"] for u in issue.units.exclude(pk=unit.pk)} == others      # no other spread is touched
    client.post(url + "write/")
    client.post(url + "write/")
    refused = client.post(url + "write/")
    assert refused.status_code == 422 and "3 times" in refused.content.decode()
    client.post(f"/magazine/{issue.pk}/undo/")
    issue.refresh_from_db()
    assert brief.facts(issue.edits, content.role) == [told] and issue.edits["told_writes"][content.role] == 3


def test_what_is_told_for_the_whole_magazine_writes_any_spread(client, db, monkeypatch):
    issue = made(client, look="wedding", story="1")
    unit = spread(issue)
    other = next(u for u in issue.units.order_by("first_page") if u.pk != unit.pk and chat.chats(u) and chat.ours(Content.model_validate(u.content)))
    monkeypatch.setattr("apps.magazines.views.enabled", lambda: True)
    at = lambda u: f"/magazine/{issue.pk}/told/{u.pk}/"
    assert "disabled" in client.get(at(other)).content.decode()
    told = "In the whole magazine, call our dog Pufi."
    client.post(at(unit), {"text": told})
    page = client.get(at(other)).content.decode()
    assert "disabled" not in page and "Pufi" in page and "For the whole magazine" in page
    asked = []
    monkeypatch.setattr(writer, "write_story", lambda issue, places, *a, **k: asked.append(places) or {p["key"]: "Pufi came along." for p in places})
    assert client.post(at(other) + "write/").status_code == 200
    assert all(p["told"] == [told] for p in asked[0])


def test_what_was_told_goes_with_the_spreads_texts_when_the_story_is_written_and_stays_when_the_magazine_is_made_again(client, db, monkeypatch):
    issue = made(client, look="wedding", story="1")
    unit = spread(issue)
    role = Content.model_validate(unit.content).role
    client.post(f"/magazine/{issue.pk}/told/{unit.pk}/", {"text": "Grandma Rodica danced the first hora."})
    asked = capture(monkeypatch)
    client.post(f"/magazine/{issue.pk}/build/")
    work()
    issue.refresh_from_db()
    assert brief.facts(issue.edits, role) == ["Grandma Rodica danced the first hora."]
    places = [p for _, d in asked for p in d.get("places", [])]
    assert any(p.get("told") == ["Grandma Rodica danced the first hora."] for p in places)
    assert not any(p.get("told") for p in places if "Grandma" not in str(p.get("told")))


def test_the_layouts_offered_grow_with_what_was_told(client, db):
    issue = made(client, look="wedding", story="1")
    offered = [u for u in issue.units.order_by("first_page") if services.layouts_for(issue, u)]
    unit = next((u for u in offered if Content.model_validate(u.content).role not in services.FIXED_ROLES), None)
    if unit is None:
        return
    before = {c["value"] for c in services.layouts_for(issue, unit)}
    client.post(f"/magazine/{issue.pk}/told/{unit.pk}/", {"text": "x" * 500})
    client.post(f"/magazine/{issue.pk}/told/{unit.pk}/", {"text": "y" * 500})
    issue.refresh_from_db()
    after = {c["value"] for c in services.layouts_for(issue, unit)}
    assert before <= after


def test_the_writer_checks_names_against_what_was_told_and_trusts_it_first(db):
    assert '"told" beside a place' in writer.SOURCES and 'trust "told" first' in writer.SOURCES and "never copy the owner's sentence" in writer.SOURCES
    assert "şuviţe".translate(writer.COMMA_BELOW) == "șuvițe"


def test_no_pillars_are_asked_before_the_story_only_the_voice(client, db):
    pk = start(client, look="wedding")
    for i in range(14):
        send(client, pk, tiny(i), f"p{i:02d}.jpg")
    page = client.get(f"/magazine/{pk}/make/").content.decode()
    assert 'name="voice"' in page and 'name="happened"' not in page and 'name="voice" value="editorial" checked' in page
    client.post(f"/magazine/{pk}/build/")
    work()
    page = client.get(f"/magazine/{pk}/").content.decode()
    assert 'name="happened"' not in page


def test_a_spread_told_about_is_not_rewritten_on_its_own_and_the_list_reminds_of_the_others(client, db):
    issue = made(client, look="wedding", story="1")
    unit = spread(issue)
    client.post(f"/magazine/{issue.pk}/told/{unit.pk}/", {"text": "The cake came late."})
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert 'data-heard="1"' in page and "Write it again with what I told you" in page and "Check what I told you" in page


def test_names_place_and_date_is_the_one_field_still_asked_and_the_old_answers_stay(db):
    from django.http import QueryDict
    old = {"about": "Our week by the sea", "details": "Ana, 2025"}
    assert brief.kept(QueryDict("details=Ana%20and%20Mihai,%20Sibiu"), old) == {"about": "Our week by the sea", "details": "Ana and Mihai, Sibiu"}
    assert brief.kept(QueryDict("details="), old) == {"about": "Our week by the sea"}          # emptied: gone
    assert brief.kept(QueryDict("voice=warm"), old) == old                                     # not in the form: kept


def test_a_fact_that_names_money_or_a_photo_is_kept_only_a_question_about_them_is_answered_elsewhere(db):
    assert chat.answer("Tata a plătit lăutarii până dimineața.")[0] is None
    assert chat.answer("Mihai came late in order to surprise her.")[0] is None
    assert chat.answer("How much does the print cost?")[0] is False
    assert chat.answer("Cât costă livrarea?")[0] is False
    assert chat.answer("Ana danced everywhere.")[0] is None                 # not the whole magazine
    assert chat.answer("This is for the whole magazine: Ana and Mihai.")[0] == brief.WHOLE


def test_the_example_leafed_through_on_the_way_in_is_the_looks_own(client, db):
    """/new/?look=wedding shows Wedding's own example (looks/wedding/examples/), not the design's older one: its folder
    is named by the look one level up since every look has a folder of its own."""
    from apps.magazines.templatetags.examples import own_pages
    page = client.get("/new/?design=wedding&look=wedding").content.decode()
    assert "/example/wedding/02.jpg?look=wedding" in page
    assert own_pages("wedding", "wedding").startswith("/example/wedding/01.jpg?look=wedding")


def test_what_was_told_beside_photos_that_left_the_spread_is_marked_until_kept_or_taken_back(client, db):
    issue = made(client, look="wedding", story="1")
    unit = spread(issue)
    url = f"/magazine/{issue.pk}/told/{unit.pk}/"
    client.post(url, {"text": "Grandma cried at the vows."})
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert "data-stale" not in page
    issue.refresh_from_db()
    role = Content.model_validate(unit.content).role
    told = issue.edits["told"]
    told[role][0]["photos"] = ["gone-1", "gone-2"]              # as if the magazine were made again with other photos
    type(issue).objects.filter(pk=issue.pk).update(edits=issue.edits | {"told": told})
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert 'data-stale="1"' in page
    shown = client.get(url).content.decode()
    assert "The photos here changed since you told us this." in shown and 'data-keep="' in shown
    client.post(url, {"keep": told[role][0]["id"]})
    assert "data-stale" not in client.get(f"/magazine/{issue.pk}/").content.decode()
