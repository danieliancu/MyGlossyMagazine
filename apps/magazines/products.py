"""What is sold: page counts and photo limits, read from config/products.json. Independent of the artistic template."""
import json
from functools import lru_cache
from typing import Annotated

from django.conf import settings
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Product(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str
    binding: str
    size: str
    paper: str                           # of the inside pages
    cover: str
    pages: Annotated[list[int], Field(min_length=1)]
    max_photos: Annotated[int, Field(ge=1)]
    recommended_photos: tuple[int, int]
    price_pence: int | None = None       # None: not decided yet; nothing is charged in this version anyway

    @property
    def about_pages(self):
        return f"{self.pages[0]} to {self.pages[-1]} pages"

    @property
    def price(self):
        return f"£{self.price_pence / 100:.2f}" if self.price_pence else "Price not set yet"

    @model_validator(mode="after")
    def check(self):
        if self.pages != sorted(set(self.pages)) or any(n < 12 or n % 4 for n in self.pages):
            raise ValueError(f"{self.id}: pages must be ascending multiples of 4, at least 12")
        return self


class Catalogue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    free_photos: Annotated[int, Field(ge=1)]
    products: list[Product]


@lru_cache(maxsize=1)
def catalogue():
    return Catalogue.model_validate(json.loads(settings.PRODUCTS_FILE.read_text("utf-8")))


def get_product(product_id):
    return next(p for p in catalogue().products if p.id == product_id)


def product_ids():
    return [p.id for p in catalogue().products]


def photo_limit(issue):
    """Photographs this magazine may use. More than the free number needs a product that allows it, unlocked."""
    free = catalogue().free_photos
    if issue.access != "unlocked" or not issue.unlocked_product:
        return free
    return max(free, get_product(issue.unlocked_product).max_photos)


def may_print(issue):
    """The print file belongs to the product that was unlocked. The larger product includes the smaller one."""
    if issue.access != "unlocked" or not issue.unlocked_product:
        return False
    order = product_ids()
    return order.index(issue.unlocked_product) >= order.index(issue.product)
