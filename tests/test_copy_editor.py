"""The Copy Editor (v1.2): what a reader would notice twice is found without AI, and only the later text is sent back."""
from apps.magazines.copy_editor import AT_MOST, echoes


def test_two_texts_that_begin_alike_send_back_only_the_later_one():
    found = echoes([("a", "2:body", "article body", "Morning light falls across the long table and the chairs."),
                    ("b", "4:body", "article body", "Morning light falls on the garden where the band will play.")])
    assert list(found) == ["b"] and "begins like" in found["b"]


def test_paragraphs_of_one_article_may_read_on_from_each_other_but_never_open_alike():
    assert not echoes([("a:0", "2:body", "body, paragraph 1 of 2", "Morning light falls across the long table today."),
                       ("a:1", "2:body", "body, paragraph 2 of 2", "By noon the long table today had room for everyone.")])
    assert echoes([("a:0", "2:body", "body, paragraph 1 of 2", "Morning light falls across the long table today."),
                   ("a:1", "2:body", "body, paragraph 2 of 2", "Morning light falls across the long table again.")]) == {"a:1": "begins like another text"}


def test_the_same_headline_on_two_pages():
    found = echoes([("a", "2:headline", "article headline", "Under the old trees"),
                    ("b", "6:headline", "article headline", "Under the old trees")])
    assert list(found) == ["b"] and "headline" in found["b"]


def test_a_turn_of_phrase_used_twice_but_the_owners_names_may_come_back():
    found = echoes([("a", "2:body", "article body", "The guests watched the copper lanterns swaying above every table."),
                    ("b", "4:body", "article body", "Later still, those copper lanterns swaying gave the dancers their light.")])
    assert list(found) == ["b"] and "copper lanterns swaying" in found["b"]
    named = [("a", "2:body", "article body", "Everyone remembers Maria Popescu Vasile laughing near the gate."),
             ("b", "4:body", "article body", "Nobody forgot how Maria Popescu Vasile danced until dawn.")]
    assert echoes(named) and not echoes(named, owned="Maria Popescu Vasile")


def test_at_most_a_few_texts_are_sent_back():
    texts = [(str(i), f"{i}:headline", "headline", "Under the old trees") for i in range(20)]
    assert len(echoes(texts)) == AT_MOST


def test_the_words_of_a_report_are_sent_back_in_the_magazines_language():
    found = echoes([("a", "4:body", "article body", "La poartă, ceainăria face parte din drumul fiecărei dimineți."),
                    ("b", "6:body", "article body", "Cutiile de cafea stau pe rafturi, cu etichetele spre stradă.")], "", "ro")
    assert list(found) == ["a"] and "face parte din" in found["a"] and found["a"].count(":") == 1


def test_a_word_on_a_fourth_page_is_one_image_leaned_on_but_names_and_little_words_are_not():
    texts = [("a", "4:body", "body", "La Dar El Bacha, ornamentele deschid o altă scară a plimbării prin Medina."),
             ("b", "6:body", "body", "Printre cafenele, fiecare trecere schimbă scara străzii, spre Medina."),
             ("c", "8:body", "body", "Firele colorate dau două scări ale lucrului atent, spre Medina, printre degete."),
             ("d", "10:tip", "tip", "De la raft la podea, geometria schimbă scara decorului, fiecare colț din Medina."),
             ("e", "10:body", "body", "Pe aceeași pagină, scara revine fără să mai fie trimisă înapoi, spre Medina.")]
    found = echoes(texts, "Traveller", "ro")
    assert list(found) == ["d"] and "scara" in found["d"] and "3 other pages" in found["d"]


def test_a_badge_that_speaks_to_the_reader_is_sent_back_even_when_short():
    found = echoes([("t", "3:tip", "letter tip", "Pentru voi, drumul prin Medina pornește de la Le Jardin Secret"),
                    ("u", "10:tip", "closing tip", "Dalele în carouri au fost puse de mână, una câte una"),
                    ("h", "3:tip_title", "letter tip title", "Pentru voi")], "", "ro")
    assert list(found) == ["t"] and "speaks to the reader" in found["t"]


def test_a_word_said_a_third_time_on_one_spread_and_an_empty_formula_are_sent_back_once():
    """My Wedding, pages 4-5: "grija" three times across the standfirst and the article, and a list that tells nobody."""
    from apps.magazines import copy_editor
    standfirst = "Mama și tata i-au pregătit părul după tradiție; de acolo, grija trece în mâinile celor doi"
    body = ("Mai întâi, părinții îi potrivesc părul și voalul, iar grija lor se vede în fiecare gest. Apoi grija trece mai "
            "departe. În jur, cineva aranjează, cineva așteaptă, cineva privește.")
    sent = copy_editor.echoes([("a", "4:standfirst", "opener standfirst", standfirst), ("b", "4:body", "opener body", body)], "My Wedding", "ro")
    assert set(sent) == {"b"} and "“grija” a third time" in sent["b"]
    assert copy_editor.flat(body, "ro").startswith("cineva aranjează")
    assert copy_editor.flat("Nu e nevoie de multe ca să vezi asta.", "ro") == "nu e nevoie de multe"
    # the same word on three different spreads is not this note
    apart = copy_editor.echoes([(k, f"{k}:body", "story body", "Grija părinților se vede de aproape, la fiecare pas.") for k in "123"], "", "ro")
    assert not any("third time" in why for why in apart.values())
