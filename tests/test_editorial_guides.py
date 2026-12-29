"""Continuous Editorial Improvement, phase 1: what our editors know about writing stands in editorial_guides/, versioned
in Git, and reaches the prompts only when settings.AI editorial_context is on. Off, every prompt is what it was."""
import io
import json
import shutil

import pytest
from django.core.management import call_command
from pydantic import ValidationError

from apps.analysis import writer
from apps.editorial import context, guides
from apps.magazines import story
from apps.magazines.languages import languages

ROLE_PROMPTS = {
    "plan": lambda voice, language, look: writer.plan_prompt(voice, language, look),
    "write": writer.write_prompt,
    "rewrite": writer.rewrite_prompt,
    "line_edit": writer.line_edit_prompt,
}
COLLECTIONS = ("wedding", "birthday", "new-baby", "travel")


def rule(**more):
    return {"id": "global.x.one", "applies_to": ["write"], "text": "A rule long enough to stand.", "source": "our editors", "since": "1"} | more


def guide(rules, **more):
    return {"id": "global", "kind": "global", "title": "Chique Magazine", "version": 1, "rules": rules} | more


# --- the guides ------------------------------------------------------------------------------------------------------

def test_every_guide_in_the_folder_is_valid_and_every_language_of_the_site_has_one():
    found = guides.load()
    assert set(found.languages) == set(languages())                     # all ten
    assert set(found.collections) == set(COLLECTIONS)
    assert found.version == (guides.FOLDER / "VERSION").read_text(encoding="utf-8").strip()
    for g in [found.global_, *found.collections.values(), *found.languages.values()]:
        assert g.rules and len(g.rules) <= guides.RULES
        assert g.status == "technical" or (g.validated_by and g.validated_on)
    assert all(g.status == "technical" for g in found.languages.values())       # none read by a native editor yet
    assert (guides.FOLDER / "CHANGELOG.json").exists() and (guides.FOLDER / "PROVENANCE.md").exists()
    assert json.loads((guides.FOLDER / "CHANGELOG.json").read_text(encoding="utf-8"))[0]["version"] == found.version


@pytest.mark.parametrize("bad, why", [
    (guide([rule(), rule()]), "comes twice"),
    (guide([rule(id="wedding.x")]), "begins with the guide's own id"),
    (guide([rule(), rule(id="global.x.two")]), "say the same"),
    (guide([rule(applies_to=["caption"])]), "applies_to"),
    (guide([rule(applies_to=[])]), "applies_to"),
    (guide([rule(text="")]), "text"),
    (guide([rule(text=" padded rule of some length ")]), "spaces"),
    (guide([rule(bad=["a flat one"])]), "needs one of what to write"),
    (guide([rule(good=["x" * 241])]), "longer than"),
    (guide([rule()], status="validated"), "names who validated it"),
    (guide([rule(surprise=1)]), "Extra inputs"),
    (guide([rule(id=f"global.x.r{i}", text=f"A rule long enough, number {i}.") for i in range(61)]), "rules"),
])
def test_a_guide_that_breaks_a_rule_of_the_schema_is_refused(bad, why):
    with pytest.raises(ValidationError, match=why):
        guides.Guide.model_validate(bad)


def test_a_folder_with_a_broken_guide_is_refused_whole(tmp_path):
    shutil.copytree(guides.FOLDER, tmp_path / "g")
    path = tmp_path / "g" / "languages" / "ro.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["id"], data["rules"] = "fr", [r | {"id": r["id"].replace("ro.", "fr.", 1)} for r in data["rules"]]
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="ro.json holds the guide fr"):
        guides.load(tmp_path / "g")


def test_the_guides_are_read_once_and_again_only_when_a_file_changes(tmp_path):
    shutil.copytree(guides.FOLDER, tmp_path / "g")
    first = guides.load(tmp_path / "g")
    assert guides.load(tmp_path / "g") is first
    (tmp_path / "g" / "VERSION").write_text("2099.01.01", encoding="utf-8")
    again = guides.load(tmp_path / "g")
    assert again is not first and again.version == "2099.01.01" and again.digest != first.digest


def test_nothing_of_the_writers_rules_was_lost_on_the_way_into_the_guides():
    """global.json holds the editor's rules, HUMAN, the two voices and the roles of the kinds, rule by rule."""
    found = guides.load()
    texts = " ".join(r.text for r in found.global_.rules)
    for voice, words in writer.TONES.items():
        assert words in texts
    for line in writer.ROLES.splitlines()[1:]:
        assert line.rstrip(";").split(":")[0] in texts            # every kind keeps its rule
    wedding = " ".join(r.text for r in found.collections["wedding"].rules)
    assert "wedding" in wedding.lower() and "weddings bring" not in texts.lower()      # the wedding's words left the global guide
    assert not any(w in texts for w in (" iar ", "aproape", "cealaltă"))             # and the Romanian ones went to ro.json


# --- the context ------------------------------------------------------------------------------------------------------

def test_the_context_takes_the_collections_and_the_languages_rules_and_falls_back_to_the_global_ones():
    wedding = context.build("write", "ro", "wedding", "warm")
    assert any(i.startswith("wedding.") for i in wedding.rule_ids) and any(i.startswith("ro.") for i in wedding.rule_ids)
    assert "For a wedding magazine:" in wedding.editor and "Writing in Romanian:" in wedding.editor
    assert "Tone: warm" in wedding.tone and "Tone: editorial" not in wedding.tone
    style = context.build("write", "xx", "luxury", "editorial")     # a style look and no guide of the language: the global rules
    assert all(i.startswith("global.") for i in style.rule_ids) and context.PRECEDENCE not in style.editor
    assert context.build("plan", "en", "wedding").kinds == ""           # the plan writes no kinds of text
    assert "wedding.order" in context.build("plan", "en", "wedding").rule_ids


def test_the_context_is_the_same_for_the_same_guides_and_names_what_it_sent():
    one, two = context.build("rewrite", "en", "travel"), context.build("rewrite", "en", "travel")
    assert one == two and len(one.digest) == 64 and one.version == guides.load().version
    assert one.digest != context.build("rewrite", "en", "birthday").digest
    assert one.rule_ids == tuple(dict.fromkeys(one.rule_ids))


def test_over_its_room_the_context_leaves_out_examples_first_never_a_rule():
    full = context.build("write", "ro", "wedding")
    tight = context.build("write", "ro", "wedding", limit=len(full.text) - 50)
    assert tight.rule_ids == full.rule_ids and len(tight.text) < len(full.text)
    assert 'Not "' in full.editor


@pytest.mark.parametrize("role", ROLE_PROMPTS)
def test_with_the_guides_no_prompt_grows_by_more_than_a_tenth(role, settings):
    prompt = ROLE_PROMPTS[role]
    for lean in (False, True):
        for native in (False, True):
            for voice in ("editorial", "warm"):
                for language in languages():
                    settings.AI = settings.AI | {"lean": lean, "native_examples": native, "editorial_context": False}
                    before = len(prompt(voice, language, "wedding"))
                    settings.AI = settings.AI | {"editorial_context": True}
                    for look in (*COLLECTIONS, "luxury"):
                        assert len(prompt(voice, language, look)) <= before * (1 + writer.ROOM), (lean, native, voice, language, look)


# --- the prompts --------------------------------------------------------------------------------------------------------

def test_with_the_guides_off_every_prompt_is_what_it_was(settings):
    """The same text, built as before the guides (the expressions of writer.py at PROMPT_VERSION 18)."""
    for lean in (False, True):
        for native in (False, True):
            settings.AI = settings.AI | {"lean": lean, "native_examples": native, "editorial_context": False}
            for voice in ("editorial", "warm"):
                for language in ("en", "ro", "de"):
                    for look in ("wedding", "luxury", ""):
                        tone = writer.TONES[voice]
                        examples = writer.FLAT.get(language, writer.FLAT["en"]) if native else writer.FLAT["en"]
                        rules = f"{writer.EDITOR_LEAN if lean else writer.EDITOR}\n{writer.HUMAN}\n{examples}"
                        assert writer.editor(language) == rules
                        assert writer.write_prompt(voice, language, look) == writer._write_prompt(rules, tone, writer.ROLES)
                        assert writer.rewrite_prompt(voice, language, look) == writer._rewrite_prompt(rules, tone, writer.ROLES)
                        assert writer.plan_prompt(voice, language, look) == writer._plan_prompt(tone)
                        assert writer.line_edit_prompt(voice, language, look) == f"{writer.LINE_EDIT}\n{tone}\n{writer.SOURCES}\n{examples}"
                        assert f"{rules}\n{tone}\n{writer.SOURCES}\n{writer.ROLES}" in writer.write_prompt(voice, language, look)


def test_with_the_guides_on_every_role_is_written_from_them_and_keeps_the_codes_contract(settings):
    settings.AI = settings.AI | {"editorial_context": True}
    for role, prompt in ROLE_PROMPTS.items():
        text = prompt("warm", "ro", "wedding")
        assert writer.SOURCES in text                                      # the order of trust in the sources stays the code's
        assert writer.TONES["warm"] in text
        if role != "plan":
            assert "Writing in Romanian:" in text
    write = writer.write_prompt("editorial", "ro", "wedding")
    assert "For a wedding magazine:" in write and context.KINDS_HEAD in write and "Answer with one text for every place" in write
    assert writer.LINE_EDIT in writer.line_edit_prompt("editorial", "en", "")
    assert "red thread" in writer.plan_prompt("editorial", "en", "travel")


# --- the edition a magazine is written with ----------------------------------------------------------------------------

class Magazine:
    def __init__(self, copy=None, newsroom=None, language="ro", look="wedding", voice="editorial"):
        self.copy, self.newsroom, self.language, self.look, self.voice = copy or {}, newsroom or {}, language, look, voice
        self.brief, self.edits = {}, {}


def test_with_the_guides_off_the_stamp_and_the_keys_of_the_texts_are_as_before(settings):
    settings.AI = settings.AI | {"editorial_context": False}
    issue = Magazine(copy={"a": "b"})
    assert story.stamp(issue).startswith(f"v{writer.PROMPT_VERSION}|editorial|wedding|")
    key, record = context.chosen(issue, again=True)
    assert key == context.legacy_key() and not record["pinned"]


def test_a_magazine_takes_new_guides_only_when_it_is_written_for_the_first_time_or_again(settings):
    settings.AI = settings.AI | {"editorial_context": True}
    new = Magazine()
    key, record = context.chosen(new)
    assert key.startswith(f"ctx-{guides.load().version}-") and record["pinned"] and record["key"] == key
    assert record["flags"]["editorial_context"]
    old = Magazine(copy={"a": "b"})                                # written before the guides: its words stay as they are
    assert context.chosen(old)[0] == context.legacy_key()
    assert story.stamp(old).startswith(f"v{writer.PROMPT_VERSION}|")
    pinned = Magazine(copy={"a": "b"}, newsroom={"edition": {**record, "key": "ctx-2000.01.01-aaaaaaaaaaaa"}})
    assert context.chosen(pinned)[0] == "ctx-2000.01.01-aaaaaaaaaaaa"     # a guide published since never writes it again by itself
    assert story.stamp(pinned).startswith("ctx-2000.01.01-aaaaaaaaaaaa|")
    assert context.chosen(pinned, again=True)[0] == key                    # written again on purpose: with today's guides
    settings.AI = settings.AI | {"editorial_context": False}
    assert context.chosen(pinned)[0] == "ctx-2000.01.01-aaaaaaaaaaaa"     # the guides switched off: kept words stay kept
    assert context.chosen(pinned, again=True)[0] == context.legacy_key()


def test_another_language_look_or_voice_is_another_edition(settings):
    settings.AI = settings.AI | {"editorial_context": True}
    keys = {context.current(Magazine(language=lang, look=look, voice=voice))["key"]
            for lang in ("ro", "en") for look in ("wedding", "travel") for voice in ("editorial", "warm")}
    assert len(keys) == 8


# --- in the newsroom ----------------------------------------------------------------------------------------------------

@pytest.mark.django_db
def test_a_story_written_with_the_guides_keeps_its_edition_and_sends_them(client, monkeypatch, settings):
    from .test_texts import capture, made
    settings.AI = settings.AI | {"editorial_context": True}
    asked = capture(monkeypatch)
    issue = made(client, story="1", look="wedding")
    edition = issue.newsroom["edition"]
    assert edition["pinned"] and edition["key"].startswith("ctx-") and edition["version"] == guides.load().version
    assert asked and all("For a wedding magazine:" in system for system, _ in asked)
    assert story.stamp(issue).startswith(edition["key"] + "|")


@pytest.mark.django_db
def test_with_the_guides_off_a_story_is_written_and_kept_as_before(client, monkeypatch, settings):
    from .test_texts import capture, made
    settings.AI = settings.AI | {"editorial_context": False}
    asked = capture(monkeypatch)
    issue = made(client, story="1", look="wedding")
    assert issue.newsroom["edition"]["key"] == context.legacy_key() and not issue.newsroom["edition"]["pinned"]
    assert asked and not any("For a wedding magazine:" in system for system, _ in asked)


@pytest.mark.parametrize("same", [True, False])
@pytest.mark.django_db
def test_a_stopped_run_is_taken_up_only_under_the_same_edition(client, monkeypatch, settings, same):
    """A guide published between a stop and the run again: the words paid for under the old one are not these."""
    from apps.newsroom.run import Run
    from .test_texts import made
    settings.AI = settings.AI | {"editorial_context": True}
    real, now = Run.earlier, {"key": "ctx-2099.01.01-dddddddddddd", "version": "2099.01.01", "digest": "d", "flags": {}, "pinned": True}

    def stopped(self):
        found = real(self)
        if not (self.thread or "").startswith("write:"):
            return found
        return {"known": {"planted": "Words a stopped run had paid for"}, "edition": now["key"] if same else "ctx-2000.01.01-aaaaaaaaaaaa"}
    monkeypatch.setattr(Run, "earlier", stopped)
    monkeypatch.setattr(context, "current", lambda issue: now)
    issue = made(client, story="1", look="wedding")
    assert ("planted" in issue.copy) is same


@pytest.mark.django_db
def test_new_guides_never_get_round_the_limit_of_writing_a_magazine_again(client, monkeypatch, settings):
    from apps.magazines.models import Issue
    from .test_texts import made
    settings.AI = settings.AI | {"editorial_context": True}
    issue = made(client, story="1", look="wedding")
    published = context.current(issue)
    monkeypatch.setattr(context, "current", lambda issue: {**published, "key": "ctx-2099.01.01-cccccccccccc"})
    client.post(f"/magazine/{issue.pk}/story/")                      # the same answers under new guides: written again, counted
    assert Issue.objects.get(pk=issue.pk).edits.get("rewrites") == 1


# --- compare_ai -------------------------------------------------------------------------------------------------------

def test_compare_ai_bills_the_input_the_service_kept_at_its_own_price():
    from apps.analysis.management.commands.compare_ai import Meter, cost
    prices = {"m": (0.10, 0.50, 0.01), "n": (0.10, 0.50)}
    assert cost("m", prices, 10_000, 1_000, 8_000) == pytest.approx((2_000 * 0.10 + 8_000 * 0.01 + 1_000 * 0.50) / 1e6)
    assert cost("n", prices, 10_000, 1_000, 8_000) == cost("n", prices, 10_000, 1_000)     # no cached price: never less
    meter = Meter()
    meter.settle(None, 100, 10, cached_tokens=60)
    with meter.charged_to("Writer"):
        meter.settle(None, 100, 10)
    assert (meter.input, meter.output, meter.cached) == (200, 20, 60)


@pytest.mark.django_db
def test_compare_ai_writes_a_magazine_on_the_simulated_service_and_saves_nothing(client):
    from apps.magazines.models import Issue
    from .test_texts import made
    issue = made(client, story="1")
    before = (issue.copy, issue.newsroom, [u.content for u in issue.units.order_by("first_page")])
    out = io.StringIO()
    call_command("compare_ai", "texts", str(issue.pk), "--run", "simulated:simulated", "--languages", "en", stdout=out, stderr=io.StringIO())
    row = next(line for line in out.getvalue().splitlines() if line.startswith("simulated:simulated\ten\t"))
    calls, filled = int(row.split("\t")[2]), row.split("\t")[7]
    assert calls > 0 and int(filled.split(" of ")[0]) > 0
    after = Issue.objects.get(pk=issue.pk)
    assert (after.copy, after.newsroom, [u.content for u in after.units.order_by("first_page")]) == before
