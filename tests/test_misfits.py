"""Every text against the photographs of its page (the Proofreader): what tells of something that is on another page is written
again once, then taken out (Maria Boca: the keyboard of page 3 in the badge of pages 6-7)."""
import json
from types import SimpleNamespace

from apps.analysis import writer
from apps.analysis.providers import ProviderError, SimulatedProvider
from apps.analysis.schema import Check
from apps.magazines import story

from .test_acceptance import without_ai  # noqa: F401
from .test_texts import made


def checker(monkeypatch, wrong):
    """The stand-in service, whose Proofreader finds wrong every sentence for which `wrong(kind, sentence)` is true."""
    real, asked = SimulatedProvider.complete, []

    def complete(self, system, text, schema, *a, **k):
        reply = real(self, system, text, schema, *a, **k)
        if schema is Check:
            data = json.loads(text)
            asked.append(data)
            reply.text = Check(sentences=[{"number": s["number"], "picture": 0, "why": "tells of a keyboard, in no picture here" if bad else "",
                                           "verdict": "elsewhere" if bad else "general"}
                                          for s in data["sentences"] for bad in [wrong(s["kind"], s["text"])]]).model_dump_json()
        return reply
    monkeypatch.setattr(SimulatedProvider, "complete", complete)
    return asked


def request(key, kind, size=100):
    return {"key": key, "kind": kind, "longest": size}


def test_texts_about_the_whole_magazine_are_asked_for_apart():
    asked = [request("a", "letter tip"), request("b", "story tip"), request("c", "back line"), request("d", "gallery headline")]
    groups = list(story.portions(asked))
    assert [[r["key"] for r in g] for g in groups] == [["b", "d"], ["a", "c"]]
    assert [writer.wide(g) for g in groups] == [False, True]
    assert list(story.portions([])) == []


def test_a_page_is_sent_only_its_own_photographs(client, db, monkeypatch):
    sent, real = [], SimulatedProvider.complete

    def complete(self, system, text, schema, *a, **k):
        if schema.__name__ == "Story":
            sent.append(json.loads(text))
        return real(self, system, text, schema, *a, **k)
    monkeypatch.setattr(SimulatedProvider, "complete", complete)
    made(client, story="1", look="wedding")
    assert any("all_pictures" in d for d in sent)
    for data in sent:
        whole = {p["kind"].split(" ")[0] in writer.WHOLE for p in data["places"]}
        assert len(whole) == 1 and ("all_pictures" in data) == whole.pop()


def test_a_text_set_right_when_written_again_stays(client, db, monkeypatch):
    seen = []

    def once(kind, sentence):
        if kind.endswith("tip") and not kind.startswith("letter") and not seen:
            seen.append(sentence)
            return True
        return False
    asked = checker(monkeypatch, once)
    issue = made(client, story="1", look="wedding")
    assert seen and not any(s["kind"].startswith("cover") for d in asked for s in d["sentences"])
    assert any(d.get("elsewhere") for d in asked) and seen[0] in [s["text"] for d in asked for s in d["sentences"]]
    notes = [n for n in issue.newsroom["desk"] if n[0] == "Proofreader"]
    assert len(notes) == 1 and "keyboard" in notes[0][3]
    assert issue.units.get(first_page=int(notes[0][1])).content["texts"].get(notes[0][2])


def test_a_badge_still_wrong_goes_with_its_title_and_its_circle(client, db, monkeypatch):
    checker(monkeypatch, lambda kind, s: kind.endswith("tip") and not kind.startswith("letter"))
    issue = made(client, story="1", look="wedding")
    taken = [n for n in issue.newsroom["desk"] if n[0] == "Proofreader" and n[3].startswith("Taken out")]
    assert taken
    assert client.get(f"/magazine/{issue.pk}/").status_code == 200        # opened again: no blind text comes back
    for page, slot in {(n[1], n[2]) for n in taken}:
        unit = issue.units.get(first_page=int(page))
        for name in (slot, slot.replace("tip", "tip_title", 1)):
            assert not unit.content["texts"].get(name) and name not in unit.content["placeholder"]
        assert not [e for e in unit.instance["elements"] if (e.get("slot") or "") in (slot, slot.replace("tip", "tip_title", 1))]


def test_a_headline_still_wrong_gives_way_and_never_stays_empty(client, db, monkeypatch):
    checker(monkeypatch, lambda kind, s: kind.endswith("headline"))
    issue = made(client, story="1", look="wedding")
    taken = {n[1] for n in issue.newsroom["desk"] if n[3].startswith("Taken out") and n[2] == "headline"}
    assert taken
    for page in taken:
        assert issue.units.get(first_page=int(page)).content["texts"].get("headline")


def test_a_check_that_cannot_be_made_holds_nothing_up(client, db, monkeypatch):
    real = writer._ask

    def ask(issue, system, data, schema, room):
        if schema is Check:
            raise ProviderError("no answer")
        return real(issue, system, data, schema, room)
    monkeypatch.setattr(writer, "_ask", ask)
    issue = made(client, story="1", look="wedding")
    assert any(t for u in issue.units.all() for t in u.content["texts"].values())


def test_only_the_wrong_sentence_leaves_an_article():
    text = "She waits by the tree.\n## The music\nThe keyboard is open.\n## Outside\nThe street is wet. Lights hang over it."
    assert writer.cleared(text, {"sentences": ["The keyboard is open."], "why": ""}) == \
        "She waits by the tree.\n## Outside\nThe street is wet. Lights hang over it."
    assert writer.cleared("The keyboard waits", {"sentences": ["The keyboard waits"], "why": ""}) == ""


def test_the_words_of_one_spread_are_mended(monkeypatch):
    places = [{"key": k, "kind": f"story {k}", "pictures": [{"seen": "A tree"}]} for k in ("tip", "tip_title", "headline", "body")]
    bad = lambda text: "keyboard" in text
    monkeypatch.setattr(writer, "misfits", lambda issue, pages: {
        k: {"sentences": [s for s in writer.sentences(t) if bad(s)], "why": "tells of a keyboard"} for p in pages for k, _, t in p["texts"] if bad(t)})
    first = {"tip": "The keyboard waits", "tip_title": "Music", "headline": "By the tree", "body": "She looks up. The keyboard is open."}
    asked = []

    def again(notes):
        asked.append(notes)
        return {"tip": "A keyboard still", "headline": "At the keyboard", "body": "She looks up. The star holds."}
    found = writer.mended(SimpleNamespace(), places, dict(first), again, {"headline": "It repeats."})
    assert set(asked[0]) == {"tip", "headline", "body"} and len(asked) == 1
    assert found == {"headline": "By the tree", "body": "She looks up. The star holds."}      # the badge gone with its title
    assert writer.mended(SimpleNamespace(), places, {"headline": "By the tree"}, None) == {"headline": "By the tree"}


def test_a_place_emptied_by_the_proofreader_is_written_again_from_the_chat(client, db, monkeypatch):
    from apps.layouts.schema import Content
    from apps.magazines import chat
    checker(monkeypatch, lambda kind, s: kind.endswith("tip") and not kind.startswith("letter"))
    issue = made(client, story="1", look="wedding")
    unit = next(u for u in issue.units.all() if "tip" in u.content["bare"])
    assert {"tip", "tip_title"} <= {e.slot for e in chat.ours(Content.model_validate(unit.content))}


def test_a_doubt_not_confirmed_with_the_photographs_in_sight_changes_nothing(client, db, monkeypatch):
    from apps.analysis.schema import Appeal
    asked, seen = checker(monkeypatch, lambda kind, s: kind.endswith("headline")), []
    real = SimulatedProvider.complete

    def complete(self, system, text, schema, *a, **k):
        reply = real(self, system, text, schema, *a, **k)
        if schema is Appeal:
            seen.append((json.loads(text)["sentences"], k.get("image")))
            reply.text = Appeal(sentences=[{"number": s["number"], "names": "nothing", "verdict": "right" if i % 2 else "doubtful"}
                                           for i, s in enumerate(seen[-1][0])]).model_dump_json()
        return reply
    monkeypatch.setattr(SimulatedProvider, "complete", complete)
    issue = made(client, story="1", look="wedding")
    assert asked and seen and all(image and image[:2] == b"\xff\xd8" for _, image in seen)        # a sheet of the page's photographs
    assert all(s["kind"].endswith("headline") for rows, _ in seen for s in rows)                   # only what was questioned
    assert not [n for n in issue.newsroom["desk"] if n[0] == "Proofreader"]
