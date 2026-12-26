"""Ways of writing better with the same model (v1.2): each behind a switch in settings.AI, the cached part of a request
billed at its price."""
import pytest

from apps.access import budget
from apps.analysis import writer
from apps.analysis.schema import Story, Text


def test_input_the_service_kept_is_billed_at_its_lower_price(settings):
    settings.AI = settings.AI | {"price_input": 0.10, "price_output": 0.50, "price_cached": 0.01}
    assert budget.micro_usd(10_000, 1_000) == 1_500
    assert budget.micro_usd(10_000, 1_000, cached_tokens=8_000) == 2_000 * 0.10 + 8_000 * 0.01 + 500
    assert budget.micro_usd(10_000, 1_000, cached_tokens=50_000) == budget.micro_usd(0, 1_000) + 100     # never more than the input


def test_the_editors_rules_follow_the_switches(settings):
    settings.AI = settings.AI | {"lean": False, "native_examples": False}
    full = writer.editor("ro")
    assert writer.EDITOR in full and "Flat and better" in full and "Plat și mai bun" not in full
    settings.AI = settings.AI | {"lean": True, "native_examples": True}
    lean = writer.editor("ro")
    assert writer.EDITOR_LEAN in lean and "Plat și mai bun" in lean and len(lean) < len(full)
    assert "Flat and better" in writer.editor("de")              # a language without its own examples has the English ones


def test_the_line_editor_keeps_only_better_texts_that_take_their_room(monkeypatch, db, issue):
    places = [{"key": "a", "kind": "story body, paragraph 1 of 2", "shortest": 60, "longest": 120, "pictures": []},
              {"key": "b", "kind": "story body, paragraph 2 of 2", "shortest": 60, "longest": 120, "pictures": []},
              {"key": "c", "kind": "caption", "shortest": 10, "longest": 40, "pictures": []}]
    words = {"a": "The market offers a variety of colours along the street and the stalls.",
             "b": "The courtyard is part of the house and it offers a sense of calm to all.",
             "c": "Stalls"}
    answer = Story(texts=[Text(number=1, text="Saffron, then paprika, then green tea sold by the scoop along the stalls."),
                                 Text(number=2, text="Too short.")])
    monkeypatch.setattr(writer, "_ask", lambda *a, **k: answer)
    better = writer.line_edit(issue, places, words)
    assert better == {"a": "Saffron, then paprika, then green tea sold by the scoop along the stalls."}


def test_every_title_and_standfirst_of_every_layout_has_blind_text_so_the_story_writes_it():
    """A place is written only where blind text stands: a title named otherwise than "headline" ("title" on the Wedding
    pages) takes the words of its style, and the Writer is asked for it as a headline."""
    from apps.layouts.registry import templates
    from apps.magazines.placeholder import Filler

    filler = Filler({})
    bare = [(t.id, e.slot) for t in templates().values() if t.kind != "cover" for e in t.texts
            if e.style in ("chapter_title", "feature_headline", "standfirst") and not e.own_only
            and not filler.words_for(e.slot, "story", e.subheads, e.style)]
    assert not bare, bare
    assert filler.words_for("title_2", "story", 0, "chapter_title")
