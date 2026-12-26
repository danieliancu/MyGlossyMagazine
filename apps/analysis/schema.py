"""What the AI returns. Models answer loosely, so values are clamped here instead of being trusted."""
from typing import Literal

from pydantic import BaseModel, field_validator

# Raise when the prompt or the fields change: photographs are then analysed again, once.
# Not raised for `details`: the archive is not analysed again for it, and where it is missing the description serves.
VERSION = 1


def short(value, limit):
    value = " ".join(str(value).split())
    if len(value) <= limit:
        return value
    return value[:limit].rsplit(" ", 1)[0].rstrip(",;:- ")


class Point(BaseModel):
    x: float
    y: float

    @field_validator("x", "y")
    @classmethod
    def inside(cls, v):
        return min(max(v, 0), 1000)


class Zone(BaseModel):
    kind: Literal["face", "person", "animal", "text", "object"]
    x1: float
    y1: float
    x2: float
    y2: float

    @field_validator("x1", "y1", "x2", "y2")
    @classmethod
    def inside(cls, v):
        return min(max(v, 0), 1000)


class PhotoReport(BaseModel):
    description: str
    caption: str
    details: list[str] = []         # required all the same in what is sent: see portable()
    subject: str
    setting: str
    tags: list[str]
    focus: Point
    protect: list[Zone]
    facing: Literal["left", "right", "none"] = "none"    # where the main person looks; required all the same in what is sent
    relevance: float
    cover_score: float

    @field_validator("description")
    @classmethod
    def _description(cls, v):
        return short(v, 300)

    @field_validator("caption")
    @classmethod
    def _caption(cls, v):
        return short(v, 90)

    @field_validator("details")
    @classmethod
    def _details(cls, v):
        return [short(d, 60) for d in v[:2] if str(d).strip()]

    @field_validator("subject", "setting")
    @classmethod
    def _label(cls, v):
        return short(v, 60)

    @field_validator("tags")
    @classmethod
    def _tags(cls, v):
        return [short(t, 30).lower() for t in v[:6]]

    @field_validator("protect")
    @classmethod
    def _zones(cls, v):
        return [z for z in v if z.x2 - z.x1 >= 5 and z.y2 - z.y1 >= 5][:12]

    @field_validator("relevance", "cover_score")
    @classmethod
    def _score(cls, v):
        return min(max(v, 0), 10)


class Text(BaseModel):
    number: int
    text: str


class Story(BaseModel):
    texts: list[Text]


class Rewrite(BaseModel):
    text: str


class Angle(BaseModel):
    page: int
    angle: str


class Plan(BaseModel):
    """The Editor-in-Chief's plan: one red thread for the magazine, and what each page says of it."""
    thread: str
    angles: list[Angle]


KEEP = {"type", "properties", "required", "items", "enum", "const", "anyOf", "$defs", "$ref", "additionalProperties",
        "description"}


def portable(node, names=False):
    """Structured-output services accept a subset of JSON Schema and want every field listed as required."""
    if isinstance(node, dict):
        out = {k: portable(v, k in ("properties", "$defs")) for k, v in node.items() if names or k in KEEP}
        if not names and "properties" in out:
            out["required"], out["additionalProperties"] = list(out["properties"]), False
        return out
    if isinstance(node, list):
        return [portable(v) for v in node]
    return node
