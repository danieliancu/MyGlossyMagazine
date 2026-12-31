"""The languages a magazine can be printed in, read from config/languages.json: what the AI is asked to write in, the month
on the cover and the fixed labels of the templates. A label without a translation stays as the template has it."""
import json
from functools import lru_cache

from django.conf import settings
from pydantic import BaseModel, ConfigDict, Field


class Language(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str
    write_in: str
    date: str
    months: list[str] = Field(min_length=12, max_length=12)
    labels: dict[str, str]
    hints: dict[str, str]                         # what stands on the page where somebody can still write
    cover: dict[str, str] = {}                    # the lines of a cover until it has its own; English has each look's own
    waiting: list[str] = Field(min_length=1)      # moves behind the progress page while the story is written

    def month(self, day):
        return self.date.format(month=self.months[day.month - 1], year=day.year)

    def day(self, day):
        """A day of the year as a title says it: "14 June"."""
        return f"{day.day} {self.months[day.month - 1]}"

    def label(self, text):
        """A word of a design or a look in this language; a line of several ("Personal edition • {date}") word by word."""
        if text in self.labels or " • " not in text:
            return self.labels.get(text, text)
        return " • ".join(self.labels.get(part, part) for part in text.split(" • "))


def dated(text, date):
    """A text of a design or a look with {date} in it: the month and year of the magazine there ("December 2026", as its
    language writes them, Language.month), so that any page can carry the date it was made, as an issue line does."""
    return text.replace("{date}", date) if date else text


@lru_cache(maxsize=1)
def languages():
    return {row["id"]: Language.model_validate(row) for row in json.loads(settings.LANGUAGES_FILE.read_text("utf-8"))}


def get_language(language_id):
    return languages().get(language_id) or languages()["en"]
