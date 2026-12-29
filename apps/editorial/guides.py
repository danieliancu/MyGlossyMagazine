"""The editorial guides: what our editors know about writing, kept apart from the code in editorial_guides/ and versioned in
Git. Three kinds: one global guide (the voice of Chique Magazine), one for a collection (Wedding, Birthday, ...) and one for
a language. Each holds rules with a stable id; a rule says which roles it is for, and may carry short examples.

What is a contract of the code stays in the code and no guide can change it: the order of trust in the sources
(writer.SOURCES), the fitting of a text to its place, the answer's schema and the checks on facts (writer.verified)."""
import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

from django.conf import settings
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

FOLDER = Path(settings.BASE_DIR) / "editorial_guides"

# The roles a rule may be for: the Editor-in-Chief's plan, the Writer (the story, the cover, the chat, new places), the
# rewriting of one text (and Shorten), the Line Editor. The kinds of text (headline, caption, ...) are in ROLE_KINDS.
ROLES = ("plan", "write", "rewrite", "line_edit")
VOICES = ("editorial", "warm")
RULE_TEXT = 1600        # characters at most in one rule's text
EXAMPLE = 240           # characters at most in one example
EXAMPLES = 4            # examples at most of each sort in a rule
RULES = 60              # rules at most in one guide: rules repeat and contradict each other long before that


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Rule(Strict):
    id: str = Field(pattern=r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")
    applies_to: list[Literal["plan", "write", "rewrite", "line_edit"]] = Field(min_length=1)
    text: str = Field(min_length=10, max_length=RULE_TEXT)
    short: str | None = Field(default=None, max_length=RULE_TEXT)   # the shorter rule, settings.AI lean; "" leaves it out then
    voices: list[Literal["editorial", "warm"]] = []                 # empty: every voice
    good: list[str] = Field(default=[], max_length=EXAMPLES)
    bad: list[str] = Field(default=[], max_length=EXAMPLES)
    checked_by: str = ""        # a check in the code that sees to the same thing (copy_editor.TICS): named, never copied
    source: str = Field(min_length=3)                               # where the rule comes from
    since: str = Field(min_length=1)                                # the guides' version that brought it

    @field_validator("text", "short")
    @classmethod
    def plain(cls, value):
        if value is not None and value != value.strip():
            raise ValueError("no spaces or new lines around a rule")
        return value

    @field_validator("good", "bad")
    @classmethod
    def examples(cls, value):
        if any(not e.strip() or len(e) > EXAMPLE for e in value):
            raise ValueError(f"an example is empty or longer than {EXAMPLE} characters")
        return value

    @model_validator(mode="after")
    def paired(self):
        if bool(self.good) != bool(self.bad) and self.bad:
            raise ValueError("an example of what not to write needs one of what to write instead")
        return self


class Guide(Strict):
    id: str
    kind: Literal["global", "collection", "language"]
    title: str
    version: int = Field(ge=1)
    status: Literal["technical", "validated"] = "technical"     # validated: read and approved by a native editor
    validated_by: str = ""
    validated_on: str = ""
    rules: list[Rule] = Field(max_length=RULES)

    @model_validator(mode="after")
    def coherent(self):
        ids = [r.id for r in self.rules]
        if len(ids) != len(set(ids)):
            raise ValueError(f"{self.id}: a rule id comes twice")
        if any(not r.id.startswith(f"{self.id}.") for r in self.rules):
            raise ValueError(f"{self.id}: every rule id begins with the guide's own id")
        texts = [" ".join(r.text.lower().split()) for r in self.rules]
        if len(texts) != len(set(texts)):
            raise ValueError(f"{self.id}: two rules say the same")
        if self.status == "validated" and not (self.validated_by and self.validated_on):
            raise ValueError(f"{self.id}: a validated guide names who validated it and when")
        return self


class Library(Strict):
    """Every guide, as they stand in editorial_guides/."""
    version: str
    global_: Guide
    collections: dict[str, Guide]
    languages: dict[str, Guide]
    digest: str


def _read(path):
    return Guide.model_validate(json.loads(path.read_text(encoding="utf-8")))


def files(folder=FOLDER):
    return sorted([folder / "global.json", folder / "VERSION", *(folder / "collections").glob("*.json"), *(folder / "languages").glob("*.json")])


def load(folder=FOLDER):
    """Every guide of the folder, read and validated once for as long as its files stay the same."""
    folder = Path(folder)
    marks = tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in files(folder))
    return _load(str(folder), marks)


@lru_cache(maxsize=4)
def _load(folder, marks):
    folder = Path(folder)
    collections = {p.stem: _read(p) for p in sorted((folder / "collections").glob("*.json"))}
    languages = {p.stem: _read(p) for p in sorted((folder / "languages").glob("*.json"))}
    for name, guide in [*collections.items(), *languages.items()]:
        if guide.id != name:
            raise ValueError(f"{name}.json holds the guide {guide.id}")
    whole = hashlib.sha256(b"".join(p.read_bytes() for p in files(folder))).hexdigest()
    return Library(version=(folder / "VERSION").read_text(encoding="utf-8").strip(), global_=_read(folder / "global.json"),
                   collections=collections, languages=languages, digest=whole)
