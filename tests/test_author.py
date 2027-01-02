"""One author, one reader (apps/magazines/author.py): the other way of writing, beside the newsroom and not used by the site."""
import json

from django.conf import settings

from apps.access.models import AICost
from apps.analysis.management.commands.compare_ways import material, written
from apps.analysis.providers import ProviderError, Reply, SimulatedProvider
from apps.jobs import runner
from apps.layouts.schema import Content
from apps.magazines import author, chat, services
from apps.magazines.models import Issue

from .conftest import work
from .test_acceptance import without_ai  # noqa: F401  (a fixture)
from .test_texts import made


def test_chapters_fit_one_sheet_and_the_whole_comes_last():
    spreads = [{"number": n, "role": role} for n, role in enumerate(["cover", "letter", *["story"] * 8, "back"], 1)]
    shown = {s["number"]: list(range(s["number"] * 10, s["number"] * 10 + 7)) for s in spreads}
    groups = author.chapters(spreads, {s["number"]: 2000 for s in spreads}, shown)
    assert all(len({n for s in g for n in shown[s["number"]]}) <= author.SHEET for g in groups)
    assert [s["number"] for g in groups for s in g] == [3, 4, 5, 6, 7, 8, 9, 10, 1, 2, 11]


def test_speaking_of_the_photograph_is_noticed():
    for text in ("În această fotografie sunt două fete", "În imagine, masa", "Dans cette photo, elle rit", "In the photo she smiles", "Auf dem Foto lacht sie"):
        assert author.OUTSIDE.search(text), text
    for text in ("Keep still for the picture", "Fotograful a venit la ora patru", "Une image de sa grand-mère"):
        assert not author.OUTSIDE.search(text), text


def test_only_the_marked_magazines_are_written_so(client, db, monkeypatch):
    """It is chosen by the owner: the newsroom writes every other magazine."""
    assert settings.AI["one_author"] is False
    asked = asked_of(monkeypatch)
    issue = made(client, story="1")
    assert not author.writes(issue) and "Manuscript" not in [name for name, *_ in asked]


def asked_of(monkeypatch, answer=None):
    """Every request of the author and the reader: (schema, system, data, whether the photographs went along)."""
    asked, real = [], SimulatedProvider.complete

    def complete(self, system, text, schema, *a, **k):
        if not text.startswith("{"):                # a photograph that is described
            return real(self, system, text, schema, *a, **k)
        data = json.loads(text)
        asked.append((schema.__name__, system, data, bool(k.get("image"))))
        return (answer and answer(schema.__name__, data, len(asked))) or real(self, system, text, schema, *a, **k)
    monkeypatch.setattr(SimulatedProvider, "complete", complete)
    return asked


def first_text(data):
    return next((s, t) for s in data["spreads"] if s["role"] not in author.writer.WHOLE for t in s["texts"] if "paragraph" not in t["kind"] and t["kind"] != "caption" and "headline" not in t["kind"])


def test_one_author_writes_all_of_it_and_nothing_is_saved(client, db, monkeypatch):
    issue = made(client, story="1", about="Our first holiday in Mamaia")
    before, costs = [(u.pk, u.content) for u in issue.units.all()], AICost.objects.count()
    asked = asked_of(monkeypatch)
    out = written(issue, "one", *material(issue))
    assert [name for name, *_ in asked][:2] == ["Manuscript", "Faults"] and all(image for name, _, _, image in asked if name != "Story")
    first = asked[0][2]
    assert first["owner"] == {"about": "Our first holiday in Mamaia"} and {s["spread"] for s in first["spreads"]}
    assert all({"photos", "places"} <= set(s) for s in first["spreads"])
    assert not [s["empty"] for s in out["spreads"] if [e for e in s["empty"] if "body" in e or "headline" in e]]
    assert before == [(u.pk, u.content) for u in Issue.objects.get(pk=issue.pk).units.all()] and AICost.objects.count() == costs


def test_what_is_still_wrong_is_taken_out(client, db, monkeypatch):
    issue = made(client, story="1")

    def answer(name, data, n):
        if name == "Faults":
            _, t = first_text(data) if any(s["role"] not in author.writer.WHOLE for s in data["spreads"]) else (None, None)
            return t and Reply(json.dumps({"faults": [{"number": t["number"], "words": t["text"], "kind": "not_in_photos", "why": "No dog there"}]}), 1, 1)
    asked = asked_of(monkeypatch, answer)
    out = written(issue, "one", *material(issue))
    assert out["trace"]["faults"] and out["trace"]["still"]
    page, slot, *_ = out["trace"]["still"][0]
    assert not out["spreads"][page - 1]["texts"].get(slot)
    notes = [p["note"] for name, _, data, _ in asked if name == "Manuscript" for s in data["spreads"] for p in s["places"] if "note" in p]
    assert any("No dog there" in n for n in notes)


def test_a_reader_who_does_not_answer_holds_nothing_up(client, db, monkeypatch):
    issue = made(client, story="1")

    def answer(name, data, n):
        if name == "Faults":
            raise ProviderError("no answer", billed=False)
    asked_of(monkeypatch, answer)
    out = written(issue, "one", *material(issue))
    assert any(s["texts"].get("body") for s in out["spreads"])


# --- in the making of a magazine ------------------------------------------------------------------------------------

def remade(issue, **params):
    """The magazine made again, as the site does, by the one author."""
    Issue.objects.filter(pk=issue.pk).update(newsroom={**Issue.objects.get(pk=issue.pk).newsroom, "way": "one"})
    runner.enqueue("build", issue, **params)
    (job,) = work()
    assert job.status == "done", job.error
    return Issue.objects.get(pk=issue.pk)


def test_a_marked_magazine_is_made_by_the_author_and_paid_once(client, db, monkeypatch):
    issue = made(client, story="1", about="Our first holiday in Mamaia")
    asked = asked_of(monkeypatch)
    issue = remade(issue)
    assert [name for name, *_ in asked][:2] == ["Manuscript", "Faults"]
    assert set(AICost.objects.filter(issue=issue).values_list("role", flat=True)) >= {"Author", "Reader"}
    assert all((u.content["texts"].get("headline") or u.content["role"] in author.writer.WHOLE) for u in issue.units.all() if "headline" in u.content["placeholder"])
    assert issue.newsroom["plan"]["by_role"] and issue.newsroom["writing"] == {} and issue.newsroom["way"] == "one"
    asked.clear()
    before = [u.content["texts"] for u in issue.units.order_by("first_page")]
    issue = remade(issue)
    assert "Manuscript" not in [name for name, *_ in asked] and before == [u.content["texts"] for u in issue.units.order_by("first_page")]
    remade(issue, again=True)
    assert "Manuscript" in [name for name, *_ in asked]


def test_what_was_written_before_a_stop_is_kept_and_read(client, db, monkeypatch):
    issue = made(client, story="1")

    def stopped(name, data, n):
        if name == "Faults":
            raise KeyboardInterrupt
    with monkeypatch.context() as m:
        asked_of(m, stopped)
        pages, photos, reports = material(issue)
        from apps.magazines.composer import pics_from, setting_from
        pics = pics_from(photos, reports)
        setting = setting_from(issue.style_id, issue.bleed_mm, issue.title, pics, {}, issue.edits, language=issue.language, look=issue.look)
        try:
            author.tell(issue, pages, issue.style_id, pics, setting, {})
            raise AssertionError("it was not stopped")
        except KeyboardInterrupt:
            pass
    assert Issue.objects.get(pk=issue.pk).newsroom["writing"]["fresh"]
    asked = asked_of(monkeypatch)
    issue = remade(issue)
    assert [name for name, *_ in asked][0] == "Faults" and issue.newsroom["writing"] == {}


def test_an_author_who_does_not_answer_leaves_a_magazine(client, db, monkeypatch):
    issue = made(client, story="1")
    monkeypatch.setattr(author, "RETRY_AFTER", 0)

    def answer(name, data, n):
        if name == "Manuscript":
            raise ProviderError("no answer", billed=False)
    asked_of(monkeypatch, answer)
    issue = remade(issue, again=True)
    assert issue.units.count() and author.story.STOPPED in issue.notes and "No answer" in issue.writing_failures[0]["reason"]


def test_the_cover_of_another_language_is_the_authors(client, db, monkeypatch):
    issue = made(client, story="1", language="ro")
    asked = asked_of(monkeypatch)
    issue = remade(issue)
    cover = services.cover_of(issue)
    lines = services.cover_lines_to_write(issue, Content.model_validate(cover.content))
    if lines:
        assert issue.edits["cover_lines"] and set(issue.edits["cover_lines"]) <= set(lines)
    assert "Story" not in [name for name, *_ in asked] or lines


def test_a_spread_and_a_text_are_written_by_the_author(client, db, monkeypatch):
    issue = made(client, story="1")
    issue = remade(issue)
    unit = next(u for u in issue.units.order_by("first_page") if u.content["role"] not in chat.FIXED_ROLES and chat.ours(Content.model_validate(u.content)))
    chat.tell(issue, unit, "Grandfather Ilie built the swing himself")
    issue.refresh_from_db()
    asked = asked_of(monkeypatch)
    changed, done = chat.write(issue, unit)
    assert done and [name for name, *_ in asked][:2] == ["Manuscript", "Faults"]
    first = asked[0][2]["spreads"][0]
    assert "Ilie" in json.dumps(first) and first["photos"] and asked[0][2]["written"] and AICost.objects.filter(issue=issue, role="Owner").exists()
    unit.refresh_from_db()
    slot = next(s for s, t in unit.content["texts"].items() if t and unit.content["sources"].get(s, {}).get("origin") == "ours" and s != "headline")
    asked.clear()
    r = client.post(f"/magazine/{issue.pk}/rewrite/{unit.pk}/", {"slot": slot, "value": unit.content["texts"][slot]})
    assert r.status_code == 200 and r.json()["text"] and asked[0][0] == "Manuscript"
    asked.clear()
    client.post(f"/magazine/{issue.pk}/rewrite/{unit.pk}/", {"slot": slot, "value": "The owner's own words, just typed here."})
    assert "Manuscript" not in [name for name, *_ in asked]         # theirs: nobody checks them against the photographs


def test_what_stands_over_a_face_is_sent_back_shorter(client, db, monkeypatch):
    issue = made(client, story="1")
    asked, drawn = asked_of(monkeypatch), author.resolve

    def over(content, *a, **k):
        page = drawn(content, *a, **k)
        page.over_face = ["headline"] if content.texts.get("headline") else []
        return page
    monkeypatch.setattr(author, "resolve", over)
    issue = remade(issue, again=True)
    notes = [p for name, _, data, _ in asked if name == "Manuscript" for s in data["spreads"] for p in s["places"] if "over a face" in p.get("note", "")]
    assert notes and all(p["longest"] <= len(p["now"]) for p in notes)
    assert any("face" in f["reason"].lower() for f in issue.writing_failures) and any(n[0] == "Art Director" for n in issue.newsroom["desk"])


def test_the_dashboard_shows_the_author_and_the_reader(client, db):
    from apps.newsroom import dashboard
    issue = remade(made(client, story="1"))
    roles = dashboard.roles(issue)
    assert len(roles) == len(dashboard.ROLES) and [r["role"] for r in roles][3] == "Author" and [r["role"] for r in roles][6] == "Reader"
    assert [r["role"] for r in dashboard.team(True)] == [r["role"] for r in roles if r["role"] != "Editor-in-Chief"]


def test_a_caption_that_was_passed_over_is_asked_for_again(client, db, monkeypatch):
    issue, real = made(client, story="1"), SimulatedProvider.complete
    skipped = []

    def answer(name, data, n):
        places = [p for s in data.get("spreads", []) for p in s.get("places", ())] if name == "Manuscript" else []
        mine = [p["number"] for p in places if p["kind"] == "caption" and "note" not in p]
        if mine and not skipped:
            skipped.append(mine[0])
            reply = real(SimulatedProvider(), "", json.dumps(data), author.Manuscript, 9000)
            out = json.loads(reply.text)
            for s in out["spreads"]:
                s["texts"] = [t for t in s["texts"] if t["number"] != mine[0]]
            return Reply(json.dumps(out), 1, 1)
    asked = asked_of(monkeypatch, answer)
    remade(issue, again=True)
    again = [p for name, _, data, _ in asked if name == "Manuscript" for s in data["spreads"] for p in s["places"] if p.get("note") == "It is missing."]
    assert skipped and skipped[0] in [p["number"] for p in again]


def test_the_admin_opens_such_a_magazine(client, db, admin_client):
    issue = remade(made(client, story="1"))
    for page in (f"/newsroom/checkpoint/magazine/{issue.pk}/", "/newsroom/checkpoint/", f"/magazines/issue/{issue.pk}/change/"):
        r = admin_client.get(page, HTTP_HOST="admin.localhost")
        assert r.status_code == 200 and "Author" in r.content.decode(), page


def test_the_author_sees_a_photograph_as_it_is_printed():
    from types import SimpleNamespace as N
    from PIL import Image
    image = Image.new("RGB", (100, 200), "white")
    image.paste("red", (0, 150, 100, 200))                  # the skates at its foot
    place = lambda w, h, page=None: N(type="image", asset_id="a", fit="cover", frame_mm=N(w=w, h=h), crop=N(x=.5, y=.2), zoom=1, turn=0, mirror=False)
    cut = author.as_printed(image, place(100, 100))
    assert cut.size == (100, 100) and (255, 0, 0) not in [c for _, c in cut.getcolors()]
    assert author.as_printed(image, None) is image
    small, large = place(10, 10), place(80, 90)
    assert author.framed([large, small])["a"] is large
