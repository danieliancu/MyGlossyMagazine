"""What to check before printing, as the server sees it: stable findings per place, which the editor's ⚠ list groups under
its four labels (Photos, Text, Story, Saving). Photo findings come from the print sizes (services.sharpness_of and the
missing originals), text findings from the words' sources (binding.py) and from what does not fit. A finding is worked out
again after every change, so one that is resolved disappears and none is listed twice."""
from . import binding

# why a text is to be looked at again, in the words the editor shows beside it
REASONS = {
    "photo_gone": "This text was written for a photo that is no longer on this page. Check that it still fits the photos here.",
}


def text_findings(unit, content):
    """{slot: {"id", "reason", "words"}} for the texts of this page to review."""
    return {slot: {"id": f"text:{unit.pk}:{slot}:{reason}", "reason": reason, "words": REASONS.get(reason, REASONS["photo_gone"]),
                   "ours": content.sources[slot].origin == "ours"}
            for slot, reason in binding.to_review(content).items() if content.texts.get(slot)}
