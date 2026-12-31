"""Lorem ipsum measures the places for words: how much fits there decides the layout and how long the story writes.
Where nobody has written yet it stands in the preview, faded and marked as a sample. It is never part of the print file."""
import re

HEADLINES = ["Lorem ipsum dolor sit amet", "Vestibulum ante ipsum", "Curabitur blandit tempus", "Aenean lacinia bibendum",
             "Praesent commodo cursus", "Nullam quis risus eget", "Maecenas faucibus mollis", "Integer posuere erat",
             "Donec sed odio dui", "Etiam porta sem malesuada", "Cras justo odio", "Morbi leo risus porta",
             "Duis mollis est commodo", "Sed posuere consectetur", "Nulla vitae elit libero"]
STANDFIRSTS = [
    "Cras mattis consectetur purus sit amet fermentum. Donec ullamcorper nulla non metus auctor fringilla.",
    "Vivamus sagittis lacus vel augue laoreet rutrum faucibus dolor auctor. Morbi leo risus porta.",
    "Aenean eu leo quam, pellentesque ornare sem lacinia quam venenatis vestibulum."]
CAPTIONS = ["Etiam porta sem malesuada magna.", "Nulla vitae elit libero, a pharetra augue.", "Donec id elit non mi porta gravida.",
            "Sed posuere consectetur est at lobortis.", "Duis mollis, est non commodo luctus.", "Fusce dapibus tellus ac cursus."]
QUOTES = ["Lorem ipsum dolor sit amet, consectetur adipiscing elit."]
BODY = [
    "Lorem ipsum dolor sit amet, consectetur adipiscing elit. Integer nec odio praesent libero, sed cursus ante dapibus "
    "diam. Sed nisi nulla quis sem at nibh elementum imperdiet. Duis sagittis ipsum praesent mauris.",
    "Fusce nec tellus sed augue semper porta. Mauris massa, vestibulum lacinia arcu eget nulla. Class aptent taciti "
    "sociosqu ad litora torquent per conubia nostra, per inceptos himenaeos. Curabitur sodales ligula in libero.",
    "Sed dignissim lacinia nunc. Curabitur tortor, pellentesque nibh. Aenean quam, in scelerisque sem at dolor. Maecenas "
    "mattis, sed convallis tristique sem. Proin ut ligula vel nunc egestas porttitor.",
    "Morbi lectus risus, iaculis vel, suscipit quis, luctus non, massa. Fusce ac turpis quis ligula lacinia aliquet. "
    "Mauris ipsum, nulla metus metus, ullamcorper vel, tincidunt sed, euismod in, nibh.",
    "Quisque volutpat condimentum velit. Class aptent taciti sociosqu ad litora torquent. Nam nec ante, sed lacinia urna "
    "non tincidunt mattis. Tortor neque adipiscing diam, a cursus ipsum ante quis turpis.",
    "Nulla facilisi. Ut fringilla, suspendisse potenti nunc feugiat mi a tellus consequat imperdiet. Vestibulum sapien, "
    "proin quam, etiam ultrices. Suspendisse in justo eu magna luctus suscipit.",
    "Sed lectus, integer euismod lacus luctus magna. Quisque cursus metus vitae pharetra auctor, sem massa mattis sem, at "
    "interdum magna augue eget diam. Vestibulum ante ipsum primis in faucibus orci luctus.",
    "Praesent blandit dolor. Sed non quam, in vel mi sit amet augue congue elementum. Morbi in ipsum sit amet pede "
    "facilisis laoreet. Donec lacus nunc, viverra nec, blandit vel, egestas et, augue.",
    "Vestibulum tincidunt malesuada tellus. Ut ultrices ultrices enim. Curabitur sit amet mauris morbi in dui quis est "
    "pulvinar ullamcorper. Nulla facilisi, integer lacinia sollicitudin massa.",
    "Cras metus. Sed aliquet risus a tortor, integer id quam. Morbi mi, quisque nisl felis, venenatis tristique, dignissim "
    "in, ultrices sit amet, augue. Proin sodales libero eget ante."]
# a place whose slot names no kind of ours takes the kind of its text style
BY_STYLE = {"chapter_title": "headline", "feature_headline": "headline", "standfirst": "standfirst", "pull_quote": "quote"}

# "person": a name that is nobody's, faded, so that one sees a name stands there: never printed (brief.person gives the real one)
COVER = {"person": "Maria", "person_note": "Sed do eiusmod tempor", "headline": "Lorem ipsum dolor sit amet", "subtitle": "Consectetur adipiscing elit, sed do eiusmod tempor",
         "subtitle_more": "Sed do eiusmod", "teaser_one": "Vestibulum ante ipsum", "teaser_two": "Curabitur blandit tempus", "number": "12",
         "teaser_three": "Aenean lacinia bibendum", "teaser_four": "Donec ullamcorper", "teaser_five": "Nullam quis risus",
         "teaser_one_note": "Etiam porta sem malesuada", "teaser_two_note": "Maecenas sed diam eget", "teaser_three_note": "Cras mattis consectetur",
         "teaser_four_note": "Morbi leo risus porta ac", "teaser_five_note": "Integer posuere erat a ante"}
LINE = "Lorem ipsum dolor sit amet, consectetur adipiscing elit."
SUBHEADS = ["Lorem ipsum", "Dolor sit amet", "Vestibulum ante", "Curabitur blandit", "Aenean lacinia", "Nullam quis"]
TIPS = ["Lorem ipsum dolor sit amet, consectetur adipiscing elit sed do.", "Vivamus sagittis lacus vel augue laoreet rutrum."]
# a short list: what it names, and beneath it what was told about it (apps/rendering/text.py HEAD marks the names)
GLANCE = "## Lorem\nIpsum dolor sit amet\n## Consectetur\nAdipiscing elit, sed do\n## Eiusmod\nTempor incididunt ut labore\n" \
         "## Magna\nAliqua ut enim ad minim\n## Veniam\nQuis nostrud exercitation"


class Filler:
    """Hands out placeholder words so that neighbouring pages do not repeat each other."""

    def __init__(self, cover=None):
        self.used = {}
        self.cover = COVER | (cover or {})      # a look may have words of its own for the cover

    def next(self, name, pool):
        n = self.used[name] = self.used.get(name, -1) + 1
        return pool[n % len(pool)]

    def words_for(self, slot, role, heads=0, style=""):
        """`heads`: running text with this many subheads, spread evenly between its paragraphs. `style`: the text style of
        the place, which names its kind where its slot does not (a "title" set as a chapter title is a headline)."""
        if role == "cover":
            return self.cover.get(slot, "")
        if not slot.startswith("caption_"):
            slot = re.sub(r"_\d+$", "", slot)       # a second place of a kind (body_2, tip_2) takes the words of its kind
        if slot == "body":
            start = self.used["body"] = self.used.get("body", -1) + 1
            paragraphs = [BODY[(start + i) % len(BODY)] for i in range(len(BODY))]
            for n in range(heads, 0, -1):           # from the back, so that the places before stay where they are
                paragraphs.insert(n * 2, f"## {self.next('subhead', SUBHEADS)}")
            return "\n".join(paragraphs)
        if slot == "glance":
            return GLANCE
        if slot.startswith("caption_"):
            return self.next("caption", CAPTIONS)
        pools = {"headline": HEADLINES, "standfirst": STANDFIRSTS, "quote": QUOTES, "line": [LINE], "tip": TIPS}
        slot = slot if slot in pools else BY_STYLE.get(style, slot)
        return self.next(slot, pools[slot]) if slot in pools else ""
