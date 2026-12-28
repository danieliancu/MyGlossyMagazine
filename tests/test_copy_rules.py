"""Rules every magazine follows, whatever its look and language (Our Wedding, 28 December): the owner's names, place and
date are named, a word of meaning is not leaned on, an empty formula is found whatever form its verb takes, nobody is
called by how they look, a cover says each word once, a one-sentence line ends as every other, and a look keeps its own
back page."""
from apps.analysis import writer
from apps.magazines import brief, copy_editor
from apps.magazines.copy_editor import cover_repeats, echoes, flat, stranger, unnamed

from .conftest import work
from .test_acceptance import send, start, tiny, without_ai  # noqa: F401  (a fixture)
from .test_texts import cover, made


def test_the_names_place_and_date_are_each_a_thing_to_name():
    assert brief.landmarks({"details": "Teodora, Carlos, 24 septembre, Galați"}) == ["Teodora", "Carlos", "24 septembre", "Galați"]
    assert brief.landmarks({"details": "Ana and Mihai; Sibiu"}) == ["Ana", "Mihai", "Sibiu"]
    assert brief.landmarks({}) == []


def test_a_place_or_a_date_no_text_names_is_found_whatever_its_ending_or_language():
    things = ["Teodora", "24 septembre", "Galați"]
    assert unnamed(things, ["Teodora și Carlos, la Galați, pe 24 septembrie"]) == []
    assert unnamed(things, ["Teodora în grădina Galațiului"]) == ["24 septembre"]
    assert unnamed(things, ["Teodora"]) == ["24 septembre", "Galați"]


def test_empty_formulas_are_found_whatever_form_the_verb_takes():
    for text in ("Gestul nu cere vorbe mari, doar o mână pe umăr.", "Între ei nu era nevoie de mult atunci.",
                 "Buchetul trece dintr-o mână în alta prin grădină.", "În jur, fiecare își găsește rostul pe rând."):
        assert flat(text, "ro"), text
    assert flat("There was no need for words between them that day.", "en")
    assert not flat("Teodora ține buchetul aproape de piept.", "ro")


def test_nobody_is_called_by_how_they_look_or_where_they_stand():
    assert stranger("grija se vede în felul în care cealaltă femeie stă lângă ea", "ro") == "cealaltă femeie"
    assert stranger("Grija vine din partea unei femei care o cuprinde", "ro")
    assert stranger("The woman beside her fixes the veil.", "en")
    assert not stranger("Teodora și Carlos se privesc", "ro") and not stranger("Her aunt fixes the veil.", "en")
    found = echoes([("a", "4:body", "story body", "Grija se vede în felul în care cealaltă femeie stă lângă mireasă.")], "", "ro")
    assert "cealaltă femeie" in found["a"]


def test_a_word_said_all_through_the_magazine_is_sent_back_past_what_a_writer_would_use():
    texts = [(f"k{i}", f"{2 * i}:body", "story body", f"Mireasa ține buchetul în pagina {i}, cu prietenii în grădina mare.")
             for i in range(1, 9)]
    found = echoes(texts, "", "ro")
    assert any("already has" in why for why in found.values())
    assert "k1" not in found


def test_subheads_that_share_a_word_give_way_to_what_a_reader_minds_more():
    heads = [(f"h{i}", f"{2 * i}:body", "story body, subhead before part 2", f"Priviri {w}")
             for i, w in enumerate(["calde", "lungi", "blânde", "dulci", "clare", "line", "mari", "noi", "vechi", "repezi",
                                    "pline", "goale", "albe", "verzi", "roșii", "negre", "triste", "vesele", "târzii", "rare"], 1)]
    report = [("r", "60:body", "story body", "Nunta face parte din ziua lor și oferă o notă festivă grădinii.")]
    assert "r" in echoes(heads + report, "", "ro")


def test_a_cover_says_each_word_once():
    found = cover_repeats([("headline", "Sărut tandru"), ("subtitle", "Ziua împreună"), ("subtitle_more", "Toți aproape"),
                           ("teaser_one_note", "Un sărut, apoi zâmbete"), ("teaser_two", "Ai aproape")], "Our Wedding", "ro")
    assert set(found) == {"teaser_one_note", "teaser_two"} and "sărut" in found["teaser_one_note"]
    assert not cover_repeats([("headline", "Teodora și Carlos"), ("subtitle", "Carlos, apoi Teodora")], "Teodora Carlos", "ro")


def test_a_line_of_one_sentence_ends_as_every_other_wherever_it_was_written():
    assert writer.finish("Verighetele se așază pe mâini.", "nature standfirst") == "Verighetele se așază pe mâini"
    assert writer.finish("Ea râde", "nature body, paragraph 1 of 2") == "Ea râde."
    assert writer.finish("Prima frază. A doua.", "nature standfirst") == "Prima frază. A doua."
    assert "finish(text, p[\"kind\"])" in open(writer.__file__, encoding="utf-8").read()       # the Line Editor too


def test_the_rules_are_given_to_the_writer_before_a_word_is_written():
    prompt = writer.write_prompt("warm", "ro")
    assert "name_here" in prompt and "cealaltă femeie" in prompt and "twice at most" in prompt
    assert "section title names" in prompt


def test_the_first_article_names_who_where_and_when_and_the_copy_editor_asks_for_what_is_missing(client, db, monkeypatch):
    asked = []

    def write(issue, places, *a, **k):
        asked.append(places)
        return {p["key"]: ("Teodora și Carlos, într-o zi cu soare în grădina mare." if "paragraph" in p["kind"] else "Ziua lor")
                for p in places}
    monkeypatch.setattr(writer, "write_story", write)
    issue = made(client, look="wedding", language="ro", story="1", details="Teodora, Carlos, 24 septembre, Galați")
    named = [p for portion in asked for p in portion if p.get("name_here")]
    assert named and named[0]["name_here"] == ["Teodora", "Carlos", "24 septembre", "Galați"]
    assert "standfirst" in named[0]["kind"] or "paragraph" in named[0]["kind"]
    again = [p for portion in asked for p in portion if "does not name" in p.get("note", "")]
    assert again and "Galați" in again[0]["note"] and again[0]["key"] == named[0]["key"]      # asked once, where it belongs
    assert any("Not named anywhere" in f.get("reason", "") for f in issue.writing_failures)    # still missing: for admin


def test_the_copy_editor_reads_the_cover_once_and_a_word_said_twice_is_written_again(client, db, monkeypatch):
    fresh = iter(["Alfa", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel", "India", "Juliet", "Kilo", "Lima",
                  "Mike", "November", "Oscar", "Papa"])
    notes = []

    def write(issue, places, *a, **k):
        cover_ = [p for p in places if p["kind"].startswith("cover")]
        if not cover_:
            return {p["key"]: "Ziua" for p in places}
        notes.extend(p["note"] for p in cover_ if p.get("note"))
        return {p["key"]: next(fresh) if p.get("note") else "Sărut" for p in cover_}
    monkeypatch.setattr(writer, "write_story", write)
    issue = made(client, look="wedding", language="ro", story="1")
    _, content = cover(issue)
    lines = [content.texts[s] for s in issue.edits["cover_lines"]]
    assert notes and all("sărut" in n or "sample's words" in n for n in notes) and any("sărut" in n for n in notes)
    assert lines.count("Sărut") == 1                        # the first keeps it, the others were written again
    assert any(d[0] == "Copy Editor" and d[1] == "1" for d in issue.newsroom["desk"])


def test_a_looks_own_back_page_is_kept_whatever_the_photograph(client, db, monkeypatch):
    from apps.magazines import composer
    monkeypatch.setattr(composer, "unrest", lambda *a, **k: 9)       # every photograph busy under every word
    issue = made(client, look="wedding")
    back = issue.units.order_by("-first_page").first()
    assert back.content["template_id"] == "editorial_classic_wedding_back"


def test_subheads_and_the_letters_tip_are_lines_without_a_full_stop():
    assert writer.finish("Loc pentru toți.", "ceremony body, subhead before part 2") == "Loc pentru toți"
    assert writer.finish("Lângă foc.", "letter tip title") == "Lângă foc"
    assert writer.finish("O panglică roșie trece lângă șemineu.", "letter tip") == "O panglică roșie trece lângă șemineu"


def test_a_cover_line_that_says_the_magazines_name_is_asked_for_anew(client, db, monkeypatch):
    notes = []

    def write(issue, places, *a, **k):
        cover_ = [p for p in places if p["kind"].startswith("cover")]
        if not cover_:
            return {p["key"]: "Ziua" for p in places}
        notes.extend(p.get("note", "") for p in cover_ if p["key"] == "headline")
        return {p["key"]: ("Summer" if p["key"] == "headline" and not p.get("note") else "Ziua lor") for p in cover_}
    monkeypatch.setattr(writer, "write_story", write)
    issue = made(client, look="wedding", language="ro", story="1")
    assert any("magazine's name" in n for n in notes)
    assert cover(issue)[1].texts["headline"] != "The big day"


def test_a_subhead_inside_an_article_has_no_full_stop():
    assert writer.finish("Primul paragraf.\n## Loc pentru toți.\nAl doilea paragraf", "story body, paragraph 1 of 1") == \
        "Primul paragraf.\n## Loc pentru toți\nAl doilea paragraf."


def test_one_text_of_a_spread_at_most_goes_back_for_a_word_said_three_times():
    texts = [(f"p:{i}", "4:body", f"story body, paragraph {i + 1} of 6", f"Surorile stau lângă brad, iar surorile râd {w}.")
             for i, w in enumerate(["azi", "mult", "tare", "încet", "seara", "iar"])]
    found = echoes(texts, "", "ro")
    assert sum("third time" in why for why in found.values()) == 1


def test_a_badge_with_words_never_stands_without_its_title(client, db, monkeypatch):
    def write(issue, places, *a, **k):
        return {p["key"]: ("Un titlu mult prea lung pentru o bulină atât de mică" if p["kind"].endswith("tip title")
                           else "Ziua lor" if "paragraph" not in p["kind"] else "Teodora râde lângă brad.") for p in places}
    monkeypatch.setattr(writer, "write_story", write)
    issue = made(client, look="wedding", language="ro", story="1")
    badges = [(u.label, u.content["texts"]) for u in issue.units.all() if u.content.get("texts", {}).get("tip")]
    assert badges and all(texts.get("tip_title") for _, texts in badges), badges
    samples = {"Ce am reținut", "Detaliul", "What we kept"}               # the design's titles are only the editor's options
    assert not any(texts["tip_title"] in samples for _, texts in badges), badges


def test_the_empty_formulas_of_every_language_are_found_and_plain_sentences_are_not():
    """Christmas (28 December): "nu are nevoie de vorbe", "Nimeni nu pare să aibă nevoie", "își găsește locul" were left."""
    found = {
        "ro": ("Apropierea lor nu are nevoie de vorbe.", "Nimeni nu pare să aibă nevoie să le dea indicații.",
               "Lângă Nina, fiecare își găsește locul său.", "Nimeni nu trebuie să le spună unde să privească.",
               "Timpul pare să stea în loc lângă brad.", "Au parte de o seară de neuitat cu toții.",
               "Totul arată ca într-un basm de iarnă.", "Fotografia vorbește de la sine despre ei."),
        "en": ("Their closeness needs no words at all.", "Time seemed to stand still by the tree.",
               "It is a testament to their friendship.", "Every detail was chosen with love."),
        "fr": ("Le temps semble s'arrêter dans la salle.", "Cette photo parle d'elle-même ici.", "Des souvenirs inoubliables pour tous."),
        "de": ("Die Zeit scheint stillzustehen im Saal.", "Das Bild spricht für sich allein.", "Es war wie im Märchen für alle."),
        "es": ("El tiempo parece detenerse en la sala.", "La foto habla por sí sola aquí.", "Fue como en un cuento para todos."),
        "it": ("Il tempo sembra fermarsi nella sala.", "Non c'è bisogno di parole tra loro.", "Fu come in una favola per tutti."),
    }
    for language, texts in found.items():
        for text in texts:
            assert flat(text, language), (language, text)
    for language, text in (("ro", "Aida își face loc printre ele cu nerăbdare."), ("ro", "Mama o ține pe Nina lângă brad, la geam."),
                           ("en", "Ana laughed when the music started."), ("fr", "Ana rit quand la musique commence."),
                           ("de", "Ana lacht, als die Musik beginnt."), ("es", "Ana ríe cuando empieza la música."),
                           ("it", "Ana ride quando inizia la musica.")):
        assert not flat(text, language), (language, text)


def test_a_cover_says_short_words_once_too_and_holds_no_empty_formula():
    lines = [("headline", "Brațe calde"), ("subtitle", "Lângă familie"), ("one_note", "Un loc pentru cea mică"),
             ("two", "Lângă toate"), ("two_note", "Nina are loc printre cei dragi"), ("five_note", "Pentru Nina, fiecare își găsește rostul")]
    found = cover_repeats(lines, "Christmas Nina", "ro")
    assert "lângă" in found["two"] and "loc" in found["two_note"] and "își găsește rostul" in found["five_note"]
    assert "one_note" not in found and "headline" not in found       # "pentru", "cea" are joining words, said freely


def test_words_written_again_with_more_of_what_was_asked_away_give_way_to_the_earlier_ones():
    why = "uses “iar” again, as the magazine already has 13 times: say it another way"
    assert copy_editor.worse("Ana râde, iar Mihai tace, iar copiii fug.", "Ana râde, iar Mihai tace.", why, "ro")
    assert not copy_editor.worse("Ana râde. Mihai tace.", "Ana râde, iar Mihai tace.", why, "ro")
    assert not copy_editor.worse("Ana râde, iar Mihai tace.", "Ana râde, iar Mihai tace.", why, "ro")      # alike: the new stay
    assert copy_editor.worse("Surorile vin, surorile stau.", "Surorile vin.", "says “surori”, which the magazine already has 10 times", "ro")


def test_past_what_a_writer_would_use_a_joining_iar_starts_a_sentence_of_its_own():
    texts = [(f"k{i}", "Ana râde, iar Mihai tace.") for i in range(14)]
    changed = copy_editor.thinned(texts, "ro")
    assert len(changed) == 4 and all(t == "Ana râde. Mihai tace." for t in changed.values())
    assert set(changed) == {"k10", "k11", "k12", "k13"}                # the first ten keep theirs
    assert copy_editor.thinned([("k", "Ana rit, iar")] * 20, "fr") == {}


def test_a_year_typed_with_a_digit_too_many_is_read_as_the_year_it_can_only_be():
    assert brief.mended("Crăciun 20206", 2026) == "Crăciun 2026"
    assert brief.mended("Ana, Mihai, 14 June 2026", 2026) == "Ana, Mihai, 14 June 2026"
    assert brief.mended("tel 12345", 2026) == "tel 12345"
    assert brief.pillars({"details": "Nina, Crăciun 20206"})["details"].endswith(" 2026")
    assert "20206" not in " ".join(brief.landmarks({"details": "Nina, Crăciun 20206"}))


def test_the_writer_tells_the_names_in_a_sentence_and_romanian_in_good_agreement():
    text = open(writer.__file__, encoding="utf-8").read()
    assert "never the owner's list copied" in text and "„familia Laurei”" in text and writer.PROMPT_VERSION >= 17


def test_a_badge_with_no_words_loses_the_title_we_gave_it():
    from apps.layouts.schema import Content
    from apps.magazines import story

    class Page:
        texts = {"tip_title": "Titlu delicat", "tip": ""}
    content = Content.model_validate({"template_id": "editorial_classic_wedding_contents", "texts": {"tip_title": "Titlu delicat", "tip": ""}})
    assert story.badge_titles(content, None, 3, "editorial_classic") == ["tip_title"] and content.texts["tip_title"] == ""


def test_an_article_never_closes_on_the_title_of_a_part_that_is_not_there():
    from apps.magazines.composer import unhung
    assert unhung("Raluca desenează.\n## Creionul merge mai departe") == "Raluca desenează."
    assert unhung("Raluca desenează.\n## Creionul\nApoi colorează.") == "Raluca desenează.\n## Creionul\nApoi colorează."


def test_a_writer_that_did_not_answer_once_is_asked_again(monkeypatch):
    from apps.magazines import story
    monkeypatch.setattr(story, "RETRY_AFTER", 0)
    calls = []

    def work(requests):
        calls.append(1)
        if len(calls) == 1:
            raise writer.ProviderError("The outside service did not answer (APIConnectionError).")
        return {"k": "Ana râde."}
    assert story._outcome(work, []) == ({"k": "Ana râde."}, None) and len(calls) == 2


def test_the_rest_of_the_story_is_written_and_read_when_one_portion_gets_no_answer(client, db, monkeypatch):
    from apps.magazines import story
    monkeypatch.setattr(story, "RETRY_AFTER", 0)
    failed = []

    def write(issue, places, *a, **k):
        if not failed and any("paragraph" in p["kind"] for p in places):
            failed.append(1)
            raise writer.ProviderError("The outside service did not answer (APIConnectionError).")
        return {p["key"]: "Ziua lor" if "paragraph" not in p["kind"] else "Teodora râde lângă brad." for p in places}
    monkeypatch.setattr(writer, "write_story", write)
    issue = made(client, look="wedding", language="ro", story="1")
    assert failed                                       # one portion got no answer, and was asked again
    assert all(u.content.get("texts", {}).get("body") for u in issue.units.all() if "body" in u.content.get("placeholder", {}))


def test_a_cover_line_left_in_the_looks_language_is_asked_for_again(client, db, monkeypatch):
    notes = []

    def write(issue, places, *a, **k):
        cover_ = [p for p in places if p["kind"].startswith("cover")]
        if not cover_:
            return {p["key"]: "Ziua" for p in places}
        notes.extend(p.get("note", "") for p in cover_)
        # the first time, a line far too long for every teaser: none takes its place
        return {p["key"]: ("Ziua lor" if p.get("note") else "O linie mult prea lungă ca să încapă vreodată pe coperta aceasta mică")
                for p in cover_}
    monkeypatch.setattr(writer, "write_story", write)
    made(client, look="wedding", language="ro", story="1")
    assert any("sample's words in another language" in n for n in notes)


def test_a_list_of_somebody_and_somebody_else_is_found_across_sentences():
    assert flat("Toate au trecut prin mâinile lor: cineva a ales, cineva a tăiat. Altcineva a strâns hârtia.", "ro")
    assert not flat("Cineva a lăsat ușa deschisă. Mai târziu, Ana a închis-o și a pus masa pentru toți.", "ro")


def test_a_thing_called_an_object_and_a_person_called_an_adult_go_back():
    assert copy_editor.seen_by_a_machine("Raluca ține un obiect roșu în mână.", "ro") == "un obiect"
    assert copy_editor.seen_by_a_machine("Mâna unui adult vine peste pachete.", "ro") == "unui adult"
    assert copy_editor.seen_by_a_machine("Ana holds a red object.", "en") == "a red object"
    assert not copy_editor.seen_by_a_machine("Raluca ține o panglică roșie.", "ro")
    found = echoes([("k", "a", "body paragraph, paragraph 1 of 1", "Raluca ține un obiect roșu lângă brad, apoi râde.")], "", "ro")
    assert "machine describing a picture" in found["k"]


def test_of_two_covers_the_one_that_repeats_less():
    assert copy_editor.cover_echoes([("a", "Cu drag, acasă"), ("b", "Cu grijă, acasă")]) == 1
    assert copy_editor.cover_echoes([("a", "Cu drag, acasă"), ("b", "Daruri sub brad")]) == 0


def test_a_word_the_owner_gave_still_comes_once_on_a_cover_only_their_names_again():
    owned = "Copiii Rita, Vera, Nina. Mama - Laura, soțul Cosmin, căsătoriți din 2015. Un Crăciun acasă."
    lines = [("headline", "Fetele acasă"), ("subtitle", "Lângă cei dragi"), ("subtitle_more", "Surori, acasă")]
    assert "acasă" in copy_editor.cover_repeats(lines, owned, "ro")["subtitle_more"]           # Last Christmas
    assert copy_editor.cover_repeats([("headline", "Nina și Laura"), ("subtitle", "Laura, mereu aproape")], owned, "ro") == {}
    assert copy_editor.cover_echoes(lines, owned) == 1


def test_the_contents_first_part_carries_the_magazines_title_never_our_wedding(client, db, monkeypatch):
    issue = made(client, look="wedding", language="ro", title="Christmas Party")
    contents = [u.content["texts"] for u in issue.units.all() if "section_one" in u.content.get("texts", {})]
    assert contents and all(t["section_one"] == "Christmas Party" for t in contents), contents
