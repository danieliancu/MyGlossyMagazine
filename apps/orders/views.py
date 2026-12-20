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
from django.http import FileResponse, Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.access import limits
from apps.access.area import private
from apps.access.models import Payment, remember_country
from apps.access.owners import get_issue
from apps.jobs.runner import enqueue
from apps.magazines import services
from apps.magazines.models import Issue
from apps.magazines.products import get_product, too_small

from . import offers, payments, production
from .models import Hook, Order, OrderFile

log = logging.getLogger(__name__)
ADDRESS = ("name", "line1", "line2", "town", "county", "postcode", "phone")


class Address(forms.Form):
    """As it is written on the parcel."""
    name = forms.CharField(label="Full name", max_length=80, widget=forms.TextInput(attrs={"autocomplete": "name"}))
    line1 = forms.CharField(label="Address", max_length=100, widget=forms.TextInput(attrs={"autocomplete": "address-line1"}))
    line2 = forms.CharField(label="Flat, building (optional)", max_length=100, required=False, widget=forms.TextInput(attrs={"autocomplete": "address-line2"}))
    town = forms.CharField(label="Town or city", max_length=60, widget=forms.TextInput(attrs={"autocomplete": "address-level2"}))
    county = forms.CharField(label="County (optional)", max_length=60, required=False, widget=forms.TextInput(attrs={"autocomplete": "address-level1"}))
    postcode = forms.CharField(label="Postcode", max_length=10, widget=forms.TextInput(attrs={"autocomplete": "postal-code", "autocapitalize": "characters"}))
    phone = forms.RegexField(r"^[0-9+() -]{6,30}$", label="Phone (optional, for the delivery)", max_length=30, required=False,
                             error_messages={"invalid": "Please check the phone number."}, widget=forms.TextInput(attrs={"autocomplete": "tel", "type": "tel"}))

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
        return render(request, "checkout.html", {"issue": issue, "product": product, "form": form})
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
    return render(request, "checkout.html", {"issue": issue, "product": product, "form": form, "said": said}, status=422)


def _ordered(request, issue, where):
    """The order as it is offered, with the pages frozen as they are now."""
    product = get_product(issue.product)
    if too_small(issue, product):
        raise offers.Blocked(f"{product.name} holds at most {product.max_photos} photos, and this magazine has more.")
    found = offers.for_sale(product.id, issue.page_count, where["postcode"])
    before = list(issue.payments.filter(state=Payment.PENDING, user=request.user))
    with transaction.atomic():
        issue = services.lock_issue(issue)
        frozen, revision = production.freeze(issue), services.current_revision(issue)
        errors = production.errors_in(production.flaws(product.id, production.pages_of(frozen), issue.page_count)[0])
        if errors:
            raise offers.Blocked("Something on the pages has to be changed before we can print them. " + " ".join(errors[:3]))
        payment = Payment.objects.create(issue=issue, title=issue.title, user=request.user, product=product.id, format=Payment.PRINT, country="GB",
                                         amount_pence=product.price_pence)
        order = Order.objects.create(payment=payment, issue=issue, title=issue.title, product=product.id, pages=issue.page_count, revision=revision, frozen=frozen,
                                     email=request.user.email, price_pence=product.price_pence, quoted_at=timezone.now(), **{name: where[name] for name in ADDRESS},
                                     **found.fields())
        if issue.access == Issue.PREVIEW:
            Issue.objects.filter(pk=issue.pk).update(access=Issue.CHECKOUT)
    for payment in before:                      # after it, not inside: Stripe is asked to close them
        payments.cancel(payment)
    remember_country(request.user, "GB")
    return order


def _own(request, reference):
    return get_object_or_404(Order.objects.select_related("payment", "issue"), reference=reference, payment__user=request.user, reprint_of=None)


@private
def order_page(request, reference):
    """What is bought, with the price and the pages as they will be printed. From here one pays."""
    order = _own(request, reference)
    payment, product = order.payment, get_product(order.product)
    if payment.state != Payment.PENDING:
        if payment.state in (Payment.CANCELLED, Payment.EXPIRED) and order.issue_id:
            messages.info(request, "This order was not finished. You can start again.")
            return redirect("unlock", pk=order.issue_id)
        return redirect("orders")
    if request.method == "POST":
        if request.POST.get("action") == "cancel":
            payments.cancel(payment)
            payments.back_to_preview(order.issue)
            return redirect("magazine", pk=order.issue_id) if order.issue_id else redirect("orders")
        if not request.POST.get("agree"):
            messages.error(request, "Please confirm first that the magazine is made only for you.")
            return redirect("order", reference=reference)
        try:
            _fresh(order)
            return pay(request, payment)
        except offers.Blocked as exc:
            log.warning("Order %s cannot be paid: %s", order, exc.reason)
            messages.error(request, str(exc))
        return redirect("order", reference=reference)
    halves = [u["first_page"] + n for u in order.frozen["units"] for n in range(u["span"])]
    changed = bool(order.issue) and services.current_revision(order.issue) != order.revision
    return render(request, "order.html", {"order": order, "product": product, "pages": halves, "changed": changed, "simulated": payments.provider() == "simulated"})


def _fresh(order):
    """The offer of the printer still stands, or is asked for again. What the customer pays never changes by it."""
    wrong = "" if not order.issue_id or not services.originals_missing(order.issue) else "We are still saving your original photos."
    if wrong:
        raise offers.Blocked(wrong)
    if not offers.on_sale(order.product):
        raise offers.Blocked(offers.LATER, "This edition is no longer on sale.")
    if order.quoted_at and order.quoted_at > timezone.now() - timedelta(minutes=settings.PRINT_QUOTE_MINUTES):
        return
    fields = offers.for_sale(order.product, order.pages, order.postcode).fields() | {"quoted_at": timezone.now()}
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
    if payment.state == Payment.PENDING:
        return render(request, "payment.html", {"payment": payment})
    if payment.state in (Payment.PAID, Payment.REFUNDED):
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
