"""Versioned JSON contracts.

Units: millimetres, origin at the top-left corner of the trimmed page (or of the
420 mm wide canvas for a spread), y pointing down. Type sizes are in points.

Template  -> the fixed layout of one page or spread
Design    -> the running order of a whole magazine
StylePack -> fonts, palette and text styles
Content   -> what was chosen for one page or spread
Instance  -> the fully resolved drawing; the renderer needs nothing else
"""
import math
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = 1
Id = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,59}$")]
# Set on every inner page by the library, the same everywhere: the title of the magazine in the top outer corners and the
# page numbers in the bottom ones, in the margin outside the frame of the texts, never less than this from the trim.
RUNNING = ("running_head", "running_head_right", "folio", "folio_left", "folio_right")
RUNNING_EDGE_MM = 4
Hex = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")]
PALETTE = ("paper", "ink", "muted", "accent", "tint", "dark", "on_dark")
Token = Literal["paper", "ink", "muted", "accent", "tint", "dark", "on_dark"]
Colour = Union[Token, Hex]
Unit01 = Annotated[float, Field(ge=0, le=1)]
Mm = Annotated[float, Field(ge=-50, le=1000)]
Edge = Literal["top", "right", "bottom", "left"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Frame(Strict):
    x: Mm
    y: Mm
    w: Annotated[float, Field(gt=0, le=1000)]
    h: Annotated[float, Field(gt=0, le=1000)]

    @property
    def right(self):
        return self.x + self.w

    @property
    def bottom(self):
        return self.y + self.h


class Anchor(Strict):
    x: Unit01 = 0.5
    y: Unit01 = 0.5


class Size(Strict):
    width: Annotated[float, Field(gt=0, le=1000)]
    height: Annotated[float, Field(gt=0, le=1000)]


class Link(Strict):
    """Attach to another text block so spacing follows its real height."""
    id: Id
    gap_mm: Annotated[float, Field(ge=0, le=80)] = 4


class GridPlace(Strict):
    """Where a place stands across the columns of the type area (editorial_templates/rules.json), numbered from 1 on the left
    of the page or the spread: the library sets its x and width from them, so that it follows the rules. `edges`: the sides
    that run out past the type area to the page's edge, the trim or the fold (a photograph's)."""
    cols: tuple[Annotated[int, Field(ge=1, le=12)], Annotated[int, Field(ge=1, le=12)]]
    edges: list[Literal["left", "right"]] = []

    @model_validator(mode="after")
    def check(self):
        if self.cols[0] > self.cols[1]:
            raise ValueError("grid.cols: the first column comes before the last")
        return self


class Element(Strict):
    id: Id
    frame_mm: Frame
    grid: GridPlace | None = None    # on the columns: x and width follow from them
    overlaps: list[Id] = []          # intentional overlaps, by element id
    shown_with: Id | None = None     # draw only when this slot has content, or this contents element has rows
    outer: bool = False              # mirror horizontally on left-hand pages
    custom: Id | None = None         # a special piece of the collection (its custom_styles.json): what that sets, this has


class CropRule(Strict):
    """How a photograph may be cropped into this place."""
    max_loss: Unit01 = 0.55        # share of the picture that may be cut away before another place is preferred
    protect: bool = True           # keep faces and main subjects inside the frame


class ImageElement(Element):
    type: Literal["image"]
    slot: Id
    fit: Literal["cover", "contain"] = "cover"
    crop_anchor: Anchor | None = None            # None: follow the photograph's focus point and protected parts
    crop: CropRule = CropRule()
    bleed_edges: list[Edge] = []
    aspect_range: tuple[float, float] = (0.2, 5)  # width / height of suitable photographs
    optional: bool = False
    weight: Annotated[int, Field(ge=1, le=3)] = 1  # 3 marks the hero
    polaroid: bool = False           # on a white card with a wide foot, as an instant photograph: the frame is the picture's own,
                                     # the card stands round it (Polaroid)
    tilt: Annotated[float, Field(ge=-12, le=12)] = 0      # degrees, clockwise, round the middle of the picture (a polaroid's)


class TextElement(Element):
    type: Literal["text"]
    slot: Id
    style: Id
    max_lines: Annotated[int, Field(ge=1, le=200)] = 1
    columns: Annotated[int, Field(ge=1, le=4)] = 1
    column_gap_mm: Annotated[float, Field(ge=0, le=20)] = 5
    align: Literal["left", "center", "right"] | None = None
    valign: Literal["top", "center", "bottom"] = "top"      # center: half of the free room above it, half below
    color: Colour | None = None
    size_pt: tuple[float, float] | None = None     # overrides the style pack's range
    size: Id | None = None           # one of the sizes the collection's typography names for this role ("large")
    optional: bool = True
    own_only: bool = False           # shows what the user wrote and is otherwise left out: no hint, and a generated caption only when asked for
    day: bool = False                # unless the owner wrote it, the day most of the photographs were taken ("14 June"), as the
                                     # cameras recorded it; with own_only, a title we write when they do not say
    capacity: Annotated[int, Field(ge=1, le=20000)] | None = None   # characters of ordinary English that surely fit
    default_text: Annotated[str, Field(max_length=60)] = ""
    below: Link | None = None
    above: Link | None = None
    second_italic: bool = False      # a title on two lines of even length, the second in italic (unless the owner styled it)
    ends_with: Id | None = None      # its last line on the line of that earlier text's last line (a standfirst beside the story)
    subheads: Annotated[int, Field(ge=0, le=6)] = 0     # running text with this many subheads between its paragraphs
    subheads_upper: bool = False     # its subheads in capitals; otherwise as they were written (the layout lab sets it)
    # another face of a family the design already uses, in place of the style's own (a title set thin, as in the example
    # the page was drawn from): the size, colour and spacing stay the style's
    font: Annotated[str, Field(pattern=r"^[A-Za-z0-9]+-[A-Za-z0-9]+$|^[A-Za-z0-9]+$", max_length=60)] | None = None
    uppercase: bool | None = None    # in capitals or not, whatever its style says (a badge's title, as in the example)
    on_polaroid: Id | None = None    # on the foot of this image's card, leaning with it
    follows_photo: bool = False      # over a photograph: its colour when it reads there, else white or ink, the same for all the
                                     # words of the page that follow it, with a soft shadow where no colour is enough
    # in line with a photograph: "top", the capitals of its first line rise to the box's top edge; "bottom", its last line
    # stands on the box's bottom edge (and the words keep to the bottom). Without it there is room for accents and descenders
    lines_up: Literal["top", "bottom"] | None = None

    @model_validator(mode="after")
    def check(self):
        if self.below and self.above:
            raise ValueError("use either below or above, not both")
        if self.size_pt and not 4 <= self.size_pt[0] <= self.size_pt[1] <= 200:
            raise ValueError("size_pt must be an ascending range between 4 and 200")
        return self


class ContentsElement(Element):
    type: Literal["contents"]
    style: Id = "contents"
    row_mm: Annotated[float, Field(ge=6, le=40)] = 14
    color: Colour = "ink"
    rule_color: Colour = "muted"
    numbers: Literal["right", "left", "only"] = "right"   # left: large page numbers before the titles, in number_color;
    number_color: Colour = "accent"                     # only: just the number of one row, large, as on a photograph
    number_pt: Annotated[float, Field(ge=8, le=200)] | None = None    # the size of those large numbers; else from the row
    first: Annotated[int, Field(ge=0, le=40)] = 0       # the contents from this row on: two columns, or one number
    count: Annotated[int, Field(ge=1, le=40)] | None = None
    title_style: Id | None = None    # numbers on the left: the titles in this text style (colour: color), with the chapter's
    note_style: Id | None = None     # standfirst beneath them in note_style, as far as it fits; no rules between the rows
    note_color: Colour = "ink"
    upper: bool = False              # those titles in capitals, whatever their text style


class RectElement(Element):
    type: Literal["rect"]
    color: Colour
    opacity: Unit01 = 1
    radius_mm: Annotated[float, Field(ge=0, le=20)] = 0     # rounded corners: a panel behind words over a photograph
    bleed_edges: list[Edge] = []
    holds: Id | None = None         # the contents list standing on it: as tall as its rows, with the room above them below too


class CircleElement(Element):
    """A round, filled shape, such as the badge of a tip laid over the photographs: as wide as its frame is high."""
    type: Literal["circle"]
    color: Colour = "accent"
    opacity: Unit01 = 1

    @model_validator(mode="after")
    def round(self):
        if abs(self.frame_mm.w - self.frame_mm.h) > 0.01:
            raise ValueError(f"{self.id}: a circle's frame is square")
        return self


class ArtElement(Element):
    """A picture that belongs to the design, not to the owner: a cut-out shoe or pair of earrings on the contents page, from
    the art/ of the design's own folder, drawn whole inside its frame with its own transparent background."""
    type: Literal["art"]
    src: Annotated[str, Field(pattern=r"^[a-z0-9_]{1,60}\.png$")]
    pool: bool = False      # one of the look's accessories (look.json "accessories") in its place, each once in a magazine
                            # while there are others: the magazine chooses it (Content.art), `src` only stands in
    fit: Literal["contain", "cover"] = "contain"    # cover: as large as the place, cut by its edges (and the page's, bleeding)
    anchor: Anchor = Anchor()        # cover: the side kept in view (x 1: its right; y 0: its top), cut by the others
    zoom: Annotated[float, Field(ge=1, le=2)] = 1     # cover: larger still, so that it runs past both edges it is cut by
    bleed_edges: list[Edge] = []


class RepeatElement(Element):
    """A photograph of another page of the magazine with that page's number large at its foot, as a contents page shows what is
    inside: the resolver takes it from the setting (a chapter not numbered on this page first). Its top follows `below` (the
    rows of a contents list), and it is left out where less than min_h_mm stays."""
    type: Literal["repeat"]
    below: Link | None = None
    min_h_mm: Annotated[float, Field(ge=10, le=300)] = 30
    number_color: Colour = "paper"


class GradientElement(Element):
    """A vertical scrim that keeps type readable over a photograph."""
    type: Literal["gradient"]
    color: Colour = "dark"
    top_opacity: Unit01 = 0
    bottom_opacity: Unit01 = 0.7
    bleed_edges: list[Edge] = []


class RuleElement(Element):
    type: Literal["rule"]
    color: Colour = "ink"
    below: Link | None = None
    above: Link | None = None        # follows the text beneath it, where a column is set from the foot of the page


class BarcodeElement(Element):
    """The bar code in a corner of the cover, on its white label, as on a magazine at the newsagent's."""
    type: Literal["barcode"]


AnyElement = Annotated[
    Union[ImageElement, TextElement, ContentsElement, RectElement, CircleElement, ArtElement, RepeatElement, GradientElement, RuleElement, BarcodeElement],
    Field(discriminator="type")]

class Template(Strict):
    schema_version: Literal[1]
    id: Id
    version: Annotated[int, Field(ge=1)] = 1
    name: Annotated[str, Field(min_length=1, max_length=80)]
    description: Annotated[str, Field(max_length=300)] = ""
    kind: Literal["cover", "single_page", "spread"]
    trim_mm: Size = Size(width=210, height=297)
    bleed_mm: Annotated[float, Field(ge=0, le=10)] = 3
    safe_margin_mm: Annotated[float, Field(ge=3, le=40)] = 12
    gutter_mm: Annotated[float, Field(ge=0, le=40)] = 12   # kept free of type, each side of the fold
    background: Colour = "paper"
    # its words stand on the photograph and take colours that read there: by themselves, or the look's colour, light or dark
    colours: bool = False
    # every photograph carries its caption on it (the layouts drawn in the lab): the customer's words for it, else ours;
    # without it the caption the library adds shows only what the customer writes there
    photo_captions: bool = False
    # False: no caption is added to its photographs: a page of a few words over one picture (the Wedding Thank you)
    captions: bool = True
    # False: neither the magazine's name at the top nor the page number at the foot: a closing page of a few words
    running: bool = True
    elements: Annotated[list[AnyElement], Field(min_length=1, max_length=60)]

    @property
    def span(self):
        return 2 if self.kind == "spread" else 1

    @property
    def canvas_width(self):
        return self.trim_mm.width * self.span

    @property
    def images(self):
        return [e for e in self.elements if e.type == "image"]

    @property
    def texts(self):
        return [e for e in self.elements if e.type == "text"]

    @property
    def photo_slots(self):
        return len(self.images)

    @property
    def required_photos(self):
        return sum(not e.optional for e in self.images)

    @property
    def needs(self):
        """Texts without which this layout would look unfinished. The name of the magazine always exists."""
        return {e.slot for e in self.texts if not e.optional} - {"masthead"}

    @property
    def text_slots(self):
        return {e.slot for e in self.texts}

    def element(self, element_id):
        return next((e for e in self.elements if e.id == element_id), None)

    @model_validator(mode="after")
    def check(self):
        ids = [e.id for e in self.elements]
        if len(set(ids)) != len(ids):
            raise ValueError("element ids must be unique")
        slots = [e.slot for e in self.elements if e.type in ("image", "text")]
        if len(set(slots)) != len(slots):
            raise ValueError("slots must be unique")
        order = {name: i for i, name in enumerate(ids)}
        for e in self.elements:
            for other in e.overlaps:
                if other not in order:
                    raise ValueError(f"{e.id}: overlaps unknown element {other}")
            if e.shown_with and e.shown_with not in slots + [c.id for c in self.elements if c.type == "contents"]:
                raise ValueError(f"{e.id}: shown_with names unknown slot {e.shown_with}")
            ends = getattr(e, "ends_with", None)
            if ends and order.get(ends, len(ids)) >= order[e.id]:
                raise ValueError(f"{e.id}: ends_with must name an earlier element")
            for link in (getattr(e, "below", None), getattr(e, "above", None)):
                if link and order.get(link.id, len(ids)) >= order[e.id]:
                    raise ValueError(f"{e.id}: below/above must name an earlier element")
            f, W, H = e.frame_mm, self.canvas_width, self.trim_mm.height
            if f.x < -0.01 or f.y < -0.01 or f.right > W + 0.01 or f.bottom > H + 0.01:
                raise ValueError(f"{e.id}: frame leaves the page; use bleed_edges to bleed")
            if e.type == "text" and e.slot in RUNNING:
                # the title of the magazine and the page numbers stand outside the frame of the texts, in the margin
                if f.x < RUNNING_EDGE_MM - 0.01 or f.y < RUNNING_EDGE_MM - 0.01 or f.right > W - RUNNING_EDGE_MM + 0.01 \
                        or f.bottom > H - RUNNING_EDGE_MM + 0.01:
                    raise ValueError(f"{e.id}: too close to the trimmed edge")
            elif e.type in ("text", "contents"):
                m = self.safe_margin_mm - 0.01
                if f.x < m or f.y < m or f.right > W - m or f.bottom > H - m:
                    raise ValueError(f"{e.id}: text must stay inside the safe margin")
                if self.kind == "spread":
                    fold = self.trim_mm.width
                    if f.x < fold + self.gutter_mm - 0.01 and f.right > fold - self.gutter_mm + 0.01:
                        raise ValueError(f"{e.id}: text must stay clear of the gutter")
        return self


class TextStyle(Strict):
    font: Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{1,60}$")]
    size_pt: tuple[float, float]
    leading: Annotated[float, Field(ge=0.7, le=2.5)] = 1.2
    tracking: Annotated[float, Field(ge=-0.1, le=0.6)] = 0   # em
    ascent: Annotated[float, Field(ge=0.5, le=1.2)] = 0.95     # room above the first baseline, em
    descent: Annotated[float, Field(ge=0, le=0.5)] = 0.27      # room below the last one, em
    uppercase: bool = False
    align: Literal["left", "center", "right"] = "left"
    color: Colour = "ink"

    @model_validator(mode="after")
    def check(self):
        if not 4 <= self.size_pt[0] <= self.size_pt[1] <= 320:
            raise ValueError("size_pt must be an ascending range between 4 and 320")
        return self


class DropCap(Strict):
    """The large letter at the beginning of a long text."""
    font: Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{1,60}$")]
    lines: Annotated[int, Field(ge=2, le=6)] = 3      # how many lines of the text it stands beside
    color: Colour = "ink"


class Subhead(Strict):
    """A subhead within running text: in the font of the label style, a little larger than the text, in the colour of the
    large first letter, so that the two belong together."""
    font: Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{1,60}$")]
    scale: Annotated[float, Field(ge=0.8, le=2)] = 1.15
    uppercase: bool = False          # as written, unless the layout asks for capitals
    color: Hex = "#000000"


TEXT_STYLES = ("masthead", "cover_line", "cover_name", "kicker", "feature_headline", "chapter_title",
               "standfirst", "body", "caption", "quote", "folio", "contents", "label")


class StylePack(Strict):
    schema_version: Literal[1]
    id: Id
    version: Annotated[int, Field(ge=1)] = 1
    name: Annotated[str, Field(min_length=1, max_length=60)]
    description: Annotated[str, Field(max_length=300)] = ""
    palette: dict[Token, Hex]
    rule_pt: Annotated[float, Field(ge=0.2, le=12)] = 0.5
    text_styles: dict[str, TextStyle]
    drop_cap: DropCap | None = None

    @model_validator(mode="after")
    def check(self):
        missing = set(PALETTE) - set(self.palette)
        if missing:
            raise ValueError(f"palette is missing {sorted(missing)}")
        missing = set(TEXT_STYLES) - set(self.text_styles)
        if missing:
            raise ValueError(f"text_styles is missing {sorted(missing)}")
        return self

    def colour(self, value):
        return self.palette.get(value, value)


# --- Content -----------------------------------------------------------------

class PhotoPlacement(Strict):
    asset_id: Annotated[str, Field(max_length=64)]
    crop: Anchor | None = None
    zoom: Annotated[float, Field(ge=1, le=4)] = 1
    turn: Literal[0, 90, 180, 270] = 0      # clockwise, as the user turned it
    mirror: bool = False                    # left and right changed over, after the turn


class TextSource(Strict):
    """What a text was written from and by whom, so a change of photographs can tell which words may no longer fit them
    (apps/magazines/binding.py). It adds to edited, said and placeholder; it never replaces them."""
    kind: str = "text"                # headline, article, caption, side_story, cover_line... (binding.kind)
    scope: Literal["photo", "spread", "issue", "independent"] = "spread"
    photos: list[Annotated[str, Field(max_length=64)]] = []    # asset ids, never a file name or a page number
    facts: list[Annotated[str, Field(max_length=80)]] = []     # brief:<key>, note:<asset id>
    origin: Literal["ours", "theirs", "theirs_on_ours", "design", "derived"] = "ours"
    status: Literal["valid", "review", "confirmed", "failed"] = "valid"
    reason: str = ""                  # why it is to be reviewed: photo_gone
    seen: str = ""                    # the fingerprint of its sources when it was last found right or kept by the owner
    inferred: bool = False            # made up for a text written before sources were kept: a starting point, not a check


class Stashed(Strict):
    """The words of a place the page's layout no longer has, kept for when it has it again (the owner chose another layout
    and then came back): never written, nor paid for, twice."""
    text: Annotated[str, Field(max_length=20000)]
    edited: bool = False              # the owner's own words
    source: TextSource | None = None


class Content(Strict):
    template_id: Id
    photos: dict[Id, PhotoPlacement] = {}
    texts: dict[Id, Annotated[str, Field(max_length=20000)]] = {}
    role: str = ""                    # place in the running order; stays the same when pages are added
    chapter: bool = False             # listed in the contents
    edited: list[Id] = []             # texts written or removed by the user
    applied: dict[Id, str] = {}       # slot -> id of the saved edit it comes from
    said: list[Id] = []               # texts that are the words of a photograph on this page
    placeholder: dict[Id, str] = {}   # lorem ipsum, shown in the preview while a text is missing; never printed
    sources: dict[Id, TextSource] = {}    # slot -> what its words come from (binding.py)
    variation: Annotated[int, Field(ge=0, le=50)] = 0     # how many times this layout came before in the magazine: a repeat looks otherwise
    art: dict[Id, Annotated[str, Field(pattern=r"^[a-z0-9_]{1,60}\.png$")]] = {}    # an accessory's place -> the one chosen
    bare: list[Id] = []               # places the Proofreader emptied: no blind text comes back there until we write them again
    stashed: dict[Id, Stashed] = {}   # slot -> words of a place this layout lacks, back when a layout has it again


# --- Instance ----------------------------------------------------------------

CARD_SIDE_MM, CARD_FOOT_MM = 3.5, 13          # the white of a polaroid round its picture, and beneath it


class Drawn(Strict):
    id: Id
    frame_mm: Frame
    overlaps: list[Id] = []


class DrawnImage(Drawn):
    type: Literal["image"]
    slot: Id
    asset_id: str | None             # None: an unfilled required slot, reported by preflight
    fit: Literal["cover", "contain"]
    crop: Anchor
    zoom: Annotated[float, Field(ge=1, le=4)] = 1
    turn: Literal[0, 90, 180, 270] = 0
    mirror: bool = False
    polaroid: bool = False
    tilt: float = 0

    @property
    def card_mm(self):
        """The card of a polaroid, before it is tilted."""
        f = self.frame_mm
        return Frame(x=f.x - CARD_SIDE_MM, y=f.y - CARD_SIDE_MM, w=f.w + 2 * CARD_SIDE_MM, h=f.h + CARD_SIDE_MM + CARD_FOOT_MM)

    @property
    def reach_mm(self):
        """All it covers on the page: the picture, or the box round its tilted card."""
        if not self.polaroid:
            return self.frame_mm
        f, c, a = self.frame_mm, self.card_mm, math.radians(self.tilt)
        cx, cy = f.x + f.w / 2, f.y + f.h / 2
        spots = [(cx + (x - cx) * math.cos(a) - (y - cy) * math.sin(a), cy + (x - cx) * math.sin(a) + (y - cy) * math.cos(a))
                 for x in (c.x, c.right) for y in (c.y, c.bottom)]
        left, top = min(x for x, _ in spots), min(y for _, y in spots)
        return Frame(x=left, y=top, w=max(x for x, _ in spots) - left, h=max(y for _, y in spots) - top)


class Lean(Strict):
    """Words that lean with their polaroid: the degrees, clockwise, and the point they turn round."""
    degrees: float
    x: float
    y: float


class DrawnText(Drawn):
    type: Literal["text"]
    slot: Id
    lean: Lean | None = None
    text: str
    font: str
    size_pt: Annotated[float, Field(gt=0, le=320)]
    leading_pt: Annotated[float, Field(gt=0, le=640)]
    tracking: float
    color: Hex
    align: Literal["left", "center", "right"]
    valign: Literal["top", "bottom"]
    columns: Annotated[int, Field(ge=1, le=4)]
    column_gap_mm: float
    max_lines: int
    ascent: float = 0.95
    descent: float = 0.27
    even: bool = False               # letters spaced by eye (apps/rendering/optical.py), not by the font
    overflow: bool = False
    sample: bool = False            # blind text: drawn faded in the preview, never part of the print file
    drop: DropCap | None = None      # its first letter, set large; none in what was laid out before there were any
    room_mm: float = 0               # height the text may take on this page: its frame, or the free room it may grow into
    shadow: Hex | None = None        # a soft glow of this colour round the letters, where the photograph beneath is too busy
    shadow_strength: Unit01 = 0      # how much it covers the photograph right beside the letters
    head: Subhead | None = None      # how its subheads are set, for running text that has them


class ContentsRow(Strict):
    title: str
    page: int
    sample: bool = False
    note: list[str] = []             # the lines of the chapter's standfirst beneath its title, when the contents show them
    lines: list[str] = []            # the title broken into lines, when the contents show it so


class DrawnContents(Drawn):
    type: Literal["contents"]
    rows: list[ContentsRow]
    font: str
    size_pt: float
    row_mm: float
    color: Hex
    rule_color: Hex
    numbers: Literal["right", "left", "only"] = "right"
    number_color: Hex = "#000000"
    number_pt: float = 0
    number_mm: float = 0             # numbers on the left: the width kept for them
    title_font: str = ""             # titles with notes beneath: their own font, size and case
    title_size: float = 0
    title_upper: bool = False
    note_font: str = ""
    note_size: float = 0
    note_leading: float = 0
    note_color: Hex = "#000000"
    overflow: bool = False


class DrawnRect(Drawn):
    type: Literal["rect"]
    color: Hex
    opacity: Unit01
    radius_mm: float = 0


class DrawnCircle(Drawn):
    type: Literal["circle"]
    color: Hex
    opacity: Unit01


class DrawnArt(Drawn):
    type: Literal["art"]
    src: str                         # <folder of the design>/art/name.png, under the template library
    fit: Literal["contain", "cover"] = "contain"
    anchor: Anchor = Anchor()
    zoom: float = 1
    mirror: bool = False             # drawn mirrored: the side the photograph cut the thing on lies on the page's edge


class DrawnGradient(Drawn):
    type: Literal["gradient"]
    color: Hex
    top_opacity: Unit01
    bottom_opacity: Unit01


class DrawnRule(Drawn):
    type: Literal["rule"]
    color: Hex


class DrawnBarcode(Drawn):
    type: Literal["barcode"]
    digits: Annotated[str, Field(pattern=r"^\d{13}$")]
    vertical: bool = False           # standing along an edge, read from bottom to top


AnyDrawn = Annotated[
    Union[DrawnImage, DrawnText, DrawnContents, DrawnRect, DrawnCircle, DrawnArt, DrawnGradient, DrawnRule, DrawnBarcode], Field(discriminator="type")]


class Instance(Strict):
    schema_version: Literal[1] = 1
    template_id: Id
    template_version: int
    style_id: Id
    kind: Literal["cover", "single_page", "spread"]
    trim_mm: Size
    bleed_mm: Annotated[float, Field(ge=0, le=10)]
    safe_margin_mm: float
    gutter_mm: float
    background: Hex
    missing_text: list[Id] = []
    crowded: list[Id] = []           # texts that could not be moved clear of another by a discreet step (layouts/spacing.py)
    over_face: list[Id] = []         # texts that could not be moved off a face by a discreet step (layouts/art.py)
    elements: list[AnyDrawn]

    @property
    def span(self):
        return 2 if self.kind == "spread" else 1

    @property
    def canvas_width(self):
        return self.trim_mm.width * self.span


# --- Design --------------------------------------------------------------------

class Position(Strict):
    """One place in the running order. All its layouts look alike and differ in how many photographs they hold."""
    role: Id
    layouts: Annotated[list[Id], Field(min_length=1)]
    photos: Annotated[int, Field(ge=0, le=20)]     # the number the designer prefers here
    chapter: bool = False                          # listed in the contents
    texts: dict[Id, str] = {}                      # standing words, such as a kicker


class Grid(Strict):
    """The grid every layout of the design is drawn on. Photographs either bleed or stand on it."""
    columns: Annotated[int, Field(ge=1, le=24)]
    margin_mm: Annotated[float, Field(ge=3, le=40)]
    gap_mm: Annotated[float, Field(ge=0, le=20)]


class Design(Strict):
    """A complete magazine: fixed pages, plus groups of four pages that are added when there are more photographs.

    The number of pages is not decided here: it comes from the product (config/products.json).
    """
    schema_version: Literal[1]
    id: Id                                         # the style pack has the same id
    name: Annotated[str, Field(min_length=1, max_length=60)]
    order: int = 100                               # place in the list of designs
    description: Annotated[str, Field(max_length=300)] = ""
    # titles a place takes one of: tip_title (and tip_title_2...) -> ["What we kept", "The detail", ...]: one at random
    # as its sample, until we write the title of what its badge tells; offered in the editor, where the owner decides
    choices: dict[Id, Annotated[list[Annotated[str, Field(min_length=1, max_length=40)]], Field(min_length=1, max_length=8)]] = {}
    grid: Grid
    front: Annotated[list[Position], Field(min_length=1)]
    modules: Annotated[list[list[Position]], Field(min_length=1)]
    back: Annotated[list[Position], Field(min_length=1)]
