from datetime import date, timedelta
from types import SimpleNamespace

from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import path, reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST
from unfold.admin import ModelAdmin

from apps.access import show
from apps.access.models import Payment
from apps.magazines.products import catalogue, get_product

from apps.jobs.models import Job
from apps.jobs.runner import enqueue

from . import delays, offers, production, setup
from .models import Feedback, Hook, Invoice, Mail, Order, OrderFile, PrintRates, PrintSetup, Report, SampleCheck, setup_of
from .printer import NotSetUp, Simulated, printer

TONES = {Order.WAITING: show.PLAIN, Order.PREPARING: show.NEW, Order.READY: show.WARN, Order.SENDING: show.NEW, Order.SENT: show.OK,
         Order.PRINTING: show.OK, Order.PRINTED: show.OK, Order.CANCELLED: show.PLAIN}
DAYS = 30


def pounds(pence):
    return "Not known" if pence is None else f"{'−' if pence < 0 else ''}£{abs(pence) / 100:,.2f}"


def stage(order):
    """(tone, words): what one has to know first."""
    if order.review and order.production != Order.CANCELLED:
        return show.BAD, "Needs manual review"
    if order.shipped_at:
        return show.OK, "Shipped"
    if order.production == Order.READY:
        return show.WARN, "Waiting for approval" if order.reprint_of_id or not setup_of(order.product).automatic else "Ready to send"
    return TONES[order.production], order.get_production_display()


def low(order):
    """Less is left than we want. A reprint brings nothing in, and is not measured by it."""
    if order.margin_pence is None or order.reprint_of_id:
        return False
    try:
        return order.margin_pence < offers.least_margin(order.product)
    except NotSetUp:
        return order.margin_pence < 0


def totals(orders):
    """[(edition, how many, income, costs, profit)], of orders whose costs are all known."""
    rows = []
    for product in catalogue().products:
        mine = [o for o in orders if o.product == product.id and o.margin_pence is not None]
        income, left = sum(o.income_pence for o in mine), sum(o.margin_pence for o in mine)
        rows.append({"name": product.name, "count": len(mine), "income": pounds(income), "costs": pounds(income - left), "left": pounds(left), "bad": left < 0,
                     "percent": f"{100 * left / income:.1f}%" if income else "", "estimated": sum(bool(o.cost()[1]) for o in mine)})
    return rows


class Review(admin.SimpleListFilter):
    title, parameter_name = "needs manual review", "review"

    def lookups(self, request, model_admin):
        return [("1", "Yes")]

    def queryset(self, request, queryset):
        return queryset.exclude(review="").exclude(production=Order.CANCELLED) if self.value() else queryset


class Late(admin.SimpleListFilter):
    title, parameter_name = "at risk of arriving late", "late"

    def lookups(self, request, model_admin):
        return [("1", "Yes")]

    def queryset(self, request, queryset):
        return queryset.filter(pk__in=[o.pk for o in delays.at_risk()]) if self.value() else queryset


@admin.register(Order)
class OrderAdmin(show.OnlyShown, ModelAdmin):
    list_display = ("reference", "magazine", "edition", "state", "to", "margin", "printer_number", "created_at")
    list_filter = (Review, Late, "product", "production", "simulated")
    search_fields = ("reference", "provider_id", "title", "name", "postcode", "email")
    list_select_related = ("payment", "reprint_of")
    list_before_template = "admin/order_totals.html"

    def get_queryset(self, request):
        return super().get_queryset(request).exclude(production=Order.WAITING, payment__state__in=[Payment.CANCELLED, Payment.EXPIRED]).exclude(
            production=Order.CANCELLED, received_at=None)

    def has_delete_permission(self, request, obj=None):
        return False                            # a record of a sale

    def get_fieldsets(self, request, obj=None):
        return []

    def changelist_view(self, request, extra_context=None):
        paid = list(Order.objects.exclude(received_at=None).select_related("payment"))     # a cancelled one too: what it cost stays spent
        real, recent = [o for o in paid if not o.simulated], timezone.now() - timedelta(days=DAYS)
        shown, simulated = real or paid, not real and bool(paid)
        periods = [(f"Last {DAYS} days", totals([o for o in shown if o.received_at > recent])), ("Since the start", totals(shown))]
        return super().changelist_view(request, (extra_context or {}) | {"periods": periods, "only_simulated": simulated})

    # --- columns
    @admin.display(description="Magazine", ordering="title")
    def magazine(self, row):
        return row.title or "Deleted"

    @admin.display(description="Edition", ordering="product")
    def edition(self, row):
        return f"{get_product(row.product).name}, {row.pages} pages" + (f", {row.copies} copies" if row.copies > 1 else "") + (", reprint" if row.reprint_of_id else "")

    @admin.display(description="State", ordering="production")
    def state(self, row):
        return show.chip(*stage(row))

    @admin.display(description="To", ordering="postcode")
    def to(self, row):
        return f"{row.town}, {row.postcode}" if row.postcode else ""

    @admin.display(description="Profit")
    def margin(self, row):
        if row.margin_pence is None:
            return "Not known"
        said = pounds(row.margin_pence) + (f" ({row.margin_percent:g}%)" if row.margin_percent is not None else "") + (", estimated" if row.cost()[1] else "")
        return show.chip(show.BAD, said) if low(row) else said

    @admin.display(description="Printer's number", ordering="provider_id")
    def printer_number(self, row):
        return row.provider_id or "Not sent"

    # --- one order
    def panels(self, order):
        costs, guessed = order.cost()
        product, where = get_product(order.product), "estimated" if guessed else "real"
        mark = lambda name: pounds(costs[name]) + (" (estimated)" if name in guessed and costs[name] is not None else "")
        files = {f.kind: f for f in order.files.all()}
        return [
            show.head(f"{order.reference}, {order.title or 'Magazine'}", f"{product.name}, {order.pages} pages ({product.inside(order.pages)} inside and the cover){f", {order.copies} copies" if order.copies > 1 else ""} · {show.day(order.created_at)}",
                      show.pill(*stage(order)), href=show.link(order.issue) if order.issue else None),
            show.note(show.BAD, "Needs manual review", order.review) if order.review and order.production != Order.CANCELLED else None,
            show.note(show.NEW, "A gift", f"Sent straight to the person it is for. Their note: “{order.gift_note}” Add it at the printer as agreed."
                      if order.gift_note else "Sent straight to the person it is for, with no note.") if order.gift else None,
            show.note(show.WARN, "Not a real sale", "It was paid in a simulation or in Stripe's test mode. No real printer gets it.") if order.simulated else None,
            show.note(show.BAD, "At risk of arriving late", risk + (f" Told the customer {order.delays} time(s), last {show.day(order.delay_told_at)}." if order.delays else " The customer has not been told yet.")
                      + (" Quiet: nothing more is said." if order.delay_quiet else "")) if (risk := delays.why(order)) else None,
            {"type": "order_steps", "title": "Where it is", "steps": order.steps, "wide": True, "sub": order.get_production_display()
             + (f", the printer says {order.provider_stage}" if order.provider_stage else "")},
            {"type": "order_ways", "title": "What to do", "wide": True, "rows": self.ways(order)},
            show.tiles(
                show.tile("Paid by the customer", pounds(order.income_pence), "payments", "a reprint, not paid" if order.reprint_of_id else "delivery is free"),
                show.tile("Costs", pounds(sum(costs.values())) if None not in costs.values() else "Not known", "receipt_long", where),
                show.tile("Profit", pounds(order.margin_pence), "savings", (f"{order.margin_percent:g}% of the price, " if order.margin_percent is not None else "") + where, alert=low(order))),
            show.facts("Where the money goes", ("Production", mark("production")), ("Delivery", mark("delivery")), ("Tax on the printer's bill", mark("tax")),
                       ("VAT in our price", mark("vat")), ("Stripe", mark("fee")), ("Charged for delivery", pounds(order.delivery_charged_pence)),
                       ("Given back", pounds(order.payment.refunded_pence)) if order.payment.refunded_pence else None,
                       ("Asked the printer", show.day(order.quoted_at))),
            show.facts("Arrival", ("Said at payment", f"{order.arrives_from:%a %d %b} – {order.arrives_by:%a %d %b %Y}" if order.arrives_by else "Not kept"),
                       ("New estimate", f"{order.new_estimate:%a %d %b %Y}" if order.new_estimate else None),
                       ("By the day it was sent", f"{order.ship_from:%a %d %b} – {order.ship_by:%a %d %b %Y}" if order.ship_by else None),
                       ("The customer sees", offers.arrival_words(delays.window(order)) if order.arrives_by else None),
                       ("Said about the delay", order.delay_note),
                       ("Delays told", order.delays or None)),
            show.facts("Delivery", ("To", ", ".join(order.address)), ("Phone", order.phone), ("Email", order.email), ("Service", order.service_name),
                       ("Tracking", {True: "Yes", False: "No"}.get(order.service_tracked)), ("Sent with", order.carrier), ("Tracking number", order.tracking_number),
                       ("Follow it", "Open", order.tracking_url) if order.tracking_url else None),
            show.facts("Print files", *[(f.get_kind_display(), f"{show.size(f.size)}, {f.report.get('facts', {}).get('pages', '?')} pages", reverse("admin:orders_order_file", args=[order.pk, kind]))
                                        for kind, f in sorted(files.items())],
                       ("Spine", f"{order.made['spine_mm']:g} mm") if order.made.get("spine_mm") else None, ("Product code", order.made.get("sku")),
                       ("Fetched by the printer", ", ".join(show.day(f.fetched_at) for f in files.values() if f.fetched_at)),
                       ("Remarks", sum(sum(f.report.get("counts", {}).values()) for f in files.values()) if files else None)),
            show.facts("Numbers", ("Printer's number", order.provider_id or "Not sent yet"), ("Times sent", order.attempts),
                       ("Payment", f"{order.payment.state}, {show.day(order.payment.paid_at)}", show.link(order.payment)), ("Stripe", order.payment.intent_id),
                       ("Does not add up", order.payment.note), ("Approved by", str(order.approved_by or "")), ("Looked at the printer", show.day(order.synced_at)),
                       ("A reprint of", str(order.reprint_of), show.link(order.reprint_of)) if order.reprint_of else None,
                       *[("Printed again as", str(r), show.link(r)) for r in order.reprints.all()]),
            show.table("History", ["When", "What happened", "Who"], [[show.cell(show.day(e.at, "%d %b %Y, %H:%M:%S")), show.cell(e.text), show.cell(e.by or "By itself")] for e in order.events.all()[:100]],
                       "Nothing yet."),
        ]

    @staticmethod
    def ways(order):
        """[(name in the address, words, whether it is the main one)] of what can be done with it now."""
        rows = []
        if order.production in (Order.READY, Order.SENDING) and order.received_at:
            rows.append(("approve", "Approve & send to print" if order.production == Order.READY else "Look for it there, and send it if it is not found", True))
        if order.production in (Order.PREPARING, Order.READY) and order.received_at:
            rows.append(("again", "Make the print files again", False))
        if order.provider_id:
            rows.append(("sync", "Ask the printer now", False))
        if order.sent and order.files.count() == 2:
            rows.append(("reprint", "Order a reprint", False))
        if order.shipped_at and not order.delivered_at:
            rows.append(("delivered", "Mark it delivered", False))
        if order.sent and not order.shipped_at and printer_is_simulated():
            rows.append(("step", "Simulated printer: next step", False))
        late = order.received_at and not order.shipped_at and order.production != Order.CANCELLED
        if late and order.production != Order.SENDING:
            rows.append(("cancel", "Cancel the order", False))
        if late:
            rows.append(("estimate", "Give a new estimate and tell the customer", False))
        if late and order.delays and not order.delay_quiet:
            rows.append(("quiet", "Stop the delay notice", False))
        return [{"href": reverse("admin:orders_order_do", args=[order.pk, name]), "text": text, "main": main,
                 "estimate": name == "estimate" and (order.new_estimate or order.arrives_by or timezone.localdate()).isoformat(),
                 "note": order.delay_note if name == "estimate" else ""} for name, text, main in rows]

    def get_urls(self):
        return [path("<int:pk>/do/<slug:what>/", self.admin_site.admin_view(require_POST(self.do)), name="orders_order_do"),
                path("<int:pk>/file/<slug:kind>.pdf", self.admin_site.admin_view(self.file), name="orders_order_file")] + super().get_urls()

    def do(self, request, pk, what):
        if not request.user.has_perm("orders.change_order"):
            raise PermissionDenied
        order = get_object_or_404(Order, pk=pk)
        if what not in {r["href"].rstrip("/").rsplit("/", 1)[-1] for r in self.ways(order)}:
            messages.warning(request, "This cannot be done with the order any more.")
        elif what == "approve":
            production.approve(order, request.user)
            messages.success(request, f"{order} is checked once more and sent to the printer.")
        elif what == "cancel":
            if production.call_off(order, request.user):
                messages.success(request, f"{order} is cancelled. " + ("Stop it at the printer too. " if order.provider_id else "")
                                 + ("" if order.payment.state == Payment.REFUNDED or order.reprint_of_id else "The money is given back in Stripe, not here."))
            else:
                messages.warning(request, "This cannot be done with the order any more.")
        elif what == "again":
            production.again(order, request.user)
            messages.success(request, "The print files are made again.")
        elif what == "reprint":
            copy = production.reprint(order, request.user)
            messages.success(request, f"The reprint is order {copy}. It waits for your approval. The printer charges you for it.")
            return redirect("admin:orders_order_change", copy.pk)
        elif what == "estimate":
            try:
                day = date.fromisoformat(request.POST.get("date", ""))
            except ValueError:
                messages.warning(request, "Please give the new date.")
                return redirect("admin:orders_order_change", pk)
            delays.estimate(order, day, request.POST.get("note", "").strip(), str(request.user))
            messages.success(request, f"The customer sees {day:%a %d %b} and gets one email about it.")
        elif what == "delivered":
            if order.shipped_at and not order.delivered_at:
                Order.objects.filter(pk=pk).update(delivered_at=timezone.now(), delivered_by=str(request.user)[:20])
                order.tell("Marked delivered.", "ok", by=str(request.user))
                messages.success(request, "Marked delivered.")
        elif what == "quiet":
            delays.quiet(order, str(request.user))
            messages.success(request, "Nothing more is said to the customer about this delay.")
        else:
            if what == "step":
                Simulated.next_step(order.reference)
            production.sync(order.pk)
        return redirect("admin:orders_order_change", pk)

    def file(self, request, pk, kind):
        if not self.has_view_permission(request):
            raise PermissionDenied
        file = get_object_or_404(OrderFile, order=pk, kind=kind)
        if not file.path.exists():
            raise Http404
        return FileResponse(open(file.path, "rb"), content_type="application/pdf", filename=file.filename)


def printer_is_simulated():
    try:
        return printer().simulated
    except NotSetUp:
        return False


def edition_state(row):
    """(tone, words)"""
    if offers.samples():
        return show.NEW, "Simulation"
    lost = offers.missing(row.product)
    return (show.WARN, f"{len(lost)} to do") if lost else (show.OK, "On sale") if row.selling else (show.PLAIN, "Off")


def needs(title, rows, wide=False):
    return {"type": "needs", "title": title, "sub": f"{sum(r['done'] for r in rows)} of {len(rows)}", "rows": rows, "wide": wide}


@admin.register(PrintRates)
class PrintRatesAdmin(show.Shown, ModelAdmin):
    """Everything printed copies need, on one page. There is one row, so the list is skipped."""
    fieldsets = [("Rates", {"fields": ("fee_percent", "fee_fixed", "vat", "cost_vat", "least"),
                            "description": "They decide what is left of an order. An empty one is taken from .env; if it is missing there as well, nothing is sold."}),
                 ("When it arrives", {"fields": (("making_from", "making_to"), ("post_from", "post_to")),
                                      "description": "Working days, Monday to Friday: the printer's, then Royal Mail's. Customers see the sum as an estimate, and "
                                                     "each order keeps the window it was paid with."}),
                 ("Gifts", {"fields": ("gift_notes_open",),
                            "description": "Until the printer confirms how it takes a note, it is not offered. Once ticked, the note of each gift is shown on the "
                                           "order here: add it at the printer as it told you."}),
                 ("Another copy", {"fields": ("copies_open",),
                                   "description": "Tick it once the first real order has been checked: customers can then order another copy of the same pages."})]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        if not self.has_view_permission(request):
            raise PermissionDenied
        return redirect("admin:orders_printrates_change", setup.rates_row().pk)

    def panels(self, row):
        links, rates, rest = setup.connections(), setup.rate_needs(), setup.others()
        editions = [setup_of(p.id) for p in catalogue().products]
        said = [setup.need(f"{e}: {words}", done, "" if done else "Tick it under Editions for print.", reverse("admin:orders_printsetup_change", args=[e.pk]))
                for e in editions for words, done in (("250 gsm gloss cover confirmed", e.cover_confirmed), ("print inside the cover confirmed", e.duplex_confirmed), ("printed proof checked", e.proof_approved))]
        left = sum(not n["done"] for n in links + rates + rest + said)
        asking = Job.objects.filter(kind="ask_printer", status__in=[Job.QUEUED, Job.RUNNING]).exists()
        seen = [parse_datetime(e.checked["at"]) for e in editions if e.checked.get("at")]
        can_ask = settings.BOOKVAULT["provider"] != "off"
        sampling = Job.objects.filter(kind="validate_sample", status__in=[Job.QUEUED, Job.RUNNING]).exists()
        samples = list(SampleCheck.objects.all()[:6])
        return [
            show.head("What printed copies need", "Fill in, confirm, try, then sell", show.pill(show.WARN, f"{left} to do") if left else show.pill(show.OK, "Everything is here")),
            show.note(show.PLAIN, "A simulation", "Payments and the printer are simulated now, with made-up costs. Nobody is charged and nothing is printed.") if offers.samples() else None,
            show.note(show.BAD, "Stripe cannot be used yet", setup.stripe_problem()) if setup.stripe_problem() else None,
            needs("1. Connections", links), needs("2. Rates", rates),
            needs("3. Confirmed by the printer and by you", said), needs("4. The rest", rest),
            {"type": "order_ways", "title": "5. Papers, prices and Royal Mail", "wide": True,
             "note": "We ask the printer about all eight numbers of pages and five postcodes. Nothing is ordered. "
                     + ("We are asking now: open this page again in a minute." if asking else f"Last asked {show.day(min(seen))}." if seen else "Not asked yet."),
             "rows": [{"href": reverse("admin:orders_printrates_ask"), "text": "Ask the printer", "main": True}] if can_ask and not asking else []},
            show.table("Editions", ["Edition", "#Price", "Printed copies", "Sending"],
                       [[show.cell(e, href=show.link(e)), show.cell(get_product(e.product).price), show.cell(edition_state(e)[1]), show.cell("Automatic" if e.automatic else "Manual")] for e in editions], ""),
            {"type": "order_ways", "title": "6. A sample shown to the printer", "wide": True,
             "note": f"Two print files go to the printer's Full validation at {settings.BOOKVAULT['url']}. Nothing is ordered. "
                     "Try it with the printer's test environment, once with the files open and once closed: if only the open one passes, "
                     "the printer fetches the files while it validates. " + ("We are asking now: open this page again in a minute." if sampling else ""),
             "rows": [] if not can_ask or sampling else [
                 {"href": reverse("admin:orders_printrates_sample") + "?open=1", "text": "Validate with the files open", "main": True},
                 {"href": reverse("admin:orders_printrates_sample"), "text": "Validate with the files closed"}]},
            show.table("Samples shown to the printer", ["When", "Files", "Answer"],
                       [[show.cell(show.day(c.at)), show.cell("Open" if c.open else "Closed"), show.cell(c.answer or "Waiting for the answer")] for c in samples],
                       "None yet.") if samples else None,
            {"type": "addresses", "title": "Addresses for their messages (webhooks)", "wide": True, "rows": [{"who": w, "url": u, "note": n} for w, u, n in setup.hooks()]},
            {"type": "letter", "title": "Questions to send to Bookvault", "wide": True, "text": setup.questions()} if setup.questions() else None,
        ]

    def get_urls(self):
        return [path("ask/", self.admin_site.admin_view(require_POST(self.ask)), name="orders_printrates_ask"),
                path("sample/", self.admin_site.admin_view(require_POST(self.sample)), name="orders_printrates_sample")] + super().get_urls()

    def sample(self, request):
        if not request.user.has_perm("orders.change_printrates"):
            raise PermissionDenied
        closed = request.GET.get("open") != "1"
        enqueue("validate_sample", closed=closed, by=str(request.user))
        messages.success(request, f"We are showing a sample to the printer with the files {'closed' if closed else 'open'}. The answer stands here in a minute.")
        return redirect("admin:orders_printrates_change", setup.rates_row().pk)

    def ask(self, request):
        if not request.user.has_perm("orders.change_printrates"):
            raise PermissionDenied
        enqueue("ask_printer")
        messages.success(request, "We are asking the printer. The answers stand under Editions for print in a minute.")
        return redirect("admin:orders_printrates_change", setup.rates_row().pk)


@admin.register(PrintSetup)
class PrintSetupAdmin(show.Shown, ModelAdmin):
    """Whether an edition is on sale in print, and who sends its orders to the printer."""
    list_display = ("name", "sold", "sends", "stopped")
    fieldsets = [("On sale", {"fields": ("selling", "cover_confirmed", "duplex_confirmed", "proof_approved")}),
                 ("Sending to print", {"fields": ("automatic", "stop_after", "min_margin_pence")})]

    def get_queryset(self, request):
        for product in catalogue().products:
            setup_of(product.id)
        return super().get_queryset(request).filter(product__in=[p.id for p in catalogue().products])

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="Edition", ordering="product")
    def name(self, row):
        return str(row)

    @admin.display(description="Printed copies")
    def sold(self, row):
        return show.chip(*edition_state(row))

    @admin.display(description="Sending", ordering="automatic")
    def sends(self, row):
        return show.chip(show.BAD, "Automatic, stopped") if row.automatic and row.stopped else show.chip(show.NEW, "AUTOMATIC") if row.automatic else show.chip(show.PLAIN, "MANUAL")

    def panels(self, row):
        lost, seen, product = offers.missing(row.product), row.checked or {}, get_product(row.product)
        lines = []

        def left(d):
            """What is left at today's price and rates: the printer's costs are kept, the margin it was checked with may be old."""
            try:
                return offers.reckon(product, SimpleNamespace(production_pence=r["production_pence"]), SimpleNamespace(pence=d["pence"])).margin
            except NotSetUp:
                return None

        for r in seen.get("rows", []):
            margins = [left(d) for d in r.get("delivery", {}).values() if d and "production_pence" in r]
            margins = [m for m in margins if m is not None]
            none = [place for place, d in r.get("delivery", {}).items() if not d]
            lines.append([show.cell(r["pages"], f"{r['inside']} inside"), show.cell(r.get("sku", "No"), r.get("error", "")), show.cell(f"{r['spine_mm']:g} mm" if "spine_mm" in r else ""),
                          show.cell(pounds(r["production_pence"]) if "production_pence" in r else ""), show.cell(pounds(min(margins)) if margins else "Not known", "where it is least"),
                          show.cell("Everywhere we asked" if not none and "delivery" in r else ", ".join(f"not to {p}" for p in none))])
        at = parse_datetime(seen["at"]) if seen.get("at") else None
        return [
            show.head(f"{row}, printed", f"{product.price} with delivery · {product.about_pages}", show.pill(show.NEW, "AUTOMATIC") if row.automatic else show.pill(show.PLAIN, "MANUAL")),
            show.note(show.BAD, "Automatic sending has stopped", row.stopped) if row.stopped else None,
            {"type": "order_ways", "title": "Automatic sending", "wide": True, "rows": [
                {"href": reverse("admin:orders_printsetup_go_on", args=[row.pk]), "text": "Let it go on", "main": True}]} if row.stopped else None,
            show.note(show.PLAIN, "A simulation", "Nothing is connected: payments and the printer are simulated here, with made-up costs.") if offers.samples() else None,
            show.texts("Before it can be sold", [("", t) for t in lost], "Everything is set up. Tick “printed copies on sale” when you want to begin."),
            show.table(f"What the printer said{f', {show.day(at)}' if at else ''}{' (simulated)' if seen.get('simulated') else ''}", ["#Pages", "Product code", "#Spine", "#Production", "#Profit", "Royal Mail"],
                       lines, "Not asked yet. The button for it is under Set-up."),
        ]

    def get_urls(self):
        return [path("<slug:pk>/go-on/", self.admin_site.admin_view(require_POST(self.go_on)), name="orders_printsetup_go_on")] + super().get_urls()

    def go_on(self, request, pk):
        if not request.user.has_perm("orders.change_printsetup"):
            raise PermissionDenied
        PrintSetup.objects.filter(pk=pk).update(stopped="", failures=0)
        messages.success(request, "Automatic sending goes on." if PrintSetup.objects.filter(pk=pk, automatic=True).exists() else "The errors are forgotten. Sending is manual.")
        return redirect("admin:orders_printsetup_change", pk)


@admin.register(Mail)
class MailAdmin(show.OnlyShown, ModelAdmin):
    list_display = ("key", "what", "order", "state", "attempts", "sent_at", "error")
    list_filter = ("state",)
    list_select_related = ("order",)

    @admin.display(description="Says")
    def what(self, row):
        return "On its way" if row.key.startswith("shipped") else "Thank you for your order"


@admin.register(Feedback)
class FeedbackAdmin(ModelAdmin):
    """What customers thought of their printed copy, from the email after it should have arrived."""
    list_display = ("created_at", "order", "stars", "text")
    list_filter = ("stars",)
    list_select_related = ("order",)
    readonly_fields = ("order", "stars", "text", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Report)
class ReportAdmin(ModelAdmin):
    """What customers say is wrong. The answer goes by email; then a reprint or a refund is made from the order itself."""
    list_display = ("created_at", "order", "kind", "state", "has_photo")
    list_filter = ("state", "kind")
    list_select_related = ("order",)
    readonly_fields = ("order_link", "kind", "text", "picture", "created_at", "answered_at")
    fields = ("order_link", "kind", "text", "picture", "created_at", "state", "answer", "answered_at")

    def has_add_permission(self, request):
        return False

    @admin.display(description="Photo", boolean=True)
    def has_photo(self, row):
        return bool(row.photo)

    @admin.display(description="Order")
    def order_link(self, row):
        from django.utils.html import format_html

        return format_html('<a href="{}">{}</a> · {}', reverse("admin:orders_order_change", args=[row.order_id]), row.order, row.order.email)

    @admin.display(description="Photo")
    def picture(self, row):
        from django.utils.html import format_html

        if not row.photo:
            return "None sent"
        url = reverse("admin:orders_report_photo", args=[row.pk])
        return format_html('<a href="{}" target="_blank"><img src="{}" alt="" style="max-width:420px;max-height:420px;border-radius:4px"></a>', url, url)

    def get_urls(self):
        return [path("<int:pk>/photo/", self.admin_site.admin_view(self.photo), name="orders_report_photo"),
                path("<int:pk>/answer/", self.admin_site.admin_view(require_POST(self.send_answer)), name="orders_report_answer")] + super().get_urls()

    def photo(self, request, pk):
        if not self.has_view_permission(request):
            raise PermissionDenied
        row = get_object_or_404(Report, pk=pk)
        if not row.photo_path or not row.photo_path.exists():
            raise Http404
        return FileResponse(row.photo_path.open("rb"), content_type="image/jpeg")

    def send_answer(self, request, pk):
        from apps.access import letters

        if not self.has_change_permission(request):
            raise PermissionDenied
        row = get_object_or_404(Report.objects.select_related("order"), pk=pk)
        if not row.answer.strip():
            messages.error(request, "Write the answer first and save it.")
        elif letters.send(row.order.email, f"About your order {row.order.reference}", row.answer.strip()):
            Report.objects.filter(pk=pk).update(state=Report.ANSWERED, answered_at=timezone.now())
            row.order.tell("Answered the customer's report by email.", by=str(request.user))
            messages.success(request, f"Sent to {row.order.email}.")
        else:
            messages.warning(request, ("The email could not be sent just now. Try again later." if settings.EMAIL_READY else "Email is not set up yet, so nothing was sent.") + " The answer is saved.")
        return redirect("admin:orders_report_change", pk)

    def change_view(self, request, object_id, form_url="", extra_context=None):
        extra = (extra_context or {}) | {"answer_url": reverse("admin:orders_report_answer", args=[object_id])}
        return super().change_view(request, object_id, form_url, extra)

    change_form_template = "admin/orders/report_change.html"


@admin.register(Invoice)
class InvoiceAdmin(show.OnlyShown, ModelAdmin):
    """Made by customers from their Orders page. Never changed: a mistake is put right with a credit note, outside the site."""
    list_display = ("reference", "issued_at", "buyer", "buyer_vat", "money", "payment")
    search_fields = ("buyer", "buyer_vat", "number")
    list_select_related = ("payment",)

    @admin.display(description="Total")
    def money(self, row):
        return pounds(row.total_pence)

    def has_delete_permission(self, request, obj=None):
        return False                            # the numbers run on without gaps

    def panels(self, row):
        return [show.head(f"Invoice {row.reference}", f"{row.buyer} · {show.day(row.issued_at)}"),
                show.facts("Amounts", ("Without VAT", pounds(row.net_pence)), ("VAT", pounds(row.vat_pence) if row.vat_percent is not None else "None charged"),
                           ("Total", pounds(row.total_pence)), ("Discount", pounds(row.discount_pence)) if row.discount_pence else None)]


@admin.register(Hook)
class HookAdmin(show.OnlyShown, ModelAdmin):
    list_display = ("at", "source", "kind", "event_id", "done")
    list_filter = ("source", "done", "kind")
