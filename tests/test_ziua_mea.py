"""What the owner found in "Ziua mea", 31 December 2026: a bar that went back, English left on a Romanian cover, rounded cards."""
from types import SimpleNamespace

import pytest

from apps.analysis import writer
from apps.jobs.models import Job
from apps.jobs.runner import Context
from apps.layouts import registry, rules
from apps.layouts.schema import Content, PhotoPlacement
from apps.magazines import looks
from apps.magazines.languages import get_language, languages
from apps.newsroom import team
from tests.test_texts import cover, made


def test_the_bar_is_as_long_as_the_work_and_never_goes_back(db):
    at = team.shares(8, 12, True)
    assert [at[n] for n in team.STAGES] == sorted(at[n] for n in team.STAGES) and at["end"] == 1
    assert 0.4 < at[team.DRAWING] - at[team.PLANNING] < 0.6             # the writing: half of the time, half of the bar
    assert team.shares(8, 12, False)[team.DRAWING] == team.shares(8, 12, False)[team.PLANNING]
    job = Job.objects.create(kind="build")
    ctx = Context(job)
    seen = []
    for name, f in ((team.WRITING, 0.5), (team.POLISHING, 0.4), (team.DRAWING, 0.8)):
        ctx.stage(name, f)
        job.refresh_from_db()
        seen.append((job.stage, job.progress))
    assert seen == [(team.WRITING, 0.5), (team.POLISHING, 0.5), (team.DRAWING, 0.8)]


def test_a_magazine_being_made_only_goes_forward(client, db, monkeypatch):
    seen, real = [], Context.stage

    def stage(self, name, fraction=0.0, message=""):
        real(self, name, fraction, message)
        seen.append((name, fraction, self._top))
    monkeypatch.setattr(Context, "stage", stage)
    made(client, 12, look="birthday", language="ro", story="1")
    assert [top for *_, top in seen] == sorted(top for *_, top in seen)
    writing = [f for name, f, _ in seen if team.PARTS.get(name) == team.PLANNING]
    assert max(writing) - min(writing) > 0.3 and [f for n, f, _ in seen if n == team.DRAWING][0] >= max(writing)


@pytest.mark.parametrize("answer", ["nothing", "wide", "error", "no story"])
@pytest.mark.parametrize("look", ["birthday", "wedding"])
def test_no_english_is_ever_left_on_a_cover_in_another_language(client, db, monkeypatch, answer, look):
    def write(issue, places, *a, **k):
        if answer == "error":
            raise writer.ProviderError("down")
        return {p["key"]: "Împreună" for p in places} if answer == "wide" else {}
    monkeypatch.setattr(writer, "write_story", write)
    _, content = cover(made(client, 12, look=look, language="ro", **({} if answer == "no story" else {"story": "1"})))
    english = {t for t in looks.cover_words(look).values() if any(c.isalpha() for c in t) and "{date}" not in t}
    assert not english & {*content.texts.values(), *content.placeholder.values()}
    slots = {s for s, t in looks.cover_words(look).items() if t and s in registry.get_template(content.template_id).text_slots}
    assert all(content.texts.get(s) for s in slots)
    if answer == "wide" and "teaser_one" in slots:      # one of Wedding's covers has no such place; a hair wider than "A year in pictures" was, and it stands well there
        assert content.texts["teaser_one"] == "Împreună"


def test_every_language_has_a_line_for_every_place_of_every_cover():
    for lang in set(languages()) - {"en"}:
        for slug in looks.looks():
            words, theirs = looks.cover_words(slug), looks.cover_words(slug, lang)
            assert not [s for s, t in words.items() if any(c.isalpha() for c in t) and (not theirs[s] or theirs[s] == t)], (lang, slug)
        said = [w.lower() for t in languages()[lang].cover.values() for w in t.replace(",", "").split() if len(w) > 4]
        assert len(said) == len(set(said)), lang          # each word once on a cover


def test_the_lines_of_every_language_stand_whole_in_their_places():
    from apps.layouts.resolver import Setting, resolve
    from apps.magazines.composer import stays_inside
    wrong = []
    for slug in looks.looks():
        for template_id in looks.own_covers(slug):
            template = registry.get_template(template_id)
            setting = Setting(looks.looks()[slug]["design"], title="Ziua mea", masthead=looks.masthead(slug), look=slug)
            for lang in set(languages()) - {"en"}:
                texts = {s: x for s, x in looks.cover_words(slug, lang).items() if s in template.text_slots and x and "{date}" not in x}
                content = Content(template_id=template_id, role="cover", texts=texts)
                wrong += [(template_id, lang, s, x) for s, x in texts.items() if not stays_inside(content, setting, 1, s, x)]
                wrong += [(template_id, lang, "crowded", s) for s in resolve(content, setting, 1).crowded]
    assert not wrong


def test_birthday_has_no_rounded_card_and_its_words_stand_at_the_foot():
    for template_id in looks.own_layouts("birthday"):
        assert not [e.id for e in registry.get_template(template_id).elements if getattr(e, "radius_mm", 0)], template_id
    garden = registry.get_template("birthday_garden")
    left, right = garden.element("panel_title"), garden.element("panel_body")
    assert (left.frame_mm.y, left.frame_mm.h) == (right.frame_mm.y, right.frame_mm.h) and left.frame_mm.w == right.frame_mm.w
    assert left.bleed_edges == ["left"] and left.frame_mm.x == 0 and right.bleed_edges == ["right"] and right.frame_mm.right == 420


def test_the_subheads_of_birthday_are_bold_and_red_and_its_standfirst_in_the_reading_face_in_ink():
    from apps.layouts.resolver import Setting, resolve
    said = rules.typography("birthday")
    assert said.crosshead.font.endswith("-Bold") and said.subtitle.font == rules.rules().faces.text_serif
    content = Content(template_id="birthday_garden", role="story", texts={
        "standfirst": "A long table under the lights.", "body": "A table in the garden, for twelve.\n## How it was\nTwenty-six came."})
    drawn = {e.slot: e for e in resolve(content, Setting("birthday", look="birthday"), 4).elements if e.type == "text"}
    assert drawn["body"].head.color == said.crosshead.color == "#C8102E" and drawn["body"].color != "#C8102E"
    assert drawn["standfirst"].size_pt == 17.5 and drawn["standfirst"].color == drawn["body"].color


def test_the_back_of_birthday_closes_with_words_centred_on_a_card_at_the_foot():
    back = registry.get_template("birthday_back")
    assert rules.audit(back, "birthday") == [] and rules.audit(registry.get_template("birthday_garden"), "birthday") == []
    card = back.element("panel").frame_mm
    assert abs(card.x + card.right - 210) < 0.1 and card.y > 200
    beside = back.model_copy(update={"elements": [e.model_copy(update={"align": "left"}) if e.id == "line" else e for e in back.elements]})
    assert [f[0] for f in rules.audit(beside, "birthday")] == ["line"]          # only what is centred is free of the columns


def test_the_last_photograph_of_birthday_stands_in_a_generous_white_with_the_party_things_coming_out_from_under_it():
    back = registry.get_template("birthday_back")
    table, photo = back.element("table"), back.element("hero").frame_mm
    assert back.background == "paper" and min(photo.x, photo.y, 210 - photo.right, 297 - photo.bottom) >= rules.FRAMED_MM
    assert back.elements[0].id == "table" and set(table.bleed_edges) == {"top", "right", "bottom", "left"}       # under the photograph, out to the cut
    moved = back.element("hero").model_copy(update={"frame_mm": photo.model_copy(update={"x": photo.x + 6})})
    aside = back.model_copy(update={"elements": [moved if e.id == "hero" else e for e in back.elements]})
    assert ("hero", "columns") in [f[:2] for f in rules.audit(aside, "birthday")]        # only one framed evenly is free of the columns


def test_the_contents_of_birthday_stand_on_white_that_grows_with_the_list_and_a_long_list_takes_the_place_of_the_photograph_under_it():
    from apps.layouts.resolver import Setting, resolve
    from apps.layouts.schema import Content
    from apps.magazines import looks
    template = registry.get_template("birthday_contents")
    assert template.element("table").src == registry.get_template("birthday_back").element("table").src        # the same things under both

    def drawn(chapters):
        setting = Setting("birthday", title="Ana", look="birthday", masthead=looks.masthead("birthday"),
                          contents=[(f"Chapter {k}", 4 + 2 * k, "A few words.") for k in range(chapters)],
                          inside=[(4 + 2 * k, f"p{k}", 0, False) for k in range(9)])
        return {e.id if e.type != "image" else e.slot: e for e in resolve(Content(template_id="birthday_contents", role="letter"), setting, 3).elements}
    usual, long = drawn(4), drawn(5)
    white, more = usual["panel_list"].frame_mm, long["panel_list"].frame_mm
    assert usual["repeat_one"].frame_mm.y > white.bottom + 5 and "repeat_one" not in long
    assert more.h - white.h == template.element("list_one").row_mm and drawn(7)["panel_list"].frame_mm.bottom <= 297 - 5
    assert "panel_list" not in drawn(0)


def test_birthday_has_a_second_cover_with_its_title_large_at_the_foot_and_only_the_right_column(client, db):
    from apps.magazines import services
    issue = made(client, 12, look="birthday", language="ro")
    unit, content = cover(issue)
    offered = services.arrangements(issue, unit_like(content))
    assert [a["value"] for a in offered] == ["birthday_cover", "birthday_cover_low", "birthday_cover_name", "birthday_cover_side"] and offered[1]["name"] == "Big title at the bottom"
    services.set_arrangement(issue, unit, "birthday_cover")      # the photograph may have chosen another
    unit, content = cover(issue)
    first = {e["slot"]: e for e in unit.instance["elements"] if e["type"] == "text"}
    services.set_arrangement(issue, unit, "birthday_cover_low")
    unit, content = cover(issue)
    drawn = {e["slot"]: e for e in unit.instance["elements"] if e["type"] == "text"}
    title, under = drawn["headline"], drawn["subtitle"]
    assert content.template_id == "birthday_cover_low" and title["size_pt"] > 1.5 * first["headline"]["size_pt"]
    assert title["align"] == "center" and title["frame_mm"]["y"] > 200 and under["frame_mm"]["y"] > title["frame_mm"]["y"]
    assert {s for s in drawn if s.startswith("teaser")} == {f"teaser_{n}{x}" for n in ("one", "two", "five") for x in ("", "_note")}
    assert content.texts["teaser_four"]                 # the left column's words wait for the first cover


def unit_like(content):
    return SimpleNamespace(content=content.model_dump(mode="json"))


@pytest.mark.parametrize("language, details, copy, who", [
    ("ro", "Ziua mea petrecuta la un bar si acasa, ma numesc Teodora, s-a intampla in 4 septembrie anul asta", "", "Teodora"),
    ("ro", "La mine acasă, ziua Teodorei, 30 de ani, cu toți colegii de muncă", "", "Teodora"),
    ("ro", "ziua lui Andrei, la Brașov", "", "Andrei"),
    ("ro", "Ziua de naștere a fost acasă, în Galați, pe 3 mai", "", ""),
    ("ro", "Ziua Mariei și tortul", "", "Maria"),
    ("ro", "Ana, 5 ani, Cluj", "", "Ana"),
    ("ro", "acasă, cu toți ai mei", "", ""),
    ("en", "Emma's birthday in London, 4 June", "", "Emma"),
    ("en", "We were in Paris for the birthday of Jack", "", "Jack"),
    ("fr", "L'anniversaire de Camille, à Lyon", "", "Camille"),
    ("de", "Geburtstag von Jonas in Berlin", "", "Jonas"),
    ("es", "El cumpleaños de Lucía en Madrid", "", "Lucía"),
    ("en", "", "", "")])
def test_the_name_on_the_cover_is_the_one_the_owner_gave_or_none(language, details, copy, who):
    from apps.magazines.brief import person
    issue = SimpleNamespace(language=language, brief={"details": details} if details else {}, edits={}, copy={"a": copy} if copy else {})
    assert person(issue) == who


@pytest.mark.parametrize("details, who", [("ziua Teodorei, acasă", "Teodora"), ("", "")])
def test_the_third_cover_has_a_name_drawn_by_hand_and_a_made_up_one_is_never_printed(client, db, details, who):
    from apps.magazines import services
    issue = made(client, 12, look="birthday", language="ro")
    type(issue).objects.filter(pk=issue.pk).update(brief={"details": details} if details else {})
    issue.refresh_from_db()
    services.set_arrangement(issue, cover(issue)[0], "birthday_cover_name")
    unit, content = cover(issue)
    drawn = {e["slot"]: e for e in unit.instance["elements"] if e["type"] == "text"}
    name, under, title = drawn["person"], drawn["person_note"], drawn["headline"]
    assert content.texts.get("person", "") == who and name["font"] == "LuxuriousScript-Regular" and name["text"] == (who or "Maria")
    assert bool(name["sample"]) == (not who)            # faded: the print file has no samples
    assert title["frame_mm"]["y"] < name["frame_mm"]["y"] < under["frame_mm"]["y"] and under["text"] == "În rolul principal"
    if not who:
        services.without_placeholders(issue, units := [unit])
        assert not [e for e in units[0].instance["elements"] if e.get("slot") == "person"]


def test_the_fourth_cover_has_its_title_alone_in_the_middle_of_the_height_and_two_titles_at_the_foot_on_the_right(client, db):
    from apps.magazines import services
    issue = made(client, 12, look="birthday", language="ro")
    services.set_arrangement(issue, cover(issue)[0], "birthday_cover_side")
    unit, content = cover(issue)
    drawn = {e["slot"]: e for e in unit.instance["elements"] if e["type"] == "text"}
    place = lambda s: drawn[s]["frame_mm"]
    title = place("headline")
    assert title["x"] < 20 and abs(title["y"] + title["h"] / 2 - 148.5) < 0.1 and "subtitle" not in drawn
    assert {s for s in drawn if s.startswith("teaser")} == {"teaser_one", "teaser_one_note", "teaser_two", "teaser_two_note"}
    assert place("teaser_one")["y"] > title["y"] + title["h"] and place("teaser_one")["x"] > 140
    assert abs(place("teaser_two_note")["y"] + place("teaser_two_note")["h"] - 284) < 0.1
    rule = next(e for e in unit.instance["elements"] if e["type"] == "rule")["frame_mm"]
    assert rule["h"] == 0.5 and place("teaser_one_note")["y"] < rule["y"] < place("teaser_two")["y"]


@pytest.mark.parametrize("look, layout", [("wedding", "wedding_cover"), ("birthday", "birthday_cover"), ("birthday", "birthday_cover_low"),
                                          ("birthday", "birthday_cover_name"), ("birthday", "birthday_cover_side")])
def test_the_line_under_the_name_is_the_same_in_every_collection_as_at_wedding(look, layout):
    from apps.layouts.resolver import Setting, resolve
    from apps.layouts.schema import Content
    from apps.magazines import looks
    content = Content(template_id=layout, role="cover", texts={"masthead": "Anna", "issue_label": "Decembrie 2026"})
    page = resolve(content, Setting(look, title="Anna", masthead=looks.masthead(look)), 1)
    drawn = {e.slot: e for e in page.elements if e.type == "text"}
    name, line = drawn["masthead"], drawn["issue_label"]
    stands = name.frame_mm.bottom - name.descent * name.size_pt * 25.4 / 72
    assert line.font == registry.EDITION["font"] and line.size_pt == 12
    assert abs(line.frame_mm.y - stands - 0.252 * name.size_pt * 25.4 / 72 - 0.8) < 0.1


@pytest.mark.parametrize("layout", ["birthday_cover", "birthday_cover_low", "wedding_cover", "wedding_cover_right"])
def test_the_frame_of_an_empty_line_under_the_name_stands_where_the_line_will(layout):
    from apps.layouts.resolver import Setting, empty_place, resolve
    look, line = layout.split("_")[0], registry.get_template(layout).element("issue_label")
    for title in ("Birthday", "Jo", "Maggie and George"):
        page = lambda **texts: resolve(Content(template_id=layout, role="cover", texts={"masthead": title} | texts),
                                       Setting(look, title=title, masthead=looks.masthead(look)), 1)
        without, written = page(), next(e for e in page(issue_label="Decembrie 2026").elements if getattr(e, "slot", "") == "issue_label")
        assert not [e for e in without.elements if getattr(e, "slot", "") == "issue_label"]
        place, real = empty_place(line, without), written.frame_mm
        assert abs(place.y - real.y) < 0.05 and abs(place.h - real.h) < 0.2 and place.x == real.x


@pytest.mark.parametrize("language", list(languages()))
def test_the_back_of_birthday_wishes_a_happy_birthday_in_every_language_on_one_line(language):
    from apps.layouts.resolver import Setting, resolve
    from apps.layouts.schema import Content
    from apps.magazines import looks
    wish = get_language(language).label(registry.get_template("birthday_back").element("headline").default_text)
    assert (wish == "Happy Birthday!") == (language == "en")
    page = resolve(Content(template_id="birthday_back", role="back", texts={"headline": wish}),
                   Setting("birthday", title="Ana", look="birthday", masthead=looks.masthead("birthday")), 12)
    assert not next(e for e in page.elements if getattr(e, "slot", "") == "headline").overflow


def test_the_party_things_of_birthday_are_photographed_lie_under_the_photographs_and_take_turns(client, db):
    toast = registry.get_template("birthday_toast")
    place, order = toast.element("party"), [e.id for e in toast.elements]
    assert place.pool and all(order.index("party") < order.index(i) for i in ("hero", "a", "b"))
    assert place.frame_mm.y < toast.element("a").frame_mm.bottom and place.frame_mm.right > toast.element("b").frame_mm.x
    pages = [SimpleNamespace(content=Content(template_id="birthday_toast")) for _ in range(3)]
    looks.dress_accessories(pages, "birthday")
    assert [p.content.art["party"] for p in pages] == ["birthday_present.png", "birthday_cup.png", "birthday_shower.png"]


def test_the_titles_of_birthday_are_narrow_capitals_that_open_for_the_marks_and_its_captions_lean():
    from apps.layouts.resolver import Setting, resolve
    def drawn(words, page="birthday_night"):
        content = Content(template_id=page, role="story", texts={"headline": words, "caption_b": "Cheers."}, photos={"b": PhotoPlacement(asset_id="x")})
        return {e.slot: e for e in resolve(content, Setting("birthday", look="birthday"), 4).elements if e.type == "text"}
    plain, marked = drawn("A night to remember"), drawn("O noapte de ținut minte")
    title = plain["headline"]
    assert title.text == "A NIGHT TO REMEMBER" and title.size_pt == 68 and title.font.startswith("NotoSerifDisplay")
    assert title.leading_pt / title.size_pt < 0.9 < 1 < marked["headline"].leading_pt / marked["headline"].size_pt      # the comma of the Ț does not touch
    assert plain["caption_b"].font == "SourceSerif4-Italic" and plain["caption_b"].size_pt == 8
