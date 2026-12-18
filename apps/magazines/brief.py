"""What the AI cannot see in the photographs: a few questions before it writes, all of which may be skipped.

It must never invent names, places, dates or occasions, so what is answered here is the only way they get into the texts.
"""
LONGEST = 300

# "alone": the one choice that rules the others out; the others of that question can be combined. Without it, one choice only.
QUESTIONS = [
    {"id": "occasion", "ask": "What was it?", "choices": ["A trip", "A celebration", "A day out", "A year of us"],
     "more": "Or in your own words: Emma's 40th birthday"},
    {"id": "people", "ask": "Who is in it?", "choices": ["Just me", "The two of us", "Family", "Friends"], "alone": "Just me",
     "more": "Names the story may use: my sister Anna, Tom and our dog Max"},
    {"id": "where_and_when", "ask": "Where and when was it?", "choices": [], "more": "A town, a region or a country, and a month or a year"},
    {"id": "must_tell", "ask": "Which moment must not be missing?", "choices": [], "more": "Something that happened, or something somebody said"},
    {"id": "mood", "ask": "How should it sound?", "choices": ["Warm", "Funny", "Calm", "Adventurous"], "more": ""},
]


def answers(post):
    """{question: answer} from the form, without what was skipped."""
    found = {}
    for q in QUESTIONS:
        chosen = [c for c in q["choices"] if c in post.getlist(q["id"])]
        if q.get("alone") in chosen:
            chosen = [q["alone"]]
        elif "alone" not in q:
            chosen = chosen[:1]
        more = " ".join(post.get(f"{q['id']}_more", "").split())[:LONGEST] if q["more"] else ""
        if text := ": ".join(t for t in (", ".join(chosen), more) if t):
            found[q["id"]] = text
    return found


def filled(brief):
    """The questions with what was answered before."""
    rows = []
    for q in QUESTIONS:
        value = (brief or {}).get(q["id"], "")
        chosen, _, told = value.partition(": ")
        chosen = chosen.split(", ")
        if not all(c in q["choices"] for c in chosen):
            chosen, told = [], value
        rows.append(q | {"chosen": chosen, "told": told})
    return rows


def own_words(brief):
    """What the user typed, without the choices: those are in English, whatever the language of the magazine."""
    found = []
    for q in QUESTIONS:
        chosen, colon, more = brief.get(q["id"], "").partition(": ")
        if not all(c in q["choices"] for c in chosen.split(", ")):
            more = brief.get(q["id"], "")
        if more:
            found.append(more)
    return found
