"""What the AI cannot see in the photographs: a few questions before it writes, all of which may be skipped.

It must never invent names, places, dates or occasions, so what is answered here is the only way they get into the texts.
"""
LONGEST = 300

QUESTIONS = [
    {"id": "occasion", "ask": "What was it?", "choices": ["A trip", "A celebration", "A day out", "A year of us"],
     "more": "Or in your own words: Emma's 40th birthday"},
    {"id": "people", "ask": "Who is in it?", "choices": ["Just me", "The two of us", "Family", "Friends"],
     "more": "Names the story may use: my sister Anna, Tom and our dog Max"},
    {"id": "where_and_when", "ask": "Where and when was it?", "choices": [], "more": "A town, a region or a country, and a month or a year"},
    {"id": "must_tell", "ask": "Which moment must not be missing?", "choices": [], "more": "Something that happened, or something somebody said"},
    {"id": "mood", "ask": "How should it sound?", "choices": ["Warm", "Funny", "Calm", "Adventurous"], "more": ""},
]


def answers(post):
    """{question: answer} from the form, without what was skipped."""
    found = {}
    for q in QUESTIONS:
        choice = post.get(q["id"], "")
        more = " ".join(post.get(f"{q['id']}_more", "").split())[:LONGEST] if q["more"] else ""
        if text := ": ".join(t for t in (choice if choice in q["choices"] else "", more) if t):
            found[q["id"]] = text
    return found
