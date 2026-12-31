"""The texts we write: four optional pillars, a voice, sources kept apart, and failure without a word to the customer."""
import json
import re
import pytest

from apps.analysis import writer
from apps.analysis.providers import ProviderError, SimulatedProvider
from apps.magazines import brief
from apps.magazines.models import Issue

from .conftest import work
from .test_acceptance import send, start, tiny, without_ai  # noqa: F401  (a fixture)


def capture(monkeypatch):
    """Every request to the writer: (system, data)."""
    asked, real = [], SimulatedProvider.complete

    def complete(self, system, text, schema, *a, **k):
        if schema.__name__ in ("Story", "Rewrite"):
            asked.append((system, json.loads(text)))
        return real(self, system, text, schema, *a, **k)
    monkeypatch.setattr(SimulatedProvider, "complete", complete)
    return asked


def made(client, count=14, captions=None, **more):
    pk = start(client, **more)
    for i in range(count):
        send(client, pk, tiny(i), f"p{i:02d}.jpg", **({"text": captions[i]} if captions and i in captions else {}))
    client.post(f"/magazine/{pk}/build/")
    (job,) = work()
    assert job.status == "done", job.error
    return Issue.objects.get(pk=pk)


def test_without_any_answer_the_story_is_written_from_the_photos(client, db, monkeypatch):
    asked = capture(monkeypatch)
    issue = made(client, story="1")
    assert issue.brief == {} and issue.voice == "editorial" and asked
    for system, data in asked:
        assert "owner" not in data and "Tone: editorial" in system
    assert any(t for u in issue.units.all() for t in u.content["texts"].values())
    assert not issue.notes and not issue.problem


def test_travel_with_one_caption_keeps_the_sources_apart(client, db, monkeypatch):
    asked = capture(monkeypatch)
    issue = made(client, story="1", look="travel", about="Our first family holiday in Mamaia", captions={2: "Coffee on the first cold morning"})
    datas = [d for _, d in asked]
    assert all(d["owner"] == {"about": "Our first family holiday in Mamaia"} and d["steer"] == {"category": "Travel"} for d in datas)
    pictures = [p for d in datas for place in d["places"] for p in place["pictures"]] + [p for d in datas for p in d.get("all_pictures", [])]
    told = [p for p in pictures if "owner_says" in p]
    assert told and all(p["owner_says"] == "Coffee on the first cold morning" for p in told)
    assert all(set(p) <= {"owner_says", "seen", "details"} for p in pictures)
    assert any(p.get("details") == ["a raised hand"] for p in pictures)
    assert issue.look == "travel"


def test_a_style_is_not_a_category():
    assert brief.category("travel") == "Travel" and brief.category("wedding") == "Wedding"
    assert brief.category("vintage") == "" and brief.category("") == ""


def test_the_examples_follow_the_category_without_a_model():
    travel = {q["id"]: q["more"] for q in brief.questions("travel")}
    wedding = {q["id"]: q["more"] for q in brief.questions("wedding")}
    plain = {q["id"]: q["more"] for q in brief.questions("vintage")}
    assert travel["about"] == "Our first family holiday in Mamaia"
    assert wedding["happened"] == "It rained, so we moved the first dance into the barn"
    assert plain == {q["id"]: q["more"] for q in brief.QUESTIONS}


def test_without_an_analysis_the_story_is_still_written(client, db, monkeypatch):
    real = SimulatedProvider.complete

    def no_eyes(self, system, text, schema, *a, **k):
        if schema.__name__ == "PhotoReport":
            raise ProviderError("down", billed=False)
        return real(self, system, text, schema, *a, **k)
    monkeypatch.setattr(SimulatedProvider, "complete", no_eyes)
    issue = made(client, story="1")
    assert issue.units.exists() and not issue.problem


def test_each_voice_reaches_the_writer_and_changes_the_texts_key(client, db, monkeypatch):
    asked = capture(monkeypatch)
    for voice in ("editorial", "warm"):
        asked.clear()
        issue = made(client, story="1", voice=voice)
        assert issue.voice == voice and asked
        assert all(f"Tone: {voice}" in system for system, _ in asked)
    keys = [set(Issue.objects.get(pk=pk).copy) for pk in Issue.objects.values_list("pk", flat=True)]
    stories = [{k for k in ks if not k.startswith("caption:")} for ks in keys]
    assert not stories[0] & stories[1]


def test_every_role_has_its_instruction_and_a_photo_page_has_no_text(client, db, monkeypatch):
    asked = capture(monkeypatch)
    issue = made(client, story="1")
    kinds = {place["kind"].split(",")[0] for _, d in asked for place in d["places"]}
    for role in ("a headline", "a caption", "a body paragraph", "the letter"):
        assert role in writer.ROLES
    assert any("headline" in k for k in kinds) and any("body" in k for k in kinds)
    for unit in issue.units.all():
        if not unit.content.get("placeholder") and not unit.content.get("texts"):
            assert unit.content["texts"] == {}           # a full-page photo without a box stays without words


def test_a_story_that_could_not_be_written_at_all_is_told_once_at_the_bottom(client, db, monkeypatch):
    from apps.magazines import story

    real = SimulatedProvider.complete

    def mute(self, system, text, schema, *a, **k):
        if schema.__name__ == "Story":
            raise ProviderError("down", billed=False)
        return real(self, system, text, schema, *a, **k)
    monkeypatch.setattr(SimulatedProvider, "complete", mute)
    issue = made(client, story="1")
    assert issue.notes == [story.STOPPED] and not issue.problem and issue.units.exists()
    assert issue.writing_failures and "No answer" in issue.writing_failures[0]["reason"]
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert 'id="tell"' in page and 'class="toast"' in page and "couldn&#x27;t write your story just now" in page


def test_a_failure_inside_the_writer_does_not_stop_the_magazine(client, db, monkeypatch):
    from apps.magazines import story

    monkeypatch.setattr(story, "tell", lambda *a, **k: 1 / 0)
    issue = made(client, story="1")
    assert issue.units.exists() and not issue.problem and issue.writing_failures[0]["reason"].startswith("Writing stopped")
    assert issue.notes == [story.STOPPED]


def test_text_written_by_hand_is_kept_when_the_story_is_written_again(client, db):
    issue = made(client, story="1")
    unit = next(u for u in issue.units.all() if "headline" in u.content["texts"])
    client.post(f"/magazine/{issue.pk}/text/{unit.pk}/", {"slot": "headline", "value": "Ours, by hand"})
    client.post(f"/magazine/{issue.pk}/story/", {"asked": "1", "voice": "warm"})
    assert work()[0].status == "done"
    unit = Issue.objects.get(pk=issue.pk).units.get(first_page=unit.first_page)
    assert unit.content["texts"]["headline"] == "Ours, by hand"


def test_writing_again_does_not_look_at_the_photos_again(client, db):
    issue = made(client, story="1")
    looked = SimulatedProvider.calls.count("PhotoReport")
    client.post(f"/magazine/{issue.pk}/story/", {"asked": "1", "about": "Anna"})
    assert work()[0].status == "done"
    assert SimulatedProvider.calls.count("PhotoReport") == looked and SimulatedProvider.calls.count("Story") > 1


def test_answers_from_before_the_pillars_are_read_as_pillars(client, db, monkeypatch):
    old = {"occasion": "A trip: Iceland", "people": "Family", "where_and_when": "June 2025", "must_tell": "The ferry was late", "mood": "Funny"}
    assert brief.pillars(old) == {"about": "A trip: Iceland; Family", "happened": "The ferry was late", "details": "June 2025"}
    asked = capture(monkeypatch)
    issue = made(client)
    Issue.objects.filter(pk=issue.pk).update(brief=old)
    assert Issue.objects.get(pk=issue.pk).voice == "editorial"           # an old magazine: Editorial, nothing written again by itself
    assert not asked
    client.post(f"/magazine/{issue.pk}/story/")
    assert work()[0].status == "done"
    assert asked and all(d["owner"]["happened"] == "The ferry was late" for _, d in asked)
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert 'name="happened"' not in page                    # read, never asked again: the facts are told in each spread's chat


def test_the_details_never_hold_up_the_magazine(client, db):
    pk = start(client)
    for i in range(14):
        send(client, pk, tiny(i), f"p{i:02d}.jpg")
    page = client.get(f"/magazine/{pk}/make/").content.decode()
    assert "data-next" not in page and "data-skip" not in page and "Add a few details" not in page and 'name="voice" value="editorial" checked' in page
    bar = page[page.index('class="go making held"'):]
    assert bar.index('data-stage="edition"') < bar.index('data-stage="texts"') < bar.index('data-stage="cover"') < bar.index('id="go"')
    assert " AI" not in page
    assert client.post(f"/magazine/{pk}/make/", {"product": "standard", "story": "1", "voice": "warm"}).status_code == 302
    assert work()[0].status == "done"
    issue = Issue.objects.get(pk=pk)
    assert issue.story and issue.brief == {} and issue.voice == "warm"


def test_the_sample_label_is_in_english_and_the_bar_code_has_no_cross(client, db, without_ai):
    issue = without_ai
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert "Sample text. Won’t be printed." in page
    assert "Remove the bar code" not in page and "spot mark" not in page and 'id="barcode-on"' in page


def test_a_sentence_left_out_takes_the_one_leaning_on_it_along():
    text = "Steam rises from the pool. In the background two people wade. Beyond them, the ridge is bare. The water stays warm."
    assert writer.own_voice(text, []) == "Steam rises from the pool. The water stays warm."
    assert writer.own_voice("The scene is calm. The pier points north.", []) == "The pier points north."


def test_what_happened_is_told_once_in_the_whole_magazine():
    happened = "The summer Ioana learned to ride a bike behind her dad"
    assert writer.retells("That summer, Ioana learned to ride a bike behind her dad.", happened)
    assert not writer.retells("A bike leans on the wall.", happened)


def test_a_headline_in_title_case_comes_back_in_sentence_case():
    sources = "The summer Ioana learned to ride a bike; Bucharest and Brașov, 2025"
    assert writer.sentence_case("A Year Around the Table", sources) == "A year around the table"
    assert writer.sentence_case("Our Year, Held Together", sources) == "Our year, held together"
    assert writer.sentence_case("Ioana Rides Through Bucharest", sources) == "Ioana rides through Bucharest"
    assert writer.sentence_case("Summer in Bucharest", sources) == "Summer in Bucharest"


def test_the_voices_are_told_apart_in_the_prompt():
    prompts = {v: writer.write_prompt(v) for v in ("editorial", "warm")}
    assert "no jokes" in prompts["editorial"] and '"you"' in prompts["warm"] and "wry observation" not in writer.write_prompt("playful")     # a voice from before: Editorial
    assert all('"happened" is told once in the' in p and '"contrast"' in p for p in prompts.values())


def test_a_retold_story_is_left_out_of_later_texts(client, db, monkeypatch):
    from apps.analysis.schema import Story

    real = SimulatedProvider.complete

    def tell_twice(self, system, text, schema, *a, **k):
        if schema is Story:
            places = json.loads(text)["places"]
            reply = Story(texts=[{"number": p["number"], "text": ("The ferry was late again. " if "paragraph" in p["kind"] else "Ferry ")
                                  + "The light changes slowly as we pass and stay. " * 30} for p in places])
            SimulatedProvider.calls.append("Story")
            from apps.analysis.providers import Reply
            return Reply(reply.model_dump_json(), 1500, 300)
        return real(self, system, text, schema, *a, **k)
    monkeypatch.setattr(SimulatedProvider, "complete", tell_twice)
    issue = made(client, story="1", happened="The ferry was late again")
    told = sum(t.count("The ferry was late again") for u in issue.units.all() for t in u.content["texts"].values())
    assert told == 1


def test_too_few_different_photos_says_how_many_more_and_takes_them_there(client, db):
    from apps.magazines.views import _editions

    pk = start(client)
    issue = Issue.objects.get(pk=pk)
    fewest = min(row["fewest"] for row in _editions(issue, 0))
    for i in range(fewest - 1):
        send(client, pk, tiny(i), f"p{i:02d}.jpg")
    send(client, pk, tiny(0), "p00 - Copy.jpg")                       # the same picture again: kept once
    page = client.get(f"/magazine/{pk}/make/").content.decode()
    assert f"We have {fewest - 1} different photos" in page and "Add 1 more." in page and 'id="more-photos"' in page
    assert "a picture sent twice counts once" in page                   # in the black message as well
    assert send(client, pk, tiny(99), "new.jpg").status_code == 201
    page = client.get(f"/magazine/{pk}/make/").content.decode()
    assert 'id="more-photos"' not in page and 'name="product" value="standard" checked' in page


def cover(issue):
    from apps.layouts.schema import Content

    unit = next(u for u in issue.units.all() if u.content.get("role") == "cover")
    return unit, Content.model_validate(unit.content)


def test_every_cover_starts_with_its_look_lines_printed_and_none_of_them_false(client, db):
    from apps.magazines import looks

    _, content = cover(made(client, look="travel"))
    assert content.texts["headline"] == "The journey" and content.texts["subtitle"].startswith("The places")
    assert not ({"headline", "subtitle"} & {s for s in content.placeholder if not content.texts.get(s)})     # printed, not samples
    _, content = cover(made(client, look="wedding"))
    label = content.texts["issue_label"]
    assert label.startswith("Personal edition • ") and "{date}" not in label and "£" not in label
    words = json.dumps(looks.cover_words("wedding"))
    assert not any(false in words for false in ("£", "ISSUE 168", "UK", "Expert", "2027"))
    for slug in looks.looks():                              # every look has lines of its own for the large places
        assert {"headline", "subtitle"} <= set(looks.cover_words(slug)), slug


def test_a_magazine_in_another_language_has_its_cover_written_in_that_language(client, db, monkeypatch):
    """The look's cover lines are English: a magazine in Romanian has every line of its cover written by us as it is made,
    part of the magazine as composed (Undo has no step of its own for it), and its issue line says Ediție personală."""
    from apps.magazines import looks

    asked = []
    real = writer.write_story
    monkeypatch.setattr(writer, "write_story", lambda issue, places, *a, **k: asked.append([p["key"] for p in places]) or real(issue, places, *a, **k))
    issue = made(client, look="wedding", language="ro", story="1")
    _, content = cover(issue)
    english = looks.cover_words("wedding")
    assert any("headline" in keys for keys in asked)                     # the cover was asked for, in the magazine's language
    assert content.texts["headline"] != english["headline"] and "headline" in issue.edits["cover_lines"]
    assert content.texts["issue_label"].startswith("Ediție personală • ")
    assert [r.label for r in issue.revisions.all()] == ["Magazine composed"]
    assert issue.revisions.get().data["units"][0]["content"]["texts"]["headline"] == content.texts["headline"]

    asked.clear()
    english_issue = made(client, look="wedding", story="1")             # in English the look's own lines stay
    assert cover(english_issue)[1].texts["headline"] == english["headline"]
    assert not any("headline" in keys for keys in asked)


def test_a_cover_line_in_the_magazines_language_that_is_a_little_short_still_takes_the_place_of_the_english_one(client, db, monkeypatch):
    """Teo&Carlos: "The party" stayed in English on a Romanian cover because "Petrecerea" never took its room exactly."""
    from apps.magazines import looks
    monkeypatch.setattr(writer, "write_story", lambda issue, places, *a, **k: {p["key"]: "Da" for p in places})
    issue = made(client, look="wedding", language="ro", story="1")
    _, content = cover(issue)
    english = looks.cover_words("wedding")
    assert all(content.texts.get(s) == "Da" for s in issue.edits["cover_lines"]) and issue.edits["cover_lines"]
    assert not [s for s, t in english.items() if s.startswith("teaser") and content.texts.get(s) == t]


def test_a_cover_line_in_the_magazines_language_that_is_too_long_is_cut_never_left_in_english(client, db, monkeypatch):
    """Luxury's: "The big day" stayed on a Romanian cover because every line written was too long for its place."""
    from apps.magazines import looks
    monkeypatch.setattr(writer, "write_story", lambda issue, places, *a, **k: {
        p["key"]: "Ziua cea mare a Teodorei și a lui Carlos, cu toți cei dragi lângă ei până seara târziu" for p in places})
    issue = made(client, look="wedding", language="ro", story="1")
    _, content = cover(issue)
    english = looks.cover_words("wedding")
    assert content.texts["headline"] != english["headline"] and content.texts["headline"].startswith("Ziua cea mare")


def test_a_badge_states_a_fact_and_never_speaks_to_the_reader():
    assert "never advice" in writer.ROLES and "for you" in writer.ROLES and "one short sentence" in writer.ROLES


def test_write_my_cover_lines_changes_only_lines_that_take_their_room_and_undo_brings_them_back(client, db, monkeypatch):
    from apps.magazines import services, story

    issue = made(client, look="travel")
    unit, before = cover(issue)
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert 'id="cover-lines"' in page and "Write the cover lines</button>" in page.split('id="cover-panel"')[1]   # in the Cover panel
    chapter = issue.units.get(first_page=6)                 # a chapter the inside pages were written with
    chapter.content["texts"]["headline"] = "Our road north"
    chapter.save(update_fields=["content"])
    asked = []
    real = writer.write_story
    monkeypatch.setattr(writer, "write_story", lambda issue, places, *a, **k: asked.extend(places) or real(issue, places, *a, **k))
    reply = client.post(f"/magazine/{issue.pk}/cover-lines/{unit.pk}/")
    assert reply.status_code == 200
    issue.refresh_from_db()
    unit, after = cover(issue)
    written = issue.edits["cover_lines"]
    offered = {p["key"] for p in asked}                      # every line of the cover, its name and its number left alone
    assert {"headline", "subtitle", "teaser_one"} <= offered and not offered & {"masthead", "number", "issue_label"}
    assert all(p["kind"].startswith("cover") for p in asked)
    assert next(p for p in asked if p["key"] == "teaser_one")["inside"] == ["Our road north"]   # they announce what is inside
    assert written and all(after.texts[s] == t for s, t in written.items()) and set(written) <= offered
    assert ">Rewrite the cover lines</button>" in client.get(f"/magazine/{issue.pk}/").content.decode()
    client.post(f"/magazine/{issue.pk}/undo/")
    issue.refresh_from_db()
    unit, content = cover(issue)                             # undo draws the pages anew
    assert content.texts["headline"] == "The journey"

    # a line that would not take its room is not used, and the user is told
    monkeypatch.setattr(writer, "write_story", lambda issue, places, *a, **k: {p["key"]: "A line far too long " * 12 for p in places})
    reply = client.post(f"/magazine/{issue.pk}/cover-lines/{unit.pk}/")
    assert reply.status_code == 200 and reply["X-Note"] == services.KEPT_ALL
    assert cover(issue)[1].texts["headline"] == "The journey"

    # the lines the user wrote are never written over
    services.set_text(issue, unit, "headline", "Our own words")
    issue.refresh_from_db()
    assert "headline" not in services.cover_places(issue, cover(issue)[1])
    assert story.COVER_TRIES == 3


def test_the_wedding_cover_writes_every_line_but_its_name_number_and_date(client, db):
    from apps.layouts import registry
    from apps.magazines import looks, services

    issue = made(client, look="wedding")
    _, content = cover(issue)
    assert content.template_id in looks.own_covers("wedding")         # whichever arrangement the photo took
    slots = registry.get_template(content.template_id).text_slots
    offered = set(services.cover_places(issue, content))
    assert "headline" in offered and offered == slots - services.AUTOMATIC - services.NOT_WRITTEN_ON_COVER


def test_a_cover_line_that_sizes_itself_may_be_shorter_or_longer_while_it_keeps_the_cover_in_shape(client, db, monkeypatch):
    """The Wedding headline is set as large as its words allow: a line of another length is used while it fits the room the
    design gave it and stays large; one far too long is still refused."""
    from apps.magazines import services

    issue = made(client, look="wedding")
    unit, _ = cover(issue)
    for line in ("I said yes", "Yes forever"):
        monkeypatch.setattr(writer, "write_story", lambda issue, places, *a, line=line, **k: {"headline": line})   # the large line only
        reply = client.post(f"/magazine/{issue.pk}/cover-lines/{unit.pk}/")
        issue.refresh_from_db()
        assert reply.status_code == 200 and reply.get("X-Note") != services.KEPT_ALL and cover(issue)[1].texts["headline"] == line
    monkeypatch.setattr(writer, "write_story", lambda issue, places, *a, **k: {"headline": "Two hearts and one forever " * 3})
    reply = client.post(f"/magazine/{issue.pk}/cover-lines/{unit.pk}/")
    issue.refresh_from_db()
    assert reply["X-Note"] == services.KEPT_ALL and cover(issue)[1].texts["headline"] == "Yes forever"


def test_on_a_cover_a_removed_line_keeps_its_room_and_a_rule_goes_with_the_group_beneath_it(client, db):
    from apps.magazines import services

    def places(issue):
        unit, _ = cover(issue)
        return unit, {e["id"]: e["frame_mm"] for e in unit.instance["elements"]}

    issue = made(client, look="wedding")
    unit, content = cover(issue)
    services.set_arrangement(issue, unit, "wedding_cover_centred")   # from the one with a single title:
    unit, _ = cover(issue)
    services.set_arrangement(issue, unit, "wedding_cover")    # the Wedding cover as in the example, with its rules,
    unit, content = cover(issue)                                               # its small lines brought by the look, never bare
    assert {"teaser_one", "teaser_three_note"} <= set(content.texts)
    unit, content = cover(issue)
    assert content.template_id == "wedding_cover"
    unit, before = places(issue)
    assert "rule_left" in before
    services.set_text(issue, unit, "headline", "")
    unit, after = places(issue)
    assert "headline" not in after and all(after[k] == before[k] for k in after)       # nothing below the title moved
    services.set_text(issue, unit, "teaser_three", "")
    unit, after = places(issue)
    assert "rule_left" in after                                     # its note is still there: the rule stays
    services.set_text(issue, unit, "teaser_three_note", "")
    unit, after = places(issue)
    assert "rule_left" not in after and after["teaser_four"] == before["teaser_four"]   # the group is gone, and its rule


def test_a_magazine_left_before_it_was_made_goes_back_to_make_it_yours_with_what_was_told(client, db):
    from apps.magazines.models import Issue

    pk = start(client)
    Issue.objects.filter(pk=pk).update(brief={"about": "Our week by the sea"}, problem="These photos do not make a magazine yet.")
    reply = client.get(f"/magazine/{pk}/")
    assert reply.status_code == 302 and reply["Location"] == f"/magazine/{pk}/make/"      # never built straight from here
    page = client.get(reply["Location"]).content.decode()
    assert "These photos do not make a magazine yet." in page and Issue.objects.get(pk=pk).brief == {"about": "Our week by the sea"}


def test_the_wedding_cover_arrangement_is_chosen_in_the_editor_and_kept(client, db):
    """Edit > Cover layout: the same photo and words placed otherwise; kept when the magazine is made again, undone by Undo."""
    issue = made(client, look="wedding")
    unit, content = cover(issue)
    first = content.template_id
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert all(name in page for name in ("Cover layout", "Cover colours", "As in the example", "Lines on the right", "Title at the bottom",
                                         "Title under the name", "One title, centred"))
    url = f"/magazine/{issue.pk}/arrangement/{unit.pk}/"
    assert client.post(url, {"arrangement": "starter_classic_cover_white"}).status_code == 422
    other = next(t for t in ("wedding_cover_low", "wedding_cover_right") if t != first)
    assert client.post(url, {"arrangement": other}).status_code == 200
    assert cover(issue)[1].template_id == other and cover(issue)[1].texts.items() >= content.texts.items()   # the same words, and more places
    client.post(f"/magazine/{issue.pk}/build/")
    work()
    assert cover(issue)[1].template_id == other                     # made again: the choice stays
    client.post(f"/magazine/{issue.pk}/undo/")
    client.post(f"/magazine/{issue.pk}/undo/")
    assert cover(issue)[1].template_id == first


def test_edit_cover_shows_each_colour_and_layout_as_a_small_picture_of_this_cover(client, db):
    """Cover: every colour choice and every layout is a small picture of the customer's own cover, never of another."""
    issue = made(client, look="wedding")
    unit, content = cover(issue)
    side = client.get(f"/magazine/{issue.pk}/").content.decode().split('id="cover-panel"')[1].split("</aside>")[0]
    pictures = re.findall(r'<img src="([^"?]+)\?v=', side)
    assert len(pictures) == side.count('type="radio"') - side.count('name="cover-view"') and len(pictures) >= 8
    for address in (pictures[0], pictures[-1]):
        reply = client.get(address)
        assert reply.status_code == 200 and reply["Content-Type"] == "image/jpeg" and b"".join(reply).startswith(b"\xff\xd8")
    base = f"/magazine/{issue.pk}/cover-choice/{unit.pk}"
    assert client.get(f"{base}/layout/starter_classic_cover_white.jpg").status_code == 404     # not one of this look's covers
    assert client.get(f"{base}/colours/purple.jpg").status_code == 404
    assert client.get(f"{base}/shape/auto.jpg").status_code == 404


def test_a_wedding_with_too_few_photos_for_its_own_pages_is_not_made(client, db):
    """Wedding is made of its own pages: 12 of them take 10 photos, its own back page included, so 7 are asked to be more before anything is made."""
    issue = Issue.objects.get(pk=start(client, look="wedding", title="Ana & Tom"))
    for i in range(7):
        send(client, issue.pk, tiny(seed=i))
    page = client.get(f"/magazine/{issue.pk}/make/").content.decode()
    assert "Available from 10 photos" in page
    reply = client.post(f"/magazine/{issue.pk}/make/", {"product": "standard"})
    assert reply.status_code == 302 and reply["Location"].endswith("/make/") and not issue.jobs.exists()


def test_a_finished_magazine_says_it_is_opening_never_that_it_was_not_finished(client, db):
    """The last answer of the progress page opens the magazine; while it loads, the page says it is ready."""
    issue = made(client, look="wedding")
    job = issue.jobs.filter(kind="build").latest("created_at")
    reply = client.get(f"/job/{job.pk}/", HTTP_HX_REQUEST="true")
    shown = reply.content.decode()
    assert reply["X-Ready"].endswith("?cover=1") and "is ready" in shown and "Opening it" in shown
    assert "not finished" not in shown and "Choose again" not in shown


@pytest.mark.parametrize("look", ["wedding", "travel"])
def test_every_place_of_the_layout_a_page_ends_with_has_words_once_it_is_made(client, db, look, monkeypatch):
    """A page may change its layout after its words were set (the clearest of several, the calmest cover): the words are
    set again for the layout it ends with, so no place of it is left without blind text, which the story is written into."""
    from apps.layouts import registry
    from apps.layouts.schema import Content
    from apps.magazines import composer, looks, services
    from apps.magazines.placeholder import Filler

    monkeypatch.setattr(composer, "clearest", lambda group, *rest: group[-1].id)     # it ends with another layout than the first
    issue = made(client, look=look)
    filler = Filler(looks.cover_words(look))
    for unit in issue.units.all():
        content = Content.model_validate(unit.content)
        setting = services.setting_for(issue, [(unit.first_page, content)])
        assert not composer.bare_places(registry.get_template(content.template_id), content, setting, filler), content.template_id

def test_a_caption_on_the_contents_belongs_to_the_photo_shown_under_its_number(client, db):
    """Under the big numbers of the contents stand the chapters' own photographs, not those kept in its content: leaving a
    caption empty there empties the caption of the photograph that is shown, and the page shows none."""
    issue = made(client, 30, look="wedding")
    client.post(f"/magazine/{issue.pk}/captions/", {"captions": "1"})
    issue.refresh_from_db()
    unit = issue.units.get(content__role="letter")
    shown = {e["slot"]: e["asset_id"] for e in unit.instance["elements"] if e["type"] == "image"}
    kept = {s: p["asset_id"] for s, p in unit.content["photos"].items()}
    slot = next((s for s in kept if shown.get(s) != kept[s]), None)
    assert slot, "a photograph under a number is a chapter's own"
    assert client.post(f"/magazine/{issue.pk}/text/{unit.pk}/", {"slot": f"caption_{slot}", "value": ""}).status_code == 200
    issue.refresh_from_db()
    unit.refresh_from_db()
    assert issue.edits["photos"][shown[slot]]["caption"] == "" and kept[slot] not in issue.edits["photos"]
    assert not any(e["type"] == "text" and e["slot"] == f"caption_{slot}" and e["text"] for e in unit.instance["elements"])



def test_a_spread_takes_another_of_the_looks_pages_in_the_editor_its_new_places_written_and_the_choice_kept(client, db, monkeypatch):
    """Page layout: the open spread in the look's other pages for as many photos, each a small picture of it; the words that
    fit stay, the places the new page gains are written for its photos, the choice stays when the magazine is made again,
    and Undo brings the earlier page back."""
    from apps.layouts import registry
    from apps.layouts.schema import Content
    from apps.magazines import services

    issue = made(client, look="wedding")
    units = list(issue.units.order_by("first_page"))
    offered = [u for u in units if services.layouts_for(issue, u)]
    unit = next((u for u in offered if any(c["value"].endswith("_keepsake") for c in services.layouts_for(issue, u))), offered[0])
    assert not services.layouts_for(issue, units[0])                          # the cover has its own arrangements
    content = Content.model_validate(unit.content)
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert 'id="layout-open"' in page and f'data-layouts="/magazine/{issue.pk}/layouts/{unit.pk}/"' in page
    listed = client.get(f"/magazine/{issue.pk}/layouts/{unit.pk}/").json()
    values = [c["value"] for c in listed["choices"]]
    now = registry.get_template(content.template_id)
    assert content.template_id.removesuffix("_v") in values and all(registry.get_template(v).photo_slots == now.photo_slots for v in values)
    reply = client.get(listed["choices"][-1]["img"])
    assert reply.status_code == 200 and b"".join(reply).startswith(b"\xff\xd8")
    url = f"/magazine/{issue.pk}/layout/{unit.pk}/"
    assert client.post(url, {"layout": "wedding_cover"}).status_code == 422
    asked = []
    monkeypatch.setattr("apps.magazines.views.enabled", lambda: True)
    monkeypatch.setattr(writer, "write_story", lambda issue, places, *a, **k: asked.append([p["key"] for p in places])
                        or {p["key"]: "Ana laughed when the music started." for p in places})
    get = registry.get_template
    wordy = lambda i: {e.slot for e in get(i).texts if e.capacity and not e.slot.startswith("caption")}
    now_id = content.template_id.removesuffix("_v")
    # one with more places than this one, so that some are written; and one with fewer, to go and come back
    other = max((v for v in values if v != now_id), key=lambda v: len(wordy(v) - wordy(now_id)))
    reply = client.post(url, {"layout": other})
    assert reply.status_code == 200
    unit.refresh_from_db()
    relaid = Content.model_validate(unit.content)
    # the lighter page is one the spread offers now, in its new layout (what it offers follows the words it holds), and
    # one that lacks some of its places, so that their words are put aside; the keepsake when it is one of them
    fewer = [c["value"] for c in services.layouts_for(issue, unit) if c["value"] != other and wordy(other) - wordy(c["value"])]
    lighter = next((v for v in fewer if v.endswith("_keepsake")), fewer[0] if fewer else None)
    assert relaid.template_id == other and sorted(p.asset_id for p in relaid.photos.values()) == sorted(p.asset_id for p in content.photos.values())
    assert not services.to_write(relaid)            # its new places were written before the page came back: nothing half made
    if lighter:
        written = dict(relaid.texts)
        assert client.post(url, {"layout": lighter}).status_code == 200
        calls = len(asked)                          # what the lighter page gained was written for it, once
        unit.refresh_from_db()
        aside = Content.model_validate(unit.content).stashed
        assert set(aside) and all(aside[s].text == written[s] for s in aside)       # the words of the places it lacks, kept
        assert client.post(url, {"layout": other}).status_code == 200
        unit.refresh_from_db()
        back = Content.model_validate(unit.content)
        assert all(back.texts.get(s) == written[s] for s in aside) and len(asked) == calls     # back, never written again
    client.post(f"/magazine/{issue.pk}/build/")
    work()
    assert Content.model_validate(issue.units.get(first_page=unit.first_page).content).template_id == other    # made again: it stays
    for _ in range(6):
        if Content.model_validate(issue.units.get(first_page=unit.first_page).content).template_id == content.template_id:
            break
        client.post(f"/magazine/{issue.pk}/undo/")
    assert Content.model_validate(issue.units.get(first_page=unit.first_page).content).template_id == content.template_id

def test_no_sample_words_of_a_look_or_a_layout_are_printed_in_a_magazine_in_another_language(client, db, monkeypatch):
    """Birthday, 30 December: "Make a wish" on the cover and "Among friends" inside were printed in a Romanian magazine."""
    from apps.layouts import registry
    from apps.magazines import looks, services

    monkeypatch.setattr(writer, "write_story", lambda *a, **k: {})      # nothing could be written
    for look in ("birthday", "wedding"):
        issue = made(client, 20, look=look, language="ro", story="1")
        lines = {t for t in looks.cover_words(look).values() if any(c.isalpha() for c in t) and "{date}" not in t}
        lines |= {e.default_text for u in issue.units.all() for e in registry.get_template(u.content["template_id"]).texts if e.default_text}
        units = list(issue.units.order_by("first_page"))
        assert not [t for u in units for t in u.content["texts"].values() if t in lines]
        # what could not be written has the general line of the magazine's language, true of any magazine, never the English one
        assert units[0].content["texts"]["headline"] == looks.cover_words(look, "ro")["headline"] == "De neuitat"
        services.without_placeholders(issue, units)
        printed = {e["text"].lower() for u in units for e in u.instance["elements"] if e["type"] == "text"}
        assert not printed & {" ".join(t.split()).lower() for t in lines} and not printed & {t.lower() for t in lines}


def test_a_cover_in_another_language_is_written_once_never_with_the_story_too(client, db, monkeypatch):
    asked, real = [], writer.write_story
    monkeypatch.setattr(writer, "write_story", lambda issue, places, *a, **k: asked.append(places) or real(issue, places, *a, **k))
    made(client, 20, look="birthday", language="ro", story="1")
    keys = {p["key"] for places in asked for p in places if p["kind"].startswith("cover")}
    assert "headline" in keys and all(k.startswith(("headline", "subtitle", "teaser")) for k in keys)       # cover_lines' own, by their places


def test_a_birthday_in_english_never_prints_the_title_of_the_example_page(client, db):
    issue = made(client, 20, look="birthday")
    assert not [u for u in issue.units.all() if u.content["texts"].get("headline") in ("Among friends", "A night to remember")]
