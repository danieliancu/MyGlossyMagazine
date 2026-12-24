"""The texts we write: four optional pillars, a voice, sources kept apart, and failure without a word to the customer."""
import json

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
    for voice in ("editorial", "warm", "playful"):
        asked.clear()
        issue = made(client, story="1", voice=voice)
        assert issue.voice == voice and asked
        assert all(f"Tone: {voice}" in system for system, _ in asked)
    keys = [set(Issue.objects.get(pk=pk).copy) for pk in Issue.objects.values_list("pk", flat=True)]
    stories = [{k for k in ks if not k.startswith("caption:")} for ks in keys]
    assert not stories[0] & stories[1] and not stories[1] & stories[2]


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
    client.post(f"/magazine/{issue.pk}/story/", {"asked": "1", "voice": "playful"})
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
    assert 'name="happened" value="The ferry was late"' in page


def test_the_details_never_hold_up_the_magazine(client, db):
    pk = start(client)
    for i in range(14):
        send(client, pk, tiny(i), f"p{i:02d}.jpg")
    page = client.get(f"/magazine/{pk}/make/").content.decode()
    assert "data-next" not in page and "data-skip" not in page and "Add a few details" in page and "Choose a writing style" in page
    bar = page[page.index('class="go making held"'):]
    assert bar.index('data-stage="edition"') < bar.index('data-stage="texts"') < bar.index('data-stage="cover"') < bar.index('id="go"')
    assert " AI" not in page
    assert client.post(f"/magazine/{pk}/make/", {"product": "standard", "story": "1", "voice": "playful"}).status_code == 302
    assert work()[0].status == "done"
    issue = Issue.objects.get(pk=pk)
    assert issue.story and issue.brief == {} and issue.voice == "playful"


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
    prompts = {v: writer.write_prompt(v) for v in ("editorial", "warm", "playful")}
    assert "no jokes" in prompts["editorial"] and '"you"' in prompts["warm"] and "wry observation" in prompts["playful"]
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


def test_write_my_cover_lines_changes_only_lines_that_take_their_room_and_undo_brings_them_back(client, db, monkeypatch):
    from apps.magazines import services, story

    issue = made(client, look="travel")
    unit, before = cover(issue)
    page = client.get(f"/magazine/{issue.pk}/").content.decode()
    assert "Write my cover lines" in page.split('id="cover-list"')[1].split("</ul>")[0]
    reply = client.post(f"/magazine/{issue.pk}/cover-lines/{unit.pk}/")
    assert reply.status_code == 200
    issue.refresh_from_db()
    unit, after = cover(issue)
    written = issue.edits["cover_lines"]
    assert written and all(after.texts[s] == t for s, t in written.items()) and set(written) <= {"headline", "subtitle"}
    assert after.texts["teaser_one"] == before.texts["teaser_one"]               # the small lines keep the look's words
    assert "Rewrite my cover lines" in client.get(f"/magazine/{issue.pk}/").content.decode()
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


def test_the_wedding_cover_writes_only_its_large_line(client, db):
    from apps.magazines import services

    issue = made(client, look="wedding")
    _, content = cover(issue)
    assert content.template_id == "editorial_classic_cover_bridal"
    assert set(services.cover_places(issue, content)) == {"headline"}


def test_a_cover_line_that_sizes_itself_may_be_shorter_or_longer_while_it_keeps_the_cover_in_shape(client, db, monkeypatch):
    """The Wedding headline is set as large as its words allow: a line of another length is used while it fits the room the
    design gave it and stays large; one far too long is still refused."""
    from apps.magazines import services

    issue = made(client, look="wedding")
    unit, _ = cover(issue)
    for line in ("I said yes", "Yes forever"):
        monkeypatch.setattr(writer, "write_story", lambda issue, places, *a, line=line, **k: {p["key"]: line for p in places})
        reply = client.post(f"/magazine/{issue.pk}/cover-lines/{unit.pk}/")
        issue.refresh_from_db()
        assert reply.status_code == 200 and not reply.get("X-Note") and cover(issue)[1].texts["headline"] == line
    monkeypatch.setattr(writer, "write_story", lambda issue, places, *a, **k: {p["key"]: "Two hearts and one forever " * 3 for p in places})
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
    assert content.template_id == "editorial_classic_cover_bridal"     # the Wedding cover, with its rules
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
    assert "These photos do not make a magazine yet." in page and 'value="Our week by the sea"' in page
