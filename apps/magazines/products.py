"""What is sold: page counts and photo limits, read from config/products.json. Independent of the artistic template."""
import json
from functools import lru_cache
from typing import Annotated, Literal

from django.conf import settings
from pydantic import BaseModel, ConfigDict, Field, model_validator


COVER_FACES = 4          # front, its inside, the inside of the back, and the back: printed apart from the inside pages
WIDTH_MM, HEIGHT_MM = 210, 297


class Printing(BaseModel):
    """What the printer makes it of. The words of its own lists stand in text_stock and cover_stock."""
    model_config = ConfigDict(extra="forbid")
    binding: Literal["SaddleStitch", "PerfectBound"]
    text_gsm: int
    text_stock: str
    cover_stock: str
    lamination: Literal["Gloss", "Matte"]
    glue_mm: Annotated[float, Field(ge=0, le=30)] = 0      # left without ink beside the spine, on each inside face of the cover


class Product(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str
    binding: str
    size: str
    paper: str                           # of the inside pages
    cover: str
    pages: Annotated[list[int], Field(min_length=1)]
    min_photos: Annotated[int, Field(ge=1)] = 1      # fewer, and the edition is not offered: its pages would be mostly words
    max_photos: Annotated[int, Field(ge=1)]
    recommended_photos: tuple[int, int]
    price_pence: Annotated[int, Field(gt=0)]        # with standard delivery
    print: Printing

    @property
    def about_pages(self):
        return f"{self.pages[0]} to {self.pages[-1]} pages"

    @property
    def last_page(self):
        return self.pages[-1]

    @property
    def price(self):
        return f"£{self.price_pence / 100:.2f}"

    def inside(self, pages):
        """The pages of the file with the inside, for a magazine of this many in all. Nothing else can be bound this way."""
        if pages not in self.pages:
            raise ValueError(f"{self.name} has {', '.join(map(str, self.pages[:-1]))} or {self.pages[-1]} pages, not {pages}.")
        return pages - COVER_FACES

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


def too_many(issue):
    """How many photographs it has when its edition cannot hold them, or 0. Nobody is moved to another edition: they choose."""
    from .services import photo_count

    count = photo_count(issue)
    return count if issue.access != "unlocked" and count > get_product(issue.product).max_photos else 0


def too_small(issue, product):
    """Whether this product cannot hold a magazine that was made as a larger one."""
    from .services import photo_count

    return product_ids().index(product.id) < product_ids().index(issue.product) and photo_count(issue) > product.max_photos


def choice(issue, count):
    """What to say when there are too many photographs for the edition."""
    own, larger = get_product(issue.product), catalogue().products[-1]
    return f"{own.name} holds up to {own.max_photos} photos, and this magazine has {count}. Choose {larger.name}, or use fewer photos."


def may_print(issue):
    """The print file belongs to the product that was unlocked. The larger product includes the smaller one."""
    if issue.access != "unlocked" or not issue.unlocked_product:
        return False
    order = product_ids()
    return order.index(issue.unlocked_product) >= order.index(issue.product)
