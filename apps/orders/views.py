"""Ordering a printed copy: the address, the offer with the pages as they will be printed, paying, and what happens after it.
Then the doors for machines: messages from Stripe and the printer, and the two files the printer fetches."""
import base64
import binascii
import hashlib
import hmac
import logging
from datetime import timedelta
from types import SimpleNamespace

import stripe
from django import forms
from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from PIL import Image

from apps.access import limits
from apps.access.area import private
from apps.access.models import Payment, remember_country
from apps.access.owners import get_issue
from apps.jobs.runner import enqueue
from apps.magazines import services
from apps.magazines.models import Issue
from apps.magazines.products import get_product, too_small

from . import discounts, invoices, offers, payments, production
from .models import Hook, Invoice, Order, OrderFile, Report, SampleCheck

log = logging.getLogger(__name__)
ADDRESS = ("name", "line1", "line2", "town", "county", "postcode", "phone")


class Address(forms.Form):
    """As it is written on the parcel. The postcode comes first: it decides whether we can deliver at all."""
    field_order = ["postcode", "name", "line1", "line2", "town", "county", "phone", "copies", "gift", "gift_note"]
    copies = forms.TypedChoiceField(label="Copies, all in one parcel", coerce=int, initial=1, required=False, empty_value=1, choices=[(n, str(n)) for n in range(1, offers.MOST_COPIES + 1)])
    name = forms.CharField(label="Full name", max_length=80, widget=forms.TextInput(attrs={"autocomplete": "name"}))
    line1 = forms.CharField(label="Address", max_length=100, widget=forms.TextInput(attrs={"autocomplete": "address-line1"}))
    line2 = forms.CharField(label="Flat, building (optional)", max_length=100, required=False, widget=forms.TextInput(attrs={"autocomplete": "address-line2"}))
    town = forms.CharField(label="Town or city", max_length=60, widget=forms.TextInput(attrs={"autocomplete": "address-level2"}))
    county = forms.CharField(label="County (optional)", max_length=60, required=False, widget=forms.TextInput(attrs={"autocomplete": "address-level1"}))
    postcode = forms.CharField(label="Postcode", max_length=10, widget=forms.TextInput(attrs={"autocomplete": "postal-code", "autocapitalize": "characters"}))
    phone = forms.RegexField(r"^[0-9+() -]{6,30}$", label="Phone (optional, for the delivery)", max_length=30, required=False,
                             error_messages={"invalid": "Please check the phone number."}, widget=forms.TextInput(attrs={"autocomplete": "tel", "type": "tel"}))

    gift = forms.BooleanField(label="It is a gift: we send it straight to the person it is for. Put their name and address above.", required=False)
    gift_note = forms.CharField(label="A note for them (optional)", max_length=200, required=False, widget=forms.Textarea(attrs={"rows": 3, "maxlength": 200}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import PrintRates

        if not PrintRates.objects.filter(pk=1, gift_notes_open=True).exists():      # the printer has not said how a note goes in yet
            del self.fields["gift_note"]

    def clean(self):
        data = super().clean()
        if not data.get("gift"):
            data["gift_note"] = ""
        return data

    def clean_postcode(self):
        try:
            return offers.postcode_of(self.cleaned_data["postcode"])
        except offers.Blocked as exc:
            raise forms.ValidationError(str(exc)) from exc


def site_of(request):
    """Where the customer comes back to after paying: our own address online, otherwise the one they came from."""
    return settings.PUBLIC_SITE_URL or f"{request.scheme}://{request.get_host()}"


def obstacles(issue):
    """Why a printed copy of this magazine cannot be ordered now, in the customer's words, or nothing."""
    product = get_product(issue.product)
    if not issue.units.exists():
        return "This magazine has no pages yet."
    if services.originals_missing(issue):
        return "We are still saving your original photos. You can order a printed copy when they are all here."
    if issue.page_count not in product.pages:
        return (f"{product.name} is printed with {', '.join(map(str, product.pages[:-1]))} or {product.pages[-1]} pages, and this magazine has {issue.page_count}. "
                "Compose it again, or choose the other edition.")
    if not offers.on_sale(product.id):
        return offers.LATER
    return ""


@private
def checkout(request, pk):
    """Where it goes. The printer is asked about exactly this postcode before there is anything to pay."""
    issue = get_issue(request, pk)
    if wrong := obstacles(issue):
        messages.error(request, wrong)
        return redirect("unlock", pk=pk)
    product, before = get_product(issue.product), Order.objects.filter(payment__user=request.user).exclude(name="").first()
    if request.method != "POST":
        form = Address(initial={name: getattr(before, name) for name in ADDRESS} if before else None)
        return render(request, "checkout.html", _where(issue, product, form))
    form = Address(request.POST)
    said = ""
    if form.is_valid():
        try:
            limits.check(request, "build")
            order = _ordered(request, issue, form.cleaned_data)
            return redirect("order", reference=order.reference)
        except limits.Refused as exc:
            said = str(exc)
        except offers.Blocked as exc:
            said = str(exc)
            log.warning("No printed copy for magazine %s: %s", issue.pk, exc.reason)
    return render(request, "checkout.html", _where(issue, product, form, said), status=422)


def _where(issue, product, form, said="", first=None):
    """The address screen, for a magazine or for another copy of an order."""
    back = reverse("orders") if first else reverse("unlock", args=[issue.pk])
    return {"product": product, "form": form, "said": said, "title": first.title if first else issue.title, "pages": first.pages if first else issue.page_count,
            "check": reverse("another_postcode", args=[first.reference]) if first else reverse("postcode", args=[issue.pk]), "back": back,
            "pdf": "" if first or "PDF" not in said else back, "another": bool(first)}


@private
def postcode(request, pk):
    """Before the rest of the address: whether we deliver a printed copy to this postcode, asked of the printer itself."""
    issue = get_issue(request, pk)
    if wrong := obstacles(issue):
        return JsonResponse({"ok": False, "said": wrong, "pdf": reverse("unlock", args=[pk])})
    return _deliverable(request, issue.pk, issue.product, issue.page_count, reverse("unlock", args=[pk]))


def _deliverable(request, about, product, pages, pdf):
    try:
        limits.check(request, "build")
        code = offers.postcode_of(request.GET.get("postcode", ""))
        try:
            copies = min(max(int(request.GET.get("copies") or 1), 1), offers.MOST_COPIES)
        except ValueError:
            copies = 1
        offers.for_sale(product, pages, code, copies)
    except limits.Refused as exc:
        return JsonResponse({"ok": False, "said": str(exc)}, status=exc.status)
    except offers.Blocked as exc:
        if exc.reason != str(exc):
            log.warning("No printed copy for %s: %s", about, exc.reason)
        return JsonResponse({"ok": False, "said": str(exc), "pdf": pdf if pdf and "PDF" in str(exc) else "", "later": str(exc) == offers.UNSURE})
    return JsonResponse({"ok": True, "postcode": code, "arrival": offers.arrival_words()})


def _ordered(request, issue, where):
    """The order as it is offered, with the pages frozen as they are now."""
    product = get_product(issue.product)
    if too_small(issue, product):
        raise offers.Blocked(f"{product.name} holds at most {product.max_photos} photos, and this magazine has more.")
    copies = where.get("copies") or 1
    found = offers.for_sale(product.id, issue.page_count, where["postcode"], copies)
    before = list(issue.payments.filter(state=Payment.PENDING, user=request.user))
    with transaction.atomic():
        issue = services.lock_issue(issue)
        frozen, revision = production.freeze(issue), services.current_revision(issue)
        errors = production.errors_in(production.flaws(product.id, production.pages_of(frozen), issue.page_count)[0])
        if errors:
            raise offers.Blocked("Something on the pages has to be changed before we can print them. " + " ".join(errors[:3]))
        payment = Payment.objects.create(issue=issue, title=issue.title, user=request.user, product=product.id, format=Payment.PRINT, country="GB",
                                         amount_pence=product.price_pence * copies)
        order = Order.objects.create(payment=payment, issue=issue, title=issue.title, product=product.id, pages=issue.page_count, revision=revision, frozen=frozen,
                                     email=request.user.email, price_pence=product.price_pence * copies, copies=copies,
                                     gift=bool(where.get("gift")), gift_note=where.get("gift_note", ""), quoted_at=timezone.now(), **{name: where[name] for name in ADDRESS},
                                     **found.fields())
        if issue.access == Issue.PREVIEW:
            Issue.objects.filter(pk=issue.pk).update(access=Issue.CHECKOUT)
    for payment in before:                      # after it, not inside: Stripe is asked to close them
        payments.cancel(payment)
    remember_country(request.user, "GB")
    return order


@private
def another(request, reference):
    """Another copy of an order that was made: the same approved pages, no new drawing, a new address and a new payment."""
    first = _own(request, reference)
    if not production.copyable(first):
        messages.error(request, "We no longer keep the approved pages of this copy." if first.sent else "This copy cannot be ordered again.")
        return redirect("orders")
    product = get_product(first.product)
    if request.method != "POST":
        return render(request, "checkout.html", _where(first.issue, product, Address(initial={name: getattr(first, name) for name in ADDRESS}), first=first))
    form, said = Address(request.POST), ""
    if form.is_valid():
        try:
            limits.check(request, "build")
            copies = form.cleaned_data["copies"]
            found = offers.for_sale(first.product, first.pages, form.cleaned_data["postcode"], copies)
            with transaction.atomic():
                payment = Payment.objects.create(issue=first.issue, title=first.title, user=request.user, product=first.product, format=Payment.PRINT,
                                                 country="GB", amount_pence=product.price_pence * copies)
                order = Order.objects.create(payment=payment, issue=first.issue, copy_of=first, title=first.title, product=first.product, pages=first.pages,
                                             revision=first.revision, frozen=first.frozen, email=request.user.email, price_pence=product.price_pence * copies,
                                             copies=copies, gift=form.cleaned_data["gift"], gift_note=form.cleaned_data.get("gift_note", ""), quoted_at=timezone.now(), **{name: form.cleaned_data[name] for name in ADDRESS}, **(found.fields() | {"made": first.made}))
            order.tell(f"Another copy of {first}, ordered and paid by the customer.")
            return redirect("order", reference=order.reference)
        except limits.Refused as exc:
            said = str(exc)
        except offers.Blocked as exc:
            said = str(exc)
            log.warning("No other copy of %s: %s", first, exc.reason)
    return render(request, "checkout.html", _where(first.issue, product, form, said, first=first), status=422)


@private
def another_postcode(request, reference):
    first = _own(request, reference)
    if not production.copyable(first):
        return JsonResponse({"ok": False, "said": "We no longer keep the approved pages of this copy."})
    return _deliverable(request, first, first.product, first.pages, "")


class Problem(forms.Form):
    kind = forms.ChoiceField(label="What is wrong?", choices=Report.KINDS, widget=forms.RadioSelect)
    text = forms.CharField(label="Tell us more", max_length=2000, widget=forms.Textarea(attrs={"rows": 5, "maxlength": 2000}))
    photo = forms.ImageField(label="A photo of it (optional)", required=False, help_text="JPEG or PNG, up to 10 MB.")

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if photo and photo.size > 10 * 1024 * 1024:
            raise forms.ValidationError("The photo is larger than 10 MB.")
        if photo:
            try:
                self.kept = _kept(photo)            # read whole here: a file cut short on its way is told, not an error page
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                raise forms.ValidationError("This photo could not be read. Please send it again, or another one.") from None
        return photo


def _kept(photo):
    """The photo made again as a plain JPEG, without what the camera wrote in it, no larger than needed to see the problem."""
    import uuid

    from PIL import ImageOps

    name, folder = f"{uuid.uuid4().hex}.jpg", settings.ORDERS_DIR / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    with Image.open(photo) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((2400, 2400))
        image.save(folder / name, "JPEG", quality=85)
    return name


@private
@require_POST
def arrived(request, reference):
    """The customer says it has arrived: the last step of the order."""
    order = _own(request, reference)
    if order.shipped_at and not order.delivered_at:
        Order.objects.filter(pk=order.pk).update(delivered_at=timezone.now(), delivered_by="the customer")
        order.tell("The customer says it has arrived.", "ok")
        messages.success(request, "Thank you. We hope you enjoy it.")
    return redirect("orders")


@private
def problem(request, reference):
    """Something wrong with what arrived, or that it has not: said here, seen in the admin, answered by email."""
    order = _own(request, reference)
    if not order.received_at or order.production == Order.CANCELLED:
        return redirect("orders")
    kind = request.GET.get("kind", "")
    form = Problem(request.POST or None, request.FILES or None, initial={"kind": kind} if kind in dict(Report.KINDS) else None)
    if request.method == "POST" and form.is_valid():
        try:
            limits.check(request, "build")
        except limits.Refused as exc:
            messages.error(request, str(exc))
            return redirect("orders")
        report = Report.objects.create(order=order, kind=form.cleaned_data["kind"], text=form.cleaned_data["text"], photo=getattr(form, "kept", ""))
        order.tell(f"The customer reports: {report.get_kind_display().lower()}.", "bad")
        messages.success(request, "Thank you. We look at it and write to you by email.")
        return redirect("orders")
    return render(request, "report.html", {"order": order, "form": form, "open": order.reports.exclude(state=Report.CLOSED).first()})


class Opinion(forms.Form):
    stars = forms.TypedChoiceField(label="How was it?", choices=[(n, f"{n} of 5") for n in range(5, 0, -1)], coerce=int, widget=forms.RadioSelect)
    text = forms.CharField(label="A few words (optional)", max_length=1000, required=False, widget=forms.Textarea(attrs={"rows": 4, "maxlength": 1000}))


@private
def feedback(request, reference):
    """What the customer thought of it: asked in the email after it should have arrived, once for each order. Only we read it."""
    order = _own(request, reference)
    if not order.shipped_at:
        return redirect("orders")
    if order.has_feedback:
        messages.success(request, "Thank you, you told us already.")
        return redirect("orders")
    form = Opinion(request.POST or None)
    if request.method == "POST" and form.is_valid():
        from .models import Feedback

        _, made = Feedback.objects.get_or_create(order=order, defaults=form.cleaned_data)
        if made:
            order.tell(f"The customer gave {form.cleaned_data['stars']} of 5.", "ok")
        messages.success(request, "Thank you. It helps us more than you think.")
        return redirect("orders")
    return render(request, "feedback.html", {"order": order, "form": form})


def recommend(request):
    """The link in the email after an order: the site's address, to copy or to hand to another app. No code and no reward."""
    return render(request, "recommend.html", {"address": settings.PUBLIC_SITE_URL or request.build_absolute_uri("/")})


def no_followups(request, token):
    """The link at the end of the email after an order: no account needed, nothing else changes."""
    from apps.access.models import Profile

    from .followups import no_more_user

    user = no_more_user(token)
    if user:
        Profile.objects.update_or_create(user=user, defaults={"followups": False})
        messages.success(request, "We send you no more emails like that one.")
    else:
        messages.error(request, "This link does not work. Write to us and we stop them.")
    return redirect("home")


class Buyer(forms.Form):
    buyer = forms.CharField(label="Name of the company, or your name", max_length=120)
    buyer_address = forms.CharField(label="Its address", max_length=400, widget=forms.Textarea(attrs={"rows": 4, "maxlength": 400}))
    buyer_vat = forms.RegexField(r"^[A-Za-z]{0,2}[0-9A-Za-z ]{4,18}$", label="Its VAT number (optional)", max_length=20, required=False,
                                 error_messages={"invalid": "Please check the VAT number."})


@private
def invoice(request, pk):
    """The invoice of one payment: asked for once, with the buyer's details, then always the same."""
    payment = get_object_or_404(Payment, pk=pk, user=request.user, state__in=(Payment.PAID, Payment.REFUNDED))
    made = Invoice.objects.filter(payment=payment).first()
    if made:
        money = lambda pence: f"£{pence / 100:,.2f}"
        return render(request, "invoice.html", {
            "invoice": made, "payment": payment, "net": money(made.net_pence), "vat": money(made.vat_pence), "total": money(made.total_pence),
            "discount": money(made.discount_pence), "refunded": f"{payment.refunded_pence / 100:.2f}",
            "lines": [{"text": line["text"], "quantity": line["quantity"], "unit": money(line["unit_pence"]), "net": money(line["net_pence"])} for line in made.lines]})
    form = Buyer(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            invoices.make(payment, form.cleaned_data["buyer"], form.cleaned_data["buyer_address"], form.cleaned_data["buyer_vat"])
            return redirect("invoice", pk=pk)
        except ValueError as exc:
            messages.error(request, str(exc))
    return render(request, "invoice_ask.html", {"form": form, "payment": payment, "vat": invoices.vat_rate()})


def _own(request, reference):
    return get_object_or_404(Order.objects.select_related("payment", "issue"), reference=reference, payment__user=request.user, reprint_of=None)


@private
def order_page(request, reference):
    """What is bought, with the price and the pages as they will be printed. From here one pays."""
    order = _own(request, reference)
    payment, product = order.payment, get_product(order.product)
    if payment.state != Payment.PENDING:
        if payment.state in (Payment.CANCELLED, Payment.EXPIRED) and order.issue_id and not order.copy_of_id:
            messages.info(request, "This order was not finished. You can start again.")
            return redirect("unlock", pk=order.issue_id)
        return redirect("orders")
    if request.method == "POST":
        if request.POST.get("action") == "cancel":
            payments.cancel(payment)
            if order.copy_of_id:
                return redirect("orders")
            payments.back_to_preview(order.issue)
            return redirect("magazine", pk=order.issue_id) if order.issue_id else redirect("orders")
        if request.POST.get("action") in ("code", "uncode"):
            _code(request, payment, order)
            return redirect("order", reference=reference)
        if not request.POST.get("agree"):
            messages.error(request, "Please confirm first that the magazine is made only for you.")
            return redirect("order", reference=reference)
        try:
            discounts.still(payment, order)
            _fresh(order)
            return pay(request, payment)
        except offers.Blocked as exc:
            log.warning("Order %s cannot be paid: %s", order, exc.reason)
            messages.error(request, str(exc))
        return redirect("order", reference=reference)
    halves = [u["first_page"] + n for u in order.frozen["units"] for n in range(u["span"])]
    changed = bool(order.issue) and not order.copy_of_id and services.current_revision(order.issue) != order.revision
    from apps.magazines.services import empty_places

    return render(request, "order.html", {"order": order, "product": product, "pages": halves, "changed": changed, "simulated": payments.provider() == "simulated",
                                          "empty": empty_places(order.issue) if order.issue and not order.copy_of_id else None})


def _code(request, payment, order=None):
    """A discount code typed before paying, or taken off again. What it changes is said in the toast."""
    try:
        if request.POST.get("action") == "uncode":
            discounts.remove(payment, order)
            messages.info(request, "The code is taken off.")
        else:
            found = discounts.apply(payment, request.POST.get("code", ""), order)
            messages.success(request, f"{found.code}: {found.said}. The new total is £{payment.amount_pence / 100:.2f}.")
    except offers.Blocked as exc:
        if exc.reason != str(exc):
            log.info("Code refused on payment %s: %s", payment.pk, exc.reason)
        messages.error(request, str(exc))


def _fresh(order):
    """The offer of the printer still stands, or is asked for again. What the customer pays never changes by it."""
    wrong = "" if not order.issue_id or not services.originals_missing(order.issue) else "We are still saving your original photos."
    if wrong:
        raise offers.Blocked(wrong)
    if not offers.on_sale(order.product):
        raise offers.Blocked(offers.LATER, "This edition is no longer on sale.")
    if order.quoted_at and order.quoted_at > timezone.now() - timedelta(minutes=settings.PRINT_QUOTE_MINUTES):
        return
    fields = offers.for_sale(order.product, order.pages, order.postcode, order.copies, income=order.price_pence).fields() | {"quoted_at": timezone.now()}
    Order.objects.filter(pk=order.pk, production=Order.WAITING).update(**fields)


def pay(request, payment):
    """To Stripe's page, or through the simulation."""
    provider = payments.provider()
    if not provider:
        raise offers.Blocked("Nothing can be paid just now. Please try again later.", payments.why_not())
    if provider == "simulated":
        payments.settle(payment.pk)
        return redirect("payment", pk=payment.pk)
    try:
        return redirect(payments.open_checkout(payment, site_of(request)))
    except stripe.StripeError as exc:
        raise offers.Blocked("The payment page could not be opened. Nothing was charged. Please try again in a moment.", type(exc).__name__) from exc


@private
def payment_page(request, pk):
    """Where Stripe sends the customer back to. It only shows what we know: coming back here proves no payment."""
    payment = get_object_or_404(Payment.objects.select_related("issue"), pk=pk, user=request.user)
    if payment.state in (Payment.PENDING, Payment.REFUNDED):    # refunded has its own words: it is not a thank-you
        return render(request, "payment.html", {"payment": payment, "refunded": payment.state == Payment.REFUNDED})
    if payment.state == Payment.PAID:
        if payment.printed:
            messages.success(request, "Thank you, we have your order. You can follow it here.")
            return redirect("orders")
        messages.success(request, "Thank you. Your magazine is unlocked, and you can download the PDF.")
        return redirect("magazine", pk=payment.issue_id) if payment.issue_id else redirect("orders")
    messages.info(request, "This payment was not finished. Nothing was charged.")
    return redirect("unlock", pk=payment.issue_id) if payment.issue_id else redirect("orders")


@private
def page_picture(request, reference, page):
    """One page of the order, as it was frozen."""
    order = _own(request, reference)
    for unit in order.frozen.get("units", []):
        if 0 <= page - unit["first_page"] < unit["span"]:
            path = services.previews(SimpleNamespace(instance=unit["instance"]))[1][page - unit["first_page"]]
            return FileResponse(open(services.small(path) if "small" in request.GET else path, "rb"), content_type="image/jpeg")
    raise Http404


# --- for machines ---------------------------------------------------------------------------------

def print_file(request, token):
    """One of the two files of an order, for the printer alone: the address cannot be guessed, and it ends."""
    file = OrderFile.objects.select_related("order").filter(token=token, open_until__gt=timezone.now()).first()
    if file is None or file.order.production not in (Order.SENDING, *Order.AT_PRINTER) or not file.path.exists():
        raise Http404
    OrderFile.objects.filter(pk=file.pk, fetched_at=None).update(fetched_at=timezone.now())
    response = FileResponse(open(file.path, "rb"), content_type="application/pdf", filename=f"{file.order.reference}-{file.kind}.pdf")
    response["Cache-Control"], response["X-Robots-Tag"] = "private, no-store", "noindex"
    return response


def sample_file(request, token):
    """A file of a sample that the printer validates (apps/orders/management/commands/validate_sample.py): only while it is open.
    Every fetch is written down, so that we know whether the printer fetches during its validation."""
    from django.db.models import Q

    now = timezone.now()
    check = SampleCheck.objects.filter(Q(inside_token=token) | Q(cover_token=token), open=True, open_until__gt=now).first()
    kind = check and (OrderFile.INSIDE if check.inside_token == token else OrderFile.COVER)
    path = check and settings.ORDERS_DIR / "samples" / (check.inside_name if kind == OrderFile.INSIDE else check.cover_name)
    if check is None or not path.exists():
        raise Http404
    with transaction.atomic():
        row = SampleCheck.objects.select_for_update().get(pk=check.pk)
        row.fetches = [*row.fetches, {"kind": kind, "at": now.isoformat(), "agent": request.headers.get("User-Agent", "")[:200]}]
        row.save(update_fields=["fetches"])
    response = FileResponse(open(path, "rb"), content_type="application/pdf", filename=f"sample-{check.pk}-{kind}.pdf")
    response["Cache-Control"], response["X-Robots-Tag"] = "private, no-store", "noindex"
    return response


def _hook(source, event_id, kind):
    """(the row of this message, whether it was dealt with before)"""
    row, _ = Hook.objects.get_or_create(source=source, event_id=event_id[:120], defaults={"kind": kind[:60]})
    return row, row.done


def _done(row):
    Hook.objects.filter(pk=row.pk).update(done=True)
    return HttpResponse(status=200)


@csrf_exempt
@require_POST
def stripe_hook(request):
    """Signed by Stripe. An answer other than 200 makes Stripe send it again, for up to three days."""
    if payments.provider() != "stripe":
        raise Http404
    try:
        event = stripe.Webhook.construct_event(request.body, request.headers.get("Stripe-Signature", ""), settings.STRIPE["webhook_secret"])
    except (ValueError, stripe.SignatureVerificationError):
        return HttpResponseBadRequest("Not signed by Stripe.")
    row, known = _hook("stripe", event.id, event.type)
    if known:
        return HttpResponse(status=200)
    thing = event.data.object
    try:
        if event.type.startswith("checkout.session."):
            payments.check_session(thing.id)
        elif event.type in ("charge.refunded", "charge.refund.updated") or event.type.startswith("charge.dispute."):
            payments.check_refund(getattr(thing, "payment_intent", None))
    except stripe.StripeError:
        log.warning("Stripe could not be asked about the message %s", event.id)
        return HttpResponse(status=503)
    return _done(row)


HOOK_MINUTES = 60 * 24         # an older message says nothing new: the state is read from the printer anyway


def _signed(request):
    """Base64 of the HMAC-SHA256 of the body, with the secret the printer gave for this kind of message."""
    try:
        sent = base64.b64decode(request.headers.get("X-Webhook-Signature", ""), validate=True)
    except (binascii.Error, ValueError):
        return False
    return bool(sent) and any([hmac.compare_digest(hmac.new(secret.encode(), request.body, hashlib.sha256).digest(), sent)
                               for secret in settings.BOOKVAULT["webhook_secrets"]])


@csrf_exempt
@require_POST
def printer_hook(request):
    """From the printer. It only makes us look there: the order is read from its API, whatever the message says."""
    import json

    if not settings.BOOKVAULT["webhook_secrets"]:
        raise Http404
    if not _signed(request):
        return HttpResponseBadRequest("The signature is not right.")
    try:
        said = json.loads(request.body)
        number, event_id, topic = str(said["data"]["podRef"]), str(said["eventId"]), str(said.get("topic", ""))
        at = parse_datetime(str(said.get("timestamp", "")))
    except (ValueError, KeyError, TypeError):
        return HttpResponseBadRequest("This cannot be read.")
    if at and timezone.is_aware(at) and abs(timezone.now() - at) > timedelta(minutes=HOOK_MINUTES):
        return HttpResponseBadRequest("Too old.")
    row, known = _hook("printer", event_id, topic)
    if not known:
        order = Order.objects.filter(provider_id=number).first()
        if order:
            enqueue("sync_order", order=order.pk)
    return _done(row)
