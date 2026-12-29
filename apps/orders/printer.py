"""The printer, behind a few plain questions. Bookvault is the only one; another would answer the same.

    made(product, pages)                 -> Made: what one copy costs to produce, its spine and the size of its cover
    deliveries(product, pages, postcode) -> [Service]: how it can be sent to this postcode
    validate(job)                        -> [problems], without placing anything
    place(job)                           -> the printer's number
    find(reference)                      -> Placed, or None when the printer has no such order

The documentation of version 4 (https://api.bookvault.app/docs.html, read in December 2026) has no field for the paper of the
cover, for printing inside the cover or for toner on orders without a catalogue title: see `PrintSetup`.
"""
import json
import re
from dataclasses import asdict, dataclass, replace
from decimal import ROUND_HALF_UP, Decimal

import httpx
from django.conf import settings
from django.utils import timezone

from apps.magazines.products import HEIGHT_MM, WIDTH_MM, get_product

BLEED_MM = 3


STAPLED_SPINE = 3       # mm at most that a stapled cover is wider than the pages for their thickness (32 inside: 1.8 mm)


class PrinterError(Exception):
    """The printer said no. The same order would be refused again."""


class PrinterDown(Exception):
    """No clear answer: not reached, too slow or an error over there. Whatever was asked may have happened."""


class NotSetUp(PrinterError):
    """Something we have to configure or confirm first."""


@dataclass(frozen=True)
class Made:
    sku: str
    production_pence: int
    spine_mm: float
    cover_width_mm: int
    cover_height_mm: int
    weight_g: int


@dataclass(frozen=True)
class Service:
    id: int
    name: str
    tracked: bool
    pence: int
    notes: str = ""

    @property
    def royal_mail(self):
        return "royal mail" in self.name.lower()


@dataclass(frozen=True)
class Job:
    """One magazine, in one or more copies, as it is sent to the printer: one parcel, one address."""
    reference: str
    product: str
    pages: int
    sku: str
    title: str
    service_id: int
    address: dict
    cover_url: str
    inside_url: str
    copies: int = 1


STAGES = ["Created", "Acknowledged", "SentToPrint", "Batched", "Printed", "Dispatched", "Invoiced"]


@dataclass(frozen=True)
class Placed:
    id: str
    reference: str = ""
    stage: str = "Created"
    gone: bool = False                  # deleted over there
    draft: bool = False
    print_at: str | None = None
    shipped_at: str | None = None
    carrier: str = ""
    tracking_number: str = ""
    tracking_url: str = ""
    production_pence: int | None = None
    delivery_pence: int | None = None
    tax_pence: int | None = None
    pay_link: str = ""                  # our account with the printer has no money

    def reached(self, stage):
        return STAGES.index(self.stage) >= STAGES.index(stage)


def pence(pounds):
    return int((Decimal(str(pounds or 0)) * 100).quantize(Decimal(1), ROUND_HALF_UP))


def plain(words):
    return re.sub(r"[^a-z0-9]", "", str(words).lower())


class Bookvault:
    """Version 4 of its API."""
    simulated = False

    def __init__(self, transport=None):
        self.http = httpx.Client(base_url=settings.BOOKVAULT["url"], timeout=settings.BOOKVAULT["timeout"], transport=transport,
                                 headers={"x-bookvault-api-key": settings.BOOKVAULT["key"], "Accept": "application/json"})
        self.lists = {}
        self._weights = {}      # (edition, pages) -> grams of one copy, from made()

    def _ask(self, method, path, missing=None, **more):
        try:
            answer = self.http.request(method, path, **more)
        except httpx.HTTPError as exc:
            raise PrinterDown(f"The printer could not be reached ({type(exc).__name__}).") from exc
        if answer.status_code == 404 and missing is not None:
            return missing
        if answer.status_code in (401, 403):
            raise NotSetUp("The printer does not accept our API key.")
        if answer.status_code in (408, 409, 425, 429) or answer.status_code >= 500:
            raise PrinterDown(f"The printer answered with an error ({answer.status_code}).")
        try:
            data = json.loads(answer.text, parse_float=Decimal) if answer.text.strip() else {}
        except ValueError as exc:
            if answer.is_success:
                raise PrinterDown("The printer's answer could not be read.") from exc
            data = {}
        if not answer.is_success:
            raise PrinterError(f"The printer refused this ({answer.status_code}). {self._said(data)}".strip())
        return data

    @staticmethod
    def _said(data):
        if isinstance(data, dict):
            rows = data.get("messages") or data.get("errors") or [data.get("message") or data.get("title") or ""]
            rows = rows.values() if isinstance(rows, dict) else rows
            return " ".join(str(r.get("message") or r.get("errorText") or "") if isinstance(r, dict) else str(r) for r in rows)[:300].strip()
        return str(data)[:300]

    def _code(self, kind, name):
        """The number of a paper in the printer's own list."""
        if kind not in self.lists:
            self.lists[kind] = self._ask("GET", "/v4/codelist", params={"type": kind})
        found = [row["id"] for row in self.lists[kind] if plain(row["value"]) == plain(name)]
        if len(found) != 1:
            raise NotSetUp(f"“{name}” is not in the printer's list {kind}. Copy its name from there into config/products.json.")
        return found[0]

    def made(self, product_id, pages):
        product = get_product(product_id)
        spec, inside = product.print, product.inside(pages)
        data = self._ask("POST", "/v4/title/calculate", params={"calculationType": "Full"}, json={"specifications": {
            "monoPages": 0, "colourPages": inside, "binding": spec.binding, "lamination": spec.lamination, "premium": False,
            "dimensions": {"height": HEIGHT_MM, "width": WIDTH_MM, "unit": "Millimeter"},
            "stocks": {"textStock": self._code("TextStocks", spec.text_stock), "coverStock": self._code("CoverStocks", spec.cover_stock)}}})
        facts = data.get("specifications") or {}
        prices = [p for p in data.get("pricing") or [] if ((p.get("partner") or {}).get("originCountry") or {}).get("isoCode") == "GB"]
        if len(prices) != 1 or (prices[0].get("partner") or {}).get("currencyID") != "GBP":
            raise PrinterError("The printer gave no price in pounds for the United Kingdom.")
        if not prices[0].get("canPrint") or not prices[0].get("price"):
            raise PrinterError(f"The printer cannot make {product.name} with {pages} pages. {' '.join(prices[0].get('messages') or [])}".strip())
        if facts.get("colourPages") not in (None, inside):
            raise PrinterError("The printer counted other pages than we sent.")
        size = data.get("coverSizing") or facts.get("coverSizing") or {}
        if spec.binding == "PerfectBound":
            spine = float(facts.get("spine") or 0)
        else:       # stapled: the cover wraps round the pages, as wide as they are thick (the printer's width, to the millimetre)
            spine = max(float(size.get("expectedWidth") or 0) - (2 * BLEED_MM if size.get("hasBleed", True) else 0) - 2 * WIDTH_MM, 0.0)
            spine = spine if spine <= STAPLED_SPINE else 0.0        # wider is no stapled magazine of ours: the size is refused below
        self._fits(spec.binding, spine, size)
        sku = self._ask("POST", "/v4/order/transientsku", json={
            "stockWeight": spec.text_gsm, "coated": True, "creamy": False, "lamination": spec.lamination, "binding": spec.binding,
            "height": HEIGHT_MM, "width": WIDTH_MM}).get("sku")
        if not sku:
            raise PrinterError("The printer gave no product code.")
        self._weights[product_id, pages] = int(facts.get("weight") or 0)
        return Made(sku, pence(prices[0]["price"]), spine, int(size["expectedWidth"]), int(size["expectedHeight"]), int(facts.get("weight") or 0))

    @staticmethod
    def _fits(binding, spine, size):
        """Whether the cover the printer expects is the one we draw: back, spine and front, with 3 mm around them."""
        if binding == "PerfectBound" and not 0.5 <= spine <= 60:
            raise PrinterError("The printer gave no spine for this paper and number of pages.")
        width, height, bleed = size.get("expectedWidth"), size.get("expectedHeight"), size.get("requiredBleed")
        if not width or not height:
            raise PrinterError("The printer gave no size for the cover.")
        flat = 2 * WIDTH_MM + spine
        if bleed not in (None, 0, BLEED_MM) or not any(
                abs(width - flat - more) <= 1.5 and abs(height - HEIGHT_MM - more) <= 1.5 for more in (0, 2 * BLEED_MM)):
            raise PrinterError(f"The printer expects a cover of {width} × {height} mm, and ours is {flat + 6:.1f} × {HEIGHT_MM + 6} mm with bleed.")

    @staticmethod
    def _line(product_id, pages, sku, title="Magazine", files=None, copies=1):
        return {"lineNumber": 1, "quantity": copies, "transient": {
            "productSku": sku, "lineTitle": title[:60], "monoPages": 0, "colourPages": get_product(product_id).inside(pages), **({"files": files} if files else {})}}

    def deliveries(self, product_id, pages, postcode, sku, copies=1):
        try:
            data = self._ask("POST", "/v4/dispatch", json={
                "orderLines": [self._line(product_id, pages, sku, copies=copies)], "countryCode": "GB", "areaCode": postcode, "serviceLevel": "NotSpecified",
                "partner": "Bookvault_UK", "currency": "GBP", "shipmentDate": timezone.now().isoformat()})
        except PrinterDown:
            # Bookvault's estimate by order lines fails on their side (500, December 2026): the same services by the weight of the parcel,
            # which they weigh with its packing themselves.
            weight = self._weights.get((product_id, pages)) or self.made(product_id, pages).weight_g
            data = self._ask("GET", "/v4/dispatch", params={"countryCode": "GB", "areaCode": postcode, "weight": max(weight * copies, 1),
                                                           "partner": "Bookvault_UK"})
        return [Service(int(s["servID"]), " ".join(dict.fromkeys(t for t in (s.get("serviceName"), s.get("serviceDetail")) if t))[:120], bool(s.get("tracked")),
                        pence(s["deliveryTotal"]), s.get("notes") or "") for s in data.get("services") or [] if s.get("deliveryTotal")]

    def _order(self, job):
        where = job.address
        return {"docRef": job.reference, "partner": "Bookvault_UK", "productionLevel": "Standard",
                "address": {"addressee": where["name"], "address1": where["line1"], "address2": where["line2"], "town": where["town"], "county": where["county"],
                            "postCode": where["postcode"], "countryCode": "GB", "telNumber": where["phone"]},
                "dispatchRequest": {"requestedService": "Specified", "requestedServID": [job.service_id]},
                "orderLines": [self._line(job.product, job.pages, job.sku, job.title, {"Cover": job.cover_url, "Text": job.inside_url}, job.copies)]}

    def validate(self, job):
        data = self._ask("POST", "/v4/order/validate", params={"type": "Full"}, json=self._order(job))
        if data.get("valid") is True:
            return []
        return [m.get("message") or m.get("errorText") for m in data.get("messages") or [] if m.get("level") == "Error"] or ["The printer did not accept the order."]

    def place(self, job):
        data = self._ask("POST", "/v4/order", params={"payMethod": "Credit"}, json=self._order(job))
        if not data.get("podRef"):
            raise PrinterDown("The printer did not give the order a number.")
        return str(data["podRef"])

    def find(self, reference, kind="DocRef"):
        data = self._ask("GET", "/v4/order", missing={}, params={"type": kind, "value": reference})
        if not data:
            return None
        known, about = data.get("identification") or {}, data.get("metadata") or {}
        sent = data.get("fulfillment") or {}
        progress, track, money = sent.get("progress") or {}, sent.get("trackingDetails") or {}, (data.get("financials") or {}).get("orderCost") or {}
        if not known.get("podRef"):
            raise PrinterDown("The printer's answer has no order in it.")
        stage = progress.get("status") if progress.get("status") in STAGES else "Created"
        amount = lambda *names: sum(pence(money[n]) for n in names if money.get(n)) if money.get("grandTotal") else None
        return Placed(
            id=str(known["podRef"]), reference=known.get("docRef") or "", stage=stage, gone=about.get("status") == "Deleted", draft=about.get("status") in ("Draft", "BatchPayment"),
            print_at=progress.get("printSent") if progress.get("isPrintSent") else None,
            shipped_at=progress.get("dispatched") if progress.get("isDispatched") else None,
            carrier=track.get("servName") or (sent.get("service") or {}).get("serviceName") or "",
            tracking_number=(track.get("trackingNumber") or "") if track.get("tracked") else "", tracking_url=(track.get("combinedURL") or "") if track.get("tracked") and track.get("trackingNumber") else "",
            production_pence=amount("productionCost", "extrasCost", "surcharges"), delivery_pence=amount("dispatchCost"), tax_pence=amount("tax"), pay_link=money.get("paymentLink") or "")


class Simulated:
    """For this computer and for the tests: answers like the printer, and nothing leaves. Its prices are made up."""
    simulated = True
    services = [Service(1, "Royal Mail 2nd Class", False, 310), Service(2, "Royal Mail Tracked 48", True, 390), Service(3, "DPD Next Day", True, 720)]
    problems, down = [], ""                     # what validate() finds; which question gets no answer

    def __init__(self, transport=None):
        pass

    @staticmethod
    def placed():
        """{reference: Placed}, in a file: the worker places an order, and the admin's “next step” button moves it on."""
        path = settings.WORKING_DIR / "simulated_printer.json"
        return {k: Placed(**v) for k, v in json.loads(path.read_text("utf-8")).items()} if path.exists() else {}

    @classmethod
    def put(cls, reference, **changes):
        rows = cls.placed()
        rows[reference] = replace(rows.get(reference) or Placed(id=str(900001 + len(rows)), reference=reference), **changes)
        (settings.WORKING_DIR / "simulated_printer.json").write_text(json.dumps({k: asdict(v) for k, v in rows.items()}), "utf-8")
        return rows[reference]

    @classmethod
    def next_step(cls, reference):
        """What the printer would do next."""
        now, before = cls.placed().get(reference), {"print_at": timezone.now().isoformat()}
        if now is None or now.reached("Dispatched"):
            return now
        if not now.reached("SentToPrint"):
            return cls.put(reference, stage="SentToPrint", **before)
        return cls.put(reference, stage="Dispatched", shipped_at=timezone.now().isoformat(), carrier="Royal Mail Tracked 48", tracking_number="TEST123456789GB",
                       tracking_url="https://www.royalmail.com/track-your-item", production_pence=530, delivery_pence=390, tax_pence=0)

    def _try(self, what):
        if type(self).down == what:
            raise PrinterDown("The printer could not be reached (simulated).")

    def made(self, product_id, pages):
        self._try("made")
        product = get_product(product_id)
        inside = product.inside(pages)
        spine = round(inside / 2 * product.print.text_gsm * .0009 + .55, 1) if product.print.binding == "PerfectBound" else 0.0
        return Made(f"{product.print.text_gsm}CWG{'PB' if spine else 'SS'}297H210W", 250 + 8 * inside, spine, round(420 + spine), 297, 80 + 5 * inside)

    def deliveries(self, product_id, pages, postcode, sku, copies=1):
        self._try("deliveries")
        return list(type(self).services)

    def validate(self, job):
        self._try("validate")
        return list(type(self).problems)

    def place(self, job):
        self._try("place")
        number = self.put(job.reference).id
        self._try("place, but it arrives")
        return number

    def find(self, reference, kind="DocRef"):
        self._try("find")
        if kind == "PodRef":
            return next((p for p in self.placed().values() if p.id == reference), None)
        return self.placed().get(reference)


def printer():
    """The one in use, or NotSetUp."""
    which = settings.BOOKVAULT["provider"]
    if which == "bookvault" and settings.BOOKVAULT["key"]:
        return Bookvault()
    if which == "simulated":
        return Simulated()
    raise NotSetUp("The printer is not connected yet.")


def as_row(made):
    return asdict(made)
