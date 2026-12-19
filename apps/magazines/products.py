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
    from_pence: int | None = None        # "From £…" on /new/: an example until the prices per page are decided; never charged
    price_pence: int | None = None       # None: not decided yet; nothing is charged in this version anyway

    @property
    def about_pages(self):
        return f"{self.pages[0]} to {self.pages[-1]} pages"

    @property
    def last_page(self):
        return self.pages[-1]

    @property
    def price(self):
        return f"£{self.price_pence / 100:.2f}" if self.price_pence else "Price not set yet"

    @property
    def from_price(self):
        return f"£{self.from_pence / 100:.2f}" if self.from_pence else ""

    @model_validator(mode="after")
    def check(self):
        if self.pages != sorted(set(self.pages)) or any(n < 12 or n % 4 for n in self.pages):
            raise ValueError(f"{self.id}: pages must be ascending multiples of 4, at least 12")
        return self


class Catalogue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pdf_pence: int | None = None         # the print file alone, for a magazine of any size
    products: list[Product]              # from the smallest to the largest

    @property
    def pdf_price(self):
        return f"£{self.pdf_pence / 100:.2f}" if self.pdf_pence else "Price not set yet"

    @property
    def standard(self):
        return self.products[0]

    @property
    def most_photos(self):
        return self.products[-1].max_photos


@lru_cache(maxsize=1)
def catalogue():
    return Catalogue.model_validate(json.loads(settings.PRODUCTS_FILE.read_text("utf-8")))


def get_product(product_id):
    return next(p for p in catalogue().products if p.id == product_id)


def product_ids():
    return [p.id for p in catalogue().products]


def photo_limit(issue):
    """Photographs this magazine may use: as many as the largest product holds, until one product has been bought."""
    if issue.access != "unlocked" or not issue.unlocked_product:
        return catalogue().most_photos
    return get_product(issue.unlocked_product).max_photos


def edition_for(issue, photos):
    """The product this many photographs need: its own, or a larger one when they ask for more pages. Never a smaller one."""
    larger = catalogue().products[product_ids().index(issue.product):]
    if issue.access == "unlocked":
        return issue.product                       # what was bought stays
    return next((p.id for p in larger if photos <= p.max_photos), larger[-1].id)


def too_small(issue, product):
    """Whether this product cannot hold a magazine that has grown into a larger one."""
    return product_ids().index(product.id) < product_ids().index(issue.product) and issue.admitted.count() > product.max_photos


def may_print(issue):
    """The print file belongs to the product that was unlocked. The larger product includes the smaller one."""
    if issue.access != "unlocked" or not issue.unlocked_product:
        return False
    order = product_ids()
    return order.index(issue.unlocked_product) >= order.index(issue.product)
