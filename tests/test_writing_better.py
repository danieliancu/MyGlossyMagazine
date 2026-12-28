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
    assert writer.EDITOR in full and "Not so, but so" in full and "Așa nu, așa da" not in full
    settings.AI = settings.AI | {"lean": True, "native_examples": True}
    lean = writer.editor("ro")
    assert writer.EDITOR_LEAN in lean and "Așa nu, așa da" in lean and len(lean) < len(full)
    assert "Not so, but so" in writer.editor("de")              # a language without its own examples has the English ones
    assert all(writer.HUMAN in writer.editor(language) for language in ("en", "ro", "de"))     # in every way of writing


def test_we_write_warmly_and_naturally_by_default_whatever_the_tone(settings):
    """Christmas Vibes2 against Vibes3: the shorter thinking and examples made of people, not of things, wrote warmer."""
    from pathlib import Path
    assert '"AI_REASONING_TEXT", "low"' in (Path(__file__).parents[1] / "config" / "settings.py").read_text(encoding="utf-8")
    for language in ("en", "ro"):
        examples = writer.FLAT[language]
        assert "people" in examples or "oameni" in examples
    for voice in ("editorial", "warm"):
        prompt = writer.write_prompt(voice, "ro")
        assert "sound human" in prompt and "never a list of what is in the room" in prompt
    assert "what they are doing" in writer.plan_prompt("editorial") and "never a list of things" in writer.plan_prompt("editorial")
    assert "human" in writer.TONES["editorial"] and "Cool" not in writer.TONES["editorial"]


def test_a_text_that_reads_in_jolts_or_says_a_stiff_formula_goes_back_to_the_writer():
    from apps.magazines import copy_editor
    texts = [("a", "1:body", "story body", "Masa e plină. Hârtia e aurie. Foarfeca e roz. Globul e roșu lângă brad, unde se strâng toți."),
             ("b", "2:body", "story body", "Cine stă la plită nu măsoară nimic, și totuși aluatul iese de fiecare dată, iar ceilalți așteaptă."),
             ("c", "3:body", "story body", "Globul roșu completează masa din sufragerie, iar copiii au lăsat hârtia aurie peste tot.")]
    found = copy_editor.echoes(texts, "", "ro")
    assert "jolts" in found["a"] and "b" not in found and "completează" in found["c"]
    # a warm run of actions is never sent back as a list
    assert not copy_editor.stiff("Degetele desfac, adulții așteaptă, bradul veghează, iar seara trece fără grabă peste toți.")


def test_the_budget_manager_charges_every_request_to_who_asked_and_holds_nothing_back(db, issue, settings):
    from apps.access.models import AICost
    entry = budget.reserve(issue, AICost.TEXT, 1000, 100)
    with budget.charged_to("Copy Editor"):
        note = budget.reserve(issue, AICost.TEXT, 1000, 100)
    with budget.charged_to("Owner"):
        asked = budget.reserve(issue, AICost.TEXT, 3000, 100)
    photo = budget.reserve(issue, AICost.PHOTO, 1000, 100)
    assert [e.role for e in (entry, note, asked, photo)] == ["Writer", "Copy Editor", "Owner", "Photo Editor"]
    spent = [n for _, n in budget.by_role(issue)]
    assert spent == sorted(spent, reverse=True) and {who for who, _ in budget.by_role(issue)} == {"Writer", "Copy Editor", "Owner", "Photo Editor"}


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


def test_the_turns_a_machine_leans_on_are_counted_over_the_whole_magazine_and_sent_back_once_past_their_number():
    from apps.magazines import copy_editor
    said = ["Bunica a copt toată dimineața fără să se plângă", "Copiii au alergat prin curte fără să obosească", "Unchiul a cântat la chitară fără să știe versurile",
            "Mireasa a dansat cu tatăl ei fără să privească podeaua", "Prietenii au rămas până târziu fără să se uite la ceas",
            "Fotograful a urcat pe un scaun fără să ceară voie", "Câinele a dormit sub masă fără să latre deloc"]
    texts = [(f"{n}:body", f"{n}:body", "story body", f"{line} în ziua aceea de vară.") if n == 1 else (f"{n}:body", f"{n}:body", "story body", f"{line}.") for n, line in enumerate(said, 1)]
    found = copy_editor.echoes(texts, "", "ro")
    assert set(found) == {"5:body", "6:body", "7:body"} and all("fără să" in why for why in found.values()), found
    many = copy_editor.echoes([("1:body", "1:body", "story body", "E firesc, cum e firesc, ca seara să vină și ca toți să rămână la masă.")], "", "ro")
    assert "more than a writer would" in many["1:body"]


def test_a_headline_said_again_inside_another_is_sent_back():
    from apps.magazines import copy_editor
    texts = [("4:headline", "4:headline", "story headline", "Cu ai lor, în ziua lor"), ("8:headline", "8:headline", "story headline", "Cu ai lor")]
    assert "says again the headline" in copy_editor.echoes(texts, "", "ro")["8:headline"]


def test_paragraphs_of_one_article_never_open_alike():
    from apps.magazines import copy_editor
    texts = [("a", "8:body", "story body, paragraph 1 of 2", "Teodora ridică florile, iar Carlos o ține aproape de el în grădină."),
             ("b", "8:body", "story body, paragraph 2 of 2", "Teodora ridică florile spre cer și toată lumea râde la masa lungă.")]
    assert copy_editor.echoes(texts, "", "ro")["b"] == "begins like another text"


def test_the_writer_is_told_the_habits_that_give_a_machine_away_and_no_example_primes_a_word():
    prompt = writer.write_prompt("warm", "ro")
    for habit in ("not this, but that", "without ...", "iar", "moral", "by their clothes", "portraits", "greeting-card"):
        assert habit in prompt
    assert "firesc" not in writer.FLAT["ro"] and "while" not in writer.HUMAN.split("The habits")[0]
    assert "makes every page the same page" in writer.plan_prompt("warm")


def test_a_long_magazine_may_use_each_turn_more_often():
    from apps.magazines import copy_editor
    word = lambda n, at: "".join(chr(97 + (n * 7 + at * 3 + k * 5) % 26) for k in range(3)) + "ezo" + chr(97 + n % 26) + chr(97 + at)
    filler = " ".join(word(i % 26, i // 26 % 26) + "a" * (i // 676) for i in range(4000))
    texts = [("0:body", "0:body", "story body", filler)] + [
        (f"{n}:body", f"{n}:body", "story body", f"{word(n, 1)} {word(n, 2)}, iar {word(n, 3)} {word(n, 4)} {word(n, 5)}.") for n in range(1, 25)]
    found = copy_editor.echoes(texts, "", "ro")
    assert not any("iar" in why for why in found.values())        # 24 in about 4,200 words: past 10, but the length allows 28
    short = copy_editor.echoes(texts[1:], "", "ro")
    assert any("iar" in why for why in short.values())


def test_a_badge_that_speaks_to_the_reader_anywhere_goes_back():
    from apps.magazines import copy_editor
    found = copy_editor.echoes([("3:tip", "3:tip", "letter tip", "Teodora și Carlos, ziua voastră îi ține pe toți aproape, cu drag")], "", "ro")
    assert "speaks to the reader" in found["3:tip"]


def test_a_title_never_stays_empty_it_is_cut_at_its_first_pause_or_a_word_at_a_time():
    from apps.magazines.story import cut_title
    assert cut_title("Cu ai lor, în ziua lor cea mai frumoasă")[0] == "Cu ai lor"
    assert cut_title("Teodora și Carlos pornesc pe alee împreună") == ["Teodora și Carlos pornesc pe alee", "Teodora și Carlos pornesc", "Teodora și Carlos"]


def test_we_never_write_about_what_is_not_known():
    from apps.magazines import copy_editor
    assert "we do not know whether" in writer.HUMAN
    found = copy_editor.echoes([("1:body", "1:body", "story body", "Nu aflăm dintr-un braț dacă apropierea lor vine dintr-o rudenie veche.")], "", "ro")
    assert "nu aflăm" in found["1:body"]


def test_the_copy_editor_sends_back_first_what_a_reader_minds_most():
    """Luxury's: twelve repeated phrases filled every place, and the turns a machine leans on never came to be written again."""
    from apps.magazines import copy_editor
    texts = [(f"{n}:body", f"{n}:body", "story body", "Buchetul alb rămâne lângă scaunul vechi din grădina mare.") for n in range(1, 16)]
    texts.append(("16:body", "16:body", "story body", "Femeia de lângă ea zâmbește, iar femeia de lângă ușă așteaptă la masă."))
    found = copy_editor.echoes(texts, "", "ro")
    assert len(found) == min(copy_editor.AT_MOST, len(texts) - 1) and "femeia de lângă" in found["16:body"]


def test_a_paragraph_without_a_picture_of_its_own_tells_the_day_around_it():
    assert "the day around it" in writer.write_prompt("warm", "ro") and "never the moment" in writer.write_prompt("warm", "ro")
    assert "the woman beside her" in writer.HUMAN


def test_a_photograph_is_told_once_on_a_spread_not_again_at_the_top_of_the_next_column():
    from types import SimpleNamespace
    from apps.layouts.schema import Content, PhotoPlacement
    from apps.magazines import story
    sample = ("Lorem ipsum dolor sit amet, consectetur adipiscing elit. " * 6 + "\n") * 5
    content = Content(template_id="editorial_classic_wedding_text", role="story", photos={"hero": PhotoPlacement(asset_id="p")},
                      placeholder={"body": sample, "body_2": sample})
    pic = SimpleNamespace(id="p", sha="s", description="Carlos holds Teodora as she leans back.", details=[])
    found = story.places([SimpleNamespace(content=content)], "editorial_classic", [pic], {}, "en", "warm")
    paragraphs = [r for _, e, requests in found if e.slot in ("body", "body_2") for r in requests if not r.get("head")]
    assert len(paragraphs) > 4 and sum(bool(r["pictures"]) for r in paragraphs) == 1
    assert all("the day around it" in r["kind"] for r in paragraphs if not r["pictures"])


def test_the_page_spoken_of_and_a_day_told_as_weddings_in_general_are_formulas():
    from apps.magazines import copy_editor
    assert copy_editor.flat("On this page, Teodora has room to stand.") == "on this page"
    assert copy_editor.flat("A wedding can hold both.") == "a wedding can"
    assert copy_editor.flat("Nunțile aduc oamenii împreună.", "ro") == "nunțile aduc"
    assert copy_editor.flat("Teodora leans back, and Carlos holds her.") == ""
    assert "on this page" in writer.HUMAN and "weddings bring people together" in writer.HUMAN


def test_a_tic_is_sent_back_with_its_count_and_the_heaviest_texts_first():
    from apps.magazines import copy_editor
    filler = lambda n: " ".join(f"{'abcdefghij'[k % 10]}{'klmnopqrst'[(n + k) % 10]}{'uvwxyz'[k % 6]}cuvant" for k in range(40))
    texts = [(f"{n}:body", f"{n}:body", "story body",
              filler(n) + (" Ea râde, iar el tace, iar copiii fug, iar câinele latră." if n in (5, 9) else " Ea râde, iar el tace, iar ploaia stă."))
             for n in range(1, 13)]
    found = copy_editor.echoes(texts, "", "ro")
    assert "iar” 3 times here" in found["5:body"] and "keep it once at most" in found["9:body"]


def test_weddings_told_in_general_are_found_whatever_follows():
    from apps.magazines import copy_editor
    assert copy_editor.in_general("Într-o nuntă, atenția se împarte.", "ro") == "într o nuntă"
    assert copy_editor.in_general("O nuntă se vede și în locul făcut pentru familie.", "ro") == "o nuntă"
    assert copy_editor.in_general("La nunta Teodorei, toți râd.", "ro") == ""
    assert copy_editor.in_general("She wore a wedding dress.") == "" and copy_editor.in_general("Weddings bring us close.")


def test_a_shortened_title_never_leaves_its_noun_without_what_follows():
    from apps.magazines.story import cut_title
    assert cut_title("Florile trec prin palmele celui mai mic invitat") == ["Florile trec"]
    assert "The quiet hands of the" not in cut_title("The quiet hands of the morning before")
    assert all(not t.endswith((" of", " prin", " celui")) for t in cut_title("The hands of the bride through the long evening"))


def test_a_paragraph_of_the_day_around_never_tells_the_moment_again():
    assert "nor the one the page's angle names" in writer.write_prompt("warm", "ro")
    assert "„iar” cel mult o dată" in writer.FLAT["ro"]


def test_a_joining_iar_is_kept_once_in_a_paragraph_and_mended_by_us_in_romanian_only():
    """Christmas Day: “iar” 34 times. Past the first in a paragraph, the thought starts a sentence of its own."""
    from apps.magazines import copy_editor
    text = "Ana râde, iar Mihai tace, iar copiii fug prin curte, iar câinele latră.\nBunica gătește, iar mama ajută."
    mended = copy_editor.unjoined(text, "ro")
    assert mended == "Ana râde, iar Mihai tace. Copiii fug prin curte. Câinele latră.\nBunica gătește, iar mama ajută."
    assert copy_editor.unjoined("Se uită iar la ea, iar el zâmbește, iar ea râde.", "ro") == "Se uită iar la ea, iar el zâmbește. Ea râde."
    assert copy_editor.unjoined(text, "en") == text


def test_titles_built_alike_and_a_leaned_on_word_go_back_and_the_note_reads_as_a_sentence():
    """Christmas Day: “Toți aproape”, “Copiii aproape”, “Toate aproape”; “sprijin” 16 times; “It the same headline”."""
    from apps.magazines import copy_editor
    texts = [("3:headline", "3", "headline", "Toți aproape"), ("6:headline", "6", "headline", "Copiii aproape"),
             ("8:headline", "8", "headline", "Ana și Mihai"), ("10:headline", "10", "headline", "Mihai și Ana"),
             ("12:headline", "12", "headline", "Toți aproape")]
    found = copy_editor.echoes(texts, "Ana și Mihai", "ro")
    assert "built like the headline “toți aproape”" in found["6:headline"]
    assert found["12:headline"].startswith("repeats the headline") and "8:headline" not in found and "10:headline" not in found
    assert any(name == "sprijin" for name, *_ in copy_editor.TICS["ro"])


def test_a_red_thread_that_stated_what_nobody_supplied_is_asked_for_once_more(monkeypatch, db, issue):
    from apps.analysis.schema import Angle, Plan
    answers = [Plan(thread="Unchiul Mircea vine mereu din Paris cu daruri", angles=[Angle(page=4, angle="Copiii se strâng lângă brad")]),
               Plan(thread="Copiii se strâng mereu lângă cei mari", angles=[])]
    asked = []
    monkeypatch.setattr(writer, "_ask", lambda issue_, system, data, *a: asked.append(data) or answers[len(asked) - 1])
    monkeypatch.setattr(writer, "verified", lambda text, sources, language="en": "" if "Paris" in text else text)
    plan = writer.plan_story(issue, [{"page": 4, "texts": ["headline"], "pictures": [{"seen": "children by a tree"}]}])
    assert len(asked) == 2 and "said what no picture" in asked[1]["note"]
    assert plan == {"thread": "Copiii se strâng mereu lângă cei mari", "angles": {4: "Copiii se strâng lângă brad"}}
