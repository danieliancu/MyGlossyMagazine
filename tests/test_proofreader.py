"""The Proofreader (v1.2): the owner's names spelled their way in our words, and every text bound to the photos it was
written from."""
from apps.magazines.proofreader import names, spelled


def test_a_name_one_letter_away_is_the_owners_name():
    owned = names("Ana and Mihai, married at the old mill in Sibiu")
    assert spelled("Anna and Mihail danced until Sibiu slept.", owned) == "Ana and Mihai danced until Sibiu slept."


def test_other_words_stay_as_they_are():
    owned = names("Ana and Mihai")
    assert spelled("And then Mihai laughed. Anyone could see it.", owned) == "And then Mihai laughed. Anyone could see it."
    assert spelled("Anna came.", set()) == "Anna came."


def test_a_word_with_a_capital_letter_is_not_a_name():
    owned = names("Andreea, Emma, Lena, Dan, 14 June 2026")
    assert "June" not in owned
    for right in ("Mâna Andreei tremura.", "Emmas Tag", "In Lenas Kleid", "And then Dana sang with Dane.", "Later, Jane came with May."):
        assert spelled(right, owned) == right
    assert spelled("Then Andrea and Lenna sang.", owned) == "Then Andreea and Lena sang."


def test_at_the_start_of_a_sentence_only_a_doubled_letter_is_a_slip():
    owned = names("Mara, Ana, Mihai")
    assert spelled("Marea era liniștită. „Marea” lor zi.", owned) == "Marea era liniștită. „Marea” lor zi."
    assert spelled("Anna râde. Atunci Mihei plânge.", owned) == "Ana râde. Atunci Mihai plânge."


def test_what_the_owner_wrote_elsewhere_is_right_too():
    assert spelled("Then Marina and Mariia sang.", names("Maria"), said="Maria la Marina") == "Then Marina and Maria sang."


def test_only_the_names_that_were_asked_for_count():
    """The title and the story of the owner hold other words with a capital letter: no name is made of them."""
    from types import SimpleNamespace as Thing

    from apps.magazines import brief
    issue = Thing(brief={"about": "Our Wedding", "details": "Ana, Sibiu"}, edits={"told": {"*": [{"id": "1", "text": "We call her Nana."}]}})
    assert names(" ".join([brief.pillars(issue.brief)["details"], *brief.names(issue.edits)])) == {"Ana", "Sibiu", "Nana"}
