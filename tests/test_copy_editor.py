"""The Copy Editor (v1.2): what a reader would notice twice is found without AI, and only the later text is sent back."""
from apps.magazines.copy_editor import AT_MOST, echoes


def test_two_texts_that_begin_alike_send_back_only_the_later_one():
    found = echoes([("a", "2:body", "article body", "Morning light falls across the long table and the chairs."),
                    ("b", "4:body", "article body", "Morning light falls on the garden where the band will play.")])
    assert list(found) == ["b"] and "begins like" in found["b"]


def test_paragraphs_of_one_article_may_read_on_from_each_other():
    assert not echoes([("a:0", "2:body", "body, paragraph 1 of 2", "Morning light falls across the long table today."),
                       ("a:1", "2:body", "body, paragraph 2 of 2", "Morning light falls across the long table again.")])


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
