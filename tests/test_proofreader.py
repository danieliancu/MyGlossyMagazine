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
