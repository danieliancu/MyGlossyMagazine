"""Printed magazines: what was ordered, frozen as it was approved, and what became of it.

Three things are kept apart: whether it is paid (access.Payment), how far the printer is (`production`) and whether it was
sent (`shipped_at`). `review` is a reason to stop and look, whatever the others say.
"""
import secrets

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver

from apps.access.models import Payment

LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"         # none that is read as another one


def new_reference():
    return "SE-" + "".join(secrets.choice(LETTERS) for _ in range(8))


def new_token():
    return secrets.token_urlsafe(32)


class Order(models.Model):
    WAITING, PREPARING, READY, SENDING, SENT, PRINTING, PRINTED, CANCELLED = (
        "waiting", "preparing", "ready", "sending", "sent", "printing", "printed", "cancelled")
    STATES = [(WAITING, "Waiting for payment"), (PREPARING, "Making the print files"), (READY, "Ready to send"), (SENDING, "Being sent"),
              (SENT, "Accepted by the printer"), (PRINTING, "In production"), (PRINTED, "Printed"), (CANCELLED, "Cancelled")]
    BEFORE_SENDING = (WAITING, PREPARING, READY)
    AT_PRINTER = (SENT, PRINTING, PRINTED)

    reference = models.CharField(max_length=20, unique=True, default=new_reference, editable=False)
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="orders")
    reprint_of = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="reprints")       # put right by us, free
    copy_of = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="copied_again")         # another copy, paid again
    issue = models.ForeignKey("magazines.Issue", null=True, blank=True, on_delete=models.SET_NULL, related_name="orders")

    # the magazine as it was approved
    title = models.CharField(max_length=60)
    product = models.CharField(max_length=20)
    pages = models.PositiveSmallIntegerField()               # in all, with the four faces of the cover
    delivered_at = models.DateTimeField(null=True, blank=True)
    delivered_by = models.CharField(max_length=20, blank=True, default="")    # "the customer", or who marked it in the admin
    gift = models.BooleanField(default=False)                 # sent straight to the person it is for
    gift_note = models.CharField(max_length=200, blank=True, default="")      # only when the printer takes one (PrintRates.gift_notes_open)
    copies = models.PositiveSmallIntegerField(default=1)     # in one parcel; price_pence is for all of them
    revision = models.PositiveIntegerField()
    frozen = models.JSONField()                              # {"units": [{first_page, span, instance}]}, as they are printed

    # where it goes
    name = models.CharField("recipient", max_length=80)
    line1 = models.CharField("address", max_length=100)
    line2 = models.CharField("address, second line", max_length=100, blank=True)
    town = models.CharField(max_length=60)
    county = models.CharField(max_length=60, blank=True)
    postcode = models.CharField(max_length=10)
    country = models.CharField(max_length=2, default="GB")
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)

    # the offer of the printer, in pence, and what we expect to keep
    price_pence = models.PositiveIntegerField()              # what the customer pays; delivery is free
    delivery_charged_pence = models.PositiveIntegerField(default=0)
    quoted_at = models.DateTimeField(null=True, blank=True)
    production_pence = models.PositiveIntegerField(null=True, blank=True)
    delivery_pence = models.PositiveIntegerField(null=True, blank=True)
    tax_pence = models.PositiveIntegerField(null=True, blank=True)       # on the printer's bill, when we cannot claim it back
    vat_pence = models.PositiveIntegerField(null=True, blank=True)       # inside our own price
    fee_pence = models.PositiveIntegerField(null=True, blank=True)
    service_id = models.IntegerField(null=True, blank=True)
    service_name = models.CharField(max_length=120, blank=True)
    service_tracked = models.BooleanField(null=True, blank=True)
    made = models.JSONField(default=dict, blank=True)        # sku, spine and size of the cover, for exactly this paper and these pages
    # what it did cost, once the printer and Stripe have said so
    real_production_pence = models.PositiveIntegerField(null=True, blank=True)
    real_delivery_pence = models.PositiveIntegerField(null=True, blank=True)
    real_tax_pence = models.PositiveIntegerField(null=True, blank=True)

    production = models.CharField(max_length=12, choices=STATES, default=WAITING, db_index=True)
    review = models.CharField("needs manual review", max_length=400, blank=True, default="")
    simulated = models.BooleanField(default=False)            # not paid with real money: never sent to a real printer
    provider_id = models.CharField("printer's number", max_length=40, blank=True, db_index=True)
    provider_stage = models.CharField(max_length=20, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    lookups = models.PositiveSmallIntegerField(default=0)    # times we asked whether an uncertain order had arrived
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    created_at = models.DateTimeField(auto_now_add=True)
    received_at = models.DateTimeField(null=True, blank=True)        # paid, as Stripe confirmed
    sending_at = models.DateTimeField(null=True, blank=True)
    retry_at = models.DateTimeField(null=True, blank=True)           # after an error over there: not before this moment
    production_at = models.DateTimeField(null=True, blank=True)      # in print, as the printer confirmed
    shipped_at = models.DateTimeField(null=True, blank=True)         # on its way, as the printer confirmed
    synced_at = models.DateTimeField(null=True, blank=True)
    carrier = models.CharField(max_length=120, blank=True)
    tracking_number = models.CharField(max_length=80, blank=True)
    tracking_url = models.URLField(max_length=500, blank=True)

    # when it should arrive, as we said before payment: an estimate, never a promise. A delay is told once, see apps/orders/delays.py
    arrives_from = models.DateField(null=True, blank=True)
    arrives_by = models.DateField(null=True, blank=True)
    new_estimate = models.DateField("new estimate of arrival", null=True, blank=True)
    # worked out once, when the printer confirmed it was sent: that day and Royal Mail's days. Said to the customer only when it is later
    ship_from = models.DateField("arrives from, by the day it was sent", null=True, blank=True, editable=False)
    ship_by = models.DateField("arrives by, by the day it was sent", null=True, blank=True, editable=False)
    delay_note = models.CharField("what the customer reads about the delay", max_length=400, blank=True, default="")
    delays = models.PositiveSmallIntegerField(default=0, editable=False)          # delays told so far, each with one email
    delay_told_at = models.DateTimeField(null=True, blank=True, editable=False)
    delay_told_for = models.DateField(null=True, blank=True, editable=False)     # the date that was at risk, or the new one, when told
    delay_quiet = models.BooleanField("tell the customer nothing about a delay", default=False)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["payment"], condition=models.Q(reprint_of=None), name="one_order_per_payment")]

    def __str__(self):
        return self.reference

    @property
    def total(self):
        return f"£{self.price_pence / 100:.2f}"

    @property
    def copies_said(self):
        return "" if self.copies == 1 else f"{self.copies} copies"

    @property
    def active(self):
        """Paid and not on its way yet: its files and its magazine have to stay."""
        return bool(self.received_at) and not self.shipped_at and self.production != self.CANCELLED

    @property
    def holding(self):
        """Its magazine has to stay as well: somebody may be paying for it right now."""
        return self.active or self.production == self.WAITING and self.payment.state == Payment.PENDING

    @property
    def sent(self):
        return self.production in self.AT_PRINTER

    @property
    def has_feedback(self):
        return hasattr(self, "feedback")

    def cost(self):
        """{what: pence or None}, and which of them are only estimated."""
        real = {"production": self.real_production_pence, "delivery": self.real_delivery_pence, "tax": self.real_tax_pence, "vat": self.vat_pence, "fee": self.payment.fee_pence}
        planned = {"production": self.production_pence, "delivery": self.delivery_pence, "tax": self.tax_pence, "vat": self.vat_pence, "fee": self.fee_pence}
        if self.reprint_of_id:
            real["fee"] = real["vat"] = 0
        if self.production == self.CANCELLED and not self.provider_id:       # stopped before the printer: nothing printed or posted
            real |= {k: 0 for k in ("production", "delivery", "tax") if real[k] is None}
        if real["vat"] and self.payment.refunded_pence and self.price_pence:  # VAT only on what we kept; Stripe keeps its fee
            real["vat"] = round(real["vat"] * self.income_pence / self.price_pence)
        return {k: real[k] if real[k] is not None else planned[k] for k in planned}, {k for k in planned if real[k] is None}

    @property
    def income_pence(self):
        """A reprint brings nothing in. What was given back is gone."""
        return 0 if self.reprint_of_id else max(self.price_pence - self.payment.refunded_pence, 0)

    @property
    def margin_pence(self):
        costs = self.cost()[0]
        return None if any(v is None for v in costs.values()) else self.income_pence - sum(costs.values())

    @property
    def margin_percent(self):
        return round(100 * self.margin_pence / self.income_pence, 1) if self.margin_pence is not None and self.income_pence else None

    @property
    def steps(self):
        """Order received, In production, Shipped: each only once it was confirmed, never because time has passed."""
        moments = [("Order received", self.received_at, "receipt_long"), ("In production", self.production_at, "print"), ("Shipped", self.shipped_at, "local_shipping"),
                   ("Delivered", self.delivered_at, "home")]
        last = max([i for i, (_, at, _) in enumerate(moments) if at], default=-1)
        return [{"name": name, "at": at, "icon": icon, "state": "now" if i == last else "done" if i < last else "later"} for i, (name, at, icon) in enumerate(moments)]

    @property
    def carrier_said(self):
        return self.carrier or self.service_name

    def tell(self, text, tone="plain", by=""):
        self.events.create(text=text[:500], tone=tone, by=by[:150])

    @property
    def address(self):
        return [part for part in (self.name, self.line1, self.line2, self.town, self.county, self.postcode) if part]


class OrderEvent(models.Model):
    """The history of an order. Only ever added to."""
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="events")
    at = models.DateTimeField(auto_now_add=True)
    text = models.CharField(max_length=500)
    tone = models.CharField(max_length=5, default="plain")       # as in apps/access/show.py
    by = models.CharField(max_length=150, blank=True)            # who, when it was a person

    class Meta:
        ordering = ["-at", "-pk"]

    def __str__(self):
        return self.text


class OrderFile(models.Model):
    """One of the two print files. Private: the printer fetches it with a link that nobody can guess and that ends."""
    COVER, INSIDE = "cover", "inside"
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="files")
    kind = models.CharField(max_length=6, choices=[(COVER, "Cover"), (INSIDE, "Inside pages")])
    filename = models.CharField(max_length=120)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveBigIntegerField()
    report = models.JSONField(default=dict)
    token = models.CharField(max_length=64, unique=True, default=new_token, editable=False)
    open_until = models.DateTimeField(null=True, blank=True)
    fetched_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["order", "kind"], name="one_file_of_each_kind")]

    def __str__(self):
        return f"{self.order}, {self.get_kind_display().lower()}"

    @property
    def path(self):
        return settings.ORDERS_DIR / self.filename


class Hook(models.Model):
    """A message from Stripe or the printer. Each is handled once, however often it is sent."""
    source = models.CharField(max_length=10)
    event_id = models.CharField(max_length=120)
    kind = models.CharField(max_length=60)
    at = models.DateTimeField(auto_now_add=True)
    done = models.BooleanField(default=False)

    class Meta:
        ordering = ["-at"]
        constraints = [models.UniqueConstraint(fields=["source", "event_id"], name="one_row_per_event")]
        verbose_name, verbose_name_plural = "message received", "messages received"

    def __str__(self):
        return f"{self.source}: {self.kind}"


class Mail(models.Model):
    """An email about an order. `key` says what it is about, so that it is sent once; only the email itself is tried again."""
    WAITING, SENT, FAILED = "waiting", "sent", "failed"
    key = models.CharField(max_length=60, unique=True)
    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name="mails")
    order = models.ForeignKey(Order, null=True, blank=True, on_delete=models.CASCADE, related_name="mails")
    state = models.CharField(max_length=8, default=WAITING)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_at = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=300, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name, verbose_name_plural = "email", "emails"

    def __str__(self):
        return self.key


class PrintSetup(models.Model):
    """One row for each edition: whether it can be ordered in print and who sends it to the printer."""
    product = models.CharField("edition", max_length=20, primary_key=True)
    selling = models.BooleanField("printed copies on sale", default=False)
    automatic = models.BooleanField("send to print automatically", default=False,
                                    help_text="Off: every order waits for “Approve & send to print”. Turn it on after about five real orders without problems.")
    cover_confirmed = models.BooleanField("the printer confirmed the 250 gsm gloss cover for orders from us", default=False)
    duplex_confirmed = models.BooleanField("the printer confirmed printing on the inside of the cover", default=False)
    proof_approved = models.BooleanField("a printed proof was checked by hand", default=False)
    min_margin_pence = models.IntegerField("least profit on an order, in pence", null=True, blank=True,
                                                   help_text="Empty: the one for all editions, under Set-up.")
    stop_after = models.PositiveSmallIntegerField("stop automatic sending after this many errors in a row", default=3)
    failures = models.PositiveSmallIntegerField("errors in a row now", default=0, editable=False)
    stopped = models.CharField("why automatic sending stopped", max_length=300, blank=True, default="", editable=False)
    checked = models.JSONField(default=dict, editable=False)      # the last answers of `manage.py check_bookvault`

    class Meta:
        ordering = ["-product"]
        verbose_name, verbose_name_plural = "edition for print", "editions for print"

    def __str__(self):
        from apps.magazines.products import get_product

        return get_product(self.product).name


class PrintRates(models.Model):
    """One row. What is empty here is taken from .env. Never guessed: a missing rate stops the sale."""
    PERCENT = {"max_digits": 5, "decimal_places": 2, "null": True, "blank": True, "validators": [MinValueValidator(0), MaxValueValidator(99)]}
    fee_percent = models.DecimalField("Stripe's fee, in percent", help_text="From your own contract with Stripe, for example 1.5.", **PERCENT)
    fee_fixed = models.PositiveIntegerField("Stripe's fixed fee, in pence", null=True, blank=True, help_text="What Stripe adds for every payment.")
    vat = models.DecimalField("VAT in our price, in percent", help_text="0 when there is none. Ask your accountant.", **PERCENT)
    cost_vat = models.DecimalField("VAT on the printer's bill that we cannot claim back, in percent", help_text="0 when there is none. Ask your accountant.", **PERCENT)
    least = models.PositiveIntegerField("least profit on an order, in pence", null=True, blank=True, help_text="No order is taken or sent that leaves less. An edition can have its own.")
    making_from = models.PositiveSmallIntegerField("working days the printer needs, at least", default=3, validators=[MaxValueValidator(30)])
    making_to = models.PositiveSmallIntegerField("working days the printer needs, at most", default=5, validators=[MaxValueValidator(30)])
    post_from = models.PositiveSmallIntegerField("working days Royal Mail needs, at least", default=2, validators=[MaxValueValidator(30)])
    post_to = models.PositiveSmallIntegerField("working days Royal Mail needs, at most", default=3, validators=[MaxValueValidator(30)],
                                               help_text="Shown before payment as the usual arrival. Set them after the printed proof and the first orders.")
    copies_open = models.BooleanField("customers can order another copy", default=False,
                                      help_text="Tick it once the first real order has arrived as it should.")
    gift_notes_open = models.BooleanField("customers can add a gift note", default=False,
                                          help_text="Tick it only when the printer has confirmed how a note goes into the parcel. Until then a gift is "
                                                    "only sent to another address, with no note.")

    class Meta:
        verbose_name, verbose_name_plural = "set-up", "set-up"

    def __str__(self):
        return "Set-up"


def setup_of(product_id):
    return PrintSetup.objects.get_or_create(product=product_id)[0]


class SampleCheck(models.Model):
    """Two print files shown to the printer's Full validation, without an order: whether it accepts them, and whether it fetches the
    files while it validates. Never placed and never counted. With `open` the files can be fetched for OPEN_MINUTES, otherwise not."""
    OPEN_MINUTES = 30
    at = models.DateTimeField(auto_now_add=True)
    by = models.CharField(max_length=150, blank=True)
    open = models.BooleanField(default=True)
    product = models.CharField(max_length=20)
    pages = models.PositiveSmallIntegerField()
    inside_name = models.CharField(max_length=120)
    cover_name = models.CharField(max_length=120)
    inside_token = models.CharField(max_length=64, unique=True, default=new_token, editable=False)
    cover_token = models.CharField(max_length=64, unique=True, default=new_token, editable=False)
    open_until = models.DateTimeField(null=True, blank=True)
    fetches = models.JSONField(default=list)        # [{"kind", "at", "agent"}], every time the printer fetched a file
    problems = models.JSONField(default=list)       # what the printer said against it; [] with `done` means it was accepted
    answer = models.CharField(max_length=500, blank=True)
    done = models.DateTimeField(null=True, blank=True)
    printer_url = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-at"]
        verbose_name, verbose_name_plural = "sample checked by the printer", "samples checked by the printer"

    def __str__(self):
        return f"Sample {self.pk}, {self.at:%d %b %Y %H:%M}"


class Report(models.Model):
    """Something wrong with a printed copy, said by the customer from their Orders page, with a photo if they want."""
    DAMAGED, PRINTING, WRONG, MISSING, OTHER = "damaged", "printing", "wrong", "missing", "other"
    KINDS = [(DAMAGED, "It arrived damaged"), (PRINTING, "Something is wrong with the printing"), (WRONG, "It is not the magazine I ordered"),
             (MISSING, "It has not arrived"), (OTHER, "Something else")]
    OPEN, ANSWERED, CLOSED = "open", "answered", "closed"
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="reports")
    kind = models.CharField(max_length=10, choices=KINDS)
    text = models.TextField(max_length=2000)
    photo = models.CharField(max_length=80, blank=True, default="")        # a file in ORDERS_DIR/reports, made again from the upload
    state = models.CharField(max_length=10, choices=[(OPEN, "Open"), (ANSWERED, "Answered"), (CLOSED, "Closed")], default=OPEN)
    answer = models.TextField("Answer to the customer", blank=True, default="", help_text="Sent by email with the button below the form.")
    answered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.order}, {self.get_kind_display().lower()}"

    @property
    def photo_path(self):
        return settings.ORDERS_DIR / "reports" / self.photo if self.photo else None



@receiver(post_delete, sender=Report)
def _photo_gone(sender, instance, **kwargs):           # with its order too, or with the account
    if instance.photo_path:
        instance.photo_path.unlink(missing_ok=True)


class Feedback(models.Model):
    """What the customer thought of a printed copy, asked once in the email after it should have arrived. Only for us to read."""
    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name="feedback")
    stars = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    text = models.TextField(max_length=1000, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name, verbose_name_plural = "opinion of a customer", "opinions of customers"

    def __str__(self):
        return f"{self.order}, {self.stars}/5"


class Invoice(models.Model):
    """An invoice for a payment, asked for by the customer, for a business. Written once: what it says never changes afterwards."""
    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, related_name="invoice")
    number = models.PositiveIntegerField(unique=True)                   # one after the other, without gaps
    issued_at = models.DateTimeField(auto_now_add=True)
    buyer = models.CharField("Name or company", max_length=120)
    buyer_address = models.TextField(max_length=400)
    buyer_vat = models.CharField("VAT number", max_length=20, blank=True, default="")
    seller = models.JSONField(default=dict)                              # our details as they were that day
    lines = models.JSONField(default=list)                               # [{text, quantity, unit_pence, net_pence}], without VAT
    discount_pence = models.PositiveIntegerField(default=0)              # without VAT
    net_pence = models.PositiveIntegerField()
    vat_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)    # None: no VAT charged
    vat_pence = models.PositiveIntegerField(default=0)
    total_pence = models.PositiveIntegerField()

    class Meta:
        ordering = ["-number"]

    def __str__(self):
        return self.reference

    @property
    def reference(self):
        return f"SE-{self.number:06d}"
