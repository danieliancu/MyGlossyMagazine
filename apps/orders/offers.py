"""What a printed copy costs us and what is left, before anybody pays. In pence; nothing here is guessed: a missing rate stops the sale."""
import re
from dataclasses import asdict, dataclass, replace
from datetime import timedelta
from decimal import ROUND_CEILING, Decimal, InvalidOperation

from django.conf import settings
from django.utils import timezone

from apps.magazines import countries
from apps.magazines.products import get_product

from . import payments
from .models import PrintRates, setup_of
from .printer import Made, NotSetUp, PrinterDown, PrinterError, Service, printer

OUTSIDE = ("JE", "GY", "IM")          # Jersey, Guernsey and the Isle of Man have postcodes of the same form, and customs of their own
POSTCODE = re.compile(r"([A-Z]{1,2}[0-9][A-Z0-9]?) ?([0-9][A-Z]{2})")


class Blocked(Exception):
    """No printed copy can be sold like this. The words are for the customer, `reason` for the admin."""

    def __init__(self, said, reason=""):
        super().__init__(said)
        self.reason = reason or said


MOST_COPIES = 5                 # in one order, to one address
LATER = "Printed copies cannot be ordered just now. Nothing was charged. You can take the PDF, or try again later."
UNSURE = "We cannot confirm delivery to this postcode just now. Nothing was charged. Try again in a few minutes, or take the PDF."
NOWHERE = "We cannot deliver a printed copy to this postcode yet. You can take the PDF instead."


@dataclass(frozen=True)
class Rates:
    fee_percent: Decimal
    fee_fixed: int
    vat: Decimal
    cost_vat: Decimal
    least: int


def samples():
    """Nothing is real: neither the money nor the printer. Then made-up rates are enough to look at the pages."""
    return settings.BOOKVAULT["provider"] == "simulated" and payments.provider() == "simulated"


RATES = {"fee_percent": ("STRIPE_FEE_PERCENT", "Stripe's fee in percent"), "vat": ("PRINT_VAT_PERCENT", "VAT in our price"), "cost_vat": ("PRINT_COST_VAT_PERCENT", "VAT on the printer's bill"),
         "fee_fixed": ("STRIPE_FEE_FIXED_PENCE", "Stripe's fixed fee"), "least": ("PRINT_MIN_MARGIN_PENCE", "Least profit on an order")}


def rate_values():
    """{rate: its value, or None when it is missing}. What is filled in under Set-up in the admin comes before .env."""
    row = PrintRates.objects.filter(pk=1).first()
    env = {"fee_percent": settings.STRIPE["fee_percent"], "fee_fixed": settings.STRIPE["fee_fixed_pence"], "vat": settings.PRINT_VAT_PERCENT,
           "cost_vat": settings.PRINT_COST_VAT_PERCENT, "least": settings.PRINT_MIN_MARGIN_PENCE}
    found = {}
    for name in RATES:
        own = getattr(row, name, None)
        value = env[name] if own is None else own
        if name in ("fee_percent", "vat", "cost_vat") and value is not None:
            try:
                value = Decimal(value)
                value = value if 0 <= value < 100 else None
            except InvalidOperation:
                value = None
        found[name] = value
    return found


def _rates():
    """(the rates, the names of those that are missing)"""
    found = rate_values()
    lost = [RATES[name][0] for name, value in found.items() if value is None]
    if lost and samples():
        return Rates(Decimal("1.5"), 20, Decimal(0), Decimal(0), 1), []
    return (None, lost) if lost else (Rates(**found), [])


def rates():
    found, lost = _rates()
    if lost:
        raise NotSetUp(f"Missing under Set-up in the admin: {', '.join(words for key, words in RATES.values() if key in lost)}.")
    return found


def least_margin(product_id):
    own = setup_of(product_id).min_margin_pence
    return rates().least if own is None else own


def missing(product_id):
    """What has to be done before this edition can be sold in print: words for the admin, or nothing."""
    setup, todo = setup_of(product_id), _rates()[1]
    if samples():
        return []
    if not payments.provider():
        todo.append(payments.why_not())
    if settings.BOOKVAULT["provider"] == "off":
        todo.append("BOOKVAULT_API_KEY")
    if not settings.PUBLIC_SITE_URL.startswith("https://"):
        todo.append("PUBLIC_SITE_URL with https, where the printer fetches the files")
    if not settings.EMAIL_READY:
        todo.append("RESEND_API_KEY and EMAIL_FROM")
    if not setup.cover_confirmed:
        todo.append("The printer's word that our orders get the 250 gsm gloss cover")
    if not setup.duplex_confirmed:
        todo.append("The printer's word that the inside of the cover is printed")
    if not setup.proof_approved:
        todo.append("A printed proof, checked by hand")
    return todo


def on_sale(product_id):
    return samples() or setup_of(product_id).selling and not missing(product_id)


def _working(day, count):
    """The working day (Monday to Friday) `count` working days after `day`."""
    while count:
        day += timedelta(days=1)
        count -= day.weekday() < 5
    return day


def arrival(start=None):
    """(earliest, latest) day a printed copy paid on `start` usually arrives: the printer's days, then Royal Mail's. An estimate."""
    row = PrintRates.objects.get_or_create(pk=1)[0]
    day = timezone.localdate(start) if start else timezone.localdate()
    return _working(day, row.making_from + row.post_from), _working(day, max(row.making_to, row.making_from) + max(row.post_to, row.post_from))


def said_day(day):
    return f"{day:%a} {day.day} {day:%B}"


def arrival_words(dates=None):
    """“Tue 6 – Fri 9 January”, or across two months “Tue 30 December – Fri 2 January”."""
    first, last = dates or arrival()
    if first == last:
        return said_day(first)
    return f"{first:%a} {first.day}{'' if first.month == last.month else f' {first:%B}'} – {said_day(last)}"


def makeable(product_id):
    """Whether the printer can make this edition at all, by its last answers about papers and pages (check_bookvault): not when every
    number of pages was refused. Before it was asked we cannot know, and the edition is offered."""
    rows = setup_of(product_id).checked.get("rows") or []
    return not rows or any("error" not in row for row in rows)


def postcode_of(words):
    """A postcode of the United Kingdom as it is written, or Blocked."""
    found = POSTCODE.fullmatch(" ".join(words.upper().split()))
    if not found:
        raise Blocked("Please check the postcode.")
    if found[1].startswith(OUTSIDE):
        raise Blocked("We do not deliver printed copies to the Channel Islands or the Isle of Man yet. You can take the PDF instead.")
    return f"{found[1]} {found[2]}"


@dataclass(frozen=True)
class Offer:
    made: Made
    service: Service
    production: int
    delivery: int
    tax: int
    vat: int
    fee: int
    margin: int

    def fields(self):
        """As an Order keeps them."""
        return {"made": asdict(self.made), "production_pence": self.production, "delivery_pence": self.delivery, "tax_pence": self.tax, "vat_pence": self.vat,
                "fee_pence": self.fee, "service_id": self.service.id, "service_name": self.service.name, "service_tracked": self.service.tracked}


def _up(value):
    return int(value.to_integral_value(ROUND_CEILING))


def reckon(product, made, service, income=None):
    """`income`: what comes in, when it is not the price."""
    rate, price = rates(), product.price_pence if income is None else income
    tax = _up((made.production_pence + service.pence) * rate.cost_vat / 100)
    vat = _up(price * rate.vat / (100 + rate.vat))
    fee = _up(price * rate.fee_percent / 100) + rate.fee_fixed if price else 0
    return Offer(made, service, made.production_pence, service.pence, tax, vat, fee, price - made.production_pence - service.pence - tax - vat - fee)


def offer(product_id, pages, postcode, income=None, least=None, copies=1):
    """The offer of the printer for `copies` copies in one parcel to this postcode, by Royal Mail: with tracking when enough is left,
    otherwise the cheapest. Never another carrier in its place. Blocked when there is none or too little is left; PrinterError and
    PrinterDown pass through. The least margin is for each copy."""
    product, ask = get_product(product_id), printer()
    one = ask.made(product_id, pages)
    made = replace(one, production_pence=one.production_pence * copies, weight_g=one.weight_g * copies)
    mail = sorted((s for s in ask.deliveries(product_id, pages, postcode, made.sku, copies) if s.royal_mail), key=lambda s: s.pence)
    if not mail:
        raise Blocked(NOWHERE, f"The printer offers no Royal Mail delivery to {postcode}.")
    least = least_margin(product_id) * copies if least is None else least
    income = product.price_pence * copies if income is None else income
    for service in [s for s in mail if s.tracked][:1] + mail[:1]:
        found = reckon(product, made, service, income)
        if found.margin >= least:
            return found
    raise Blocked(LATER, f"Only £{found.margin / 100:.2f} would be left, less than the £{least / 100:.2f} wanted.")


def for_sale(product_id, pages, postcode, copies=1, income=None):
    """offer() for a customer: every reason against it is one they can read."""
    product = get_product(product_id)
    if not 1 <= copies <= MOST_COPIES:
        raise Blocked(f"One order holds 1 to {MOST_COPIES} copies.")
    if pages not in product.pages:
        raise Blocked(f"{product.name} is printed with {', '.join(map(str, product.pages[:-1]))} or {product.pages[-1]} pages, and this magazine has {pages}.")
    if not on_sale(product_id):
        raise Blocked(LATER, "This edition is not on sale in print.")
    try:
        return offer(product_id, pages, postcode, income, copies=copies)
    except PrinterDown as exc:                  # no answer: we do not know, and say so
        raise Blocked(UNSURE, str(exc)) from exc
    except PrinterError as exc:
        raise Blocked(LATER, str(exc)) from exc


def prints_to(code):
    """Whether a printed copy can be ordered for this country: ticked in the admin, and one we are ready for."""
    return code in settings.PRINT_COUNTRIES and countries.prints_in(code)
