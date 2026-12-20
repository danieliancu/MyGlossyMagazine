"""What a printed copy costs us and what is left, before anybody pays. In pence; nothing here is guessed: a missing rate stops the sale."""
import re
from dataclasses import asdict, dataclass
from decimal import ROUND_CEILING, Decimal, InvalidOperation

from django.conf import settings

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


LATER = "Printed copies cannot be ordered just now. Nothing was charged. You can take the PDF, or try again later."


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


def offer(product_id, pages, postcode, income=None, least=None):
    """The offer of the printer for one copy to this postcode, by Royal Mail: with tracking when enough is left, otherwise the cheapest.
    Never another carrier in its place. Blocked when there is none or too little is left; PrinterError and PrinterDown pass through."""
    product, ask = get_product(product_id), printer()
    made = ask.made(product_id, pages)
    mail = sorted((s for s in ask.deliveries(product_id, pages, postcode, made.sku) if s.royal_mail), key=lambda s: s.pence)
    if not mail:
        raise Blocked("We cannot deliver a printed copy to this postcode yet. You can take the PDF instead.", f"The printer offers no Royal Mail delivery to {postcode}.")
    least = least_margin(product_id) if least is None else least
    for service in [s for s in mail if s.tracked][:1] + mail[:1]:
        found = reckon(product, made, service, income)
        if found.margin >= least:
            return found
    raise Blocked(LATER, f"Only £{found.margin / 100:.2f} would be left, less than the £{least / 100:.2f} wanted.")


def for_sale(product_id, pages, postcode):
    """offer() for a customer: every reason against it is one they can read."""
    product = get_product(product_id)
    if pages not in product.pages:
        raise Blocked(f"{product.name} is printed with {', '.join(map(str, product.pages[:-1]))} or {product.pages[-1]} pages, and this magazine has {pages}.")
    if not on_sale(product_id):
        raise Blocked(LATER, "This edition is not on sale in print.")
    try:
        return offer(product_id, pages, postcode)
    except (PrinterError, PrinterDown) as exc:
        raise Blocked(LATER, str(exc)) from exc


def prints_to(code):
    """Whether a printed copy can be ordered for this country: ticked in the admin, and one we are ready for."""
    return code in settings.PRINT_COUNTRIES and countries.prints_in(code)
