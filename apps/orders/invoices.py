"""Invoices for business customers. Our details come from config/company.json and are copied into the invoice the day it is made.
With a VAT number there, the invoice shows VAT at the rate in Set-up; without one, no VAT is charged and the invoice says so."""
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Max

from apps.access.models import Payment
from apps.magazines.legal import company
from apps.magazines.products import get_product

from .models import Invoice


def ready():
    """An invoice needs our full name and address. Until they are in config/company.json nobody is offered one."""
    us = company()
    return bool(us.get("name") and us.get("address") and us.get("city"))


def vat_rate():
    """The VAT in our price, or None when we charge none (no VAT number, or no rate set)."""
    from .offers import rate_values

    rate = rate_values()["vat"]
    return Decimal(rate) if company().get("vat_number") and rate else None


def _net(gross, rate):
    return gross if rate is None else int((Decimal(gross) * 100 / (100 + rate)).quantize(Decimal(1)))


def make(payment, buyer, address, vat=""):
    """The invoice of a paid payment, made once. Raises ValueError in the customer's words."""
    if hasattr(payment, "invoice"):
        return payment.invoice
    if payment.state != Payment.PAID:
        raise ValueError("An invoice is made for a payment that went through.")
    if not ready():
        raise ValueError("We cannot make invoices yet. Please write to us.")
    rate, order = vat_rate(), payment.orders.filter(reprint_of=None).first()
    product = get_product(payment.product)
    copies = order.copies if order else 1
    full = payment.amount_pence + payment.discount_pence         # as it was that day, whatever the price is now
    title = (order.title if order else payment.about) or "Magazine"
    text = f"“{title}”, printed {product.name} magazine, {order.pages} pages, with its PDF. Standard delivery, free" if order else f"“{title}”, the PDF of the magazine"
    line_net, net = _net(full, rate), _net(payment.amount_pence, rate)
    lines = [{"text": text, "quantity": copies, "unit_pence": round(line_net / copies), "net_pence": line_net}]
    us = company()
    for _ in range(3):                         # two at once: the second takes the next number
        try:
            with transaction.atomic():
                number = (Invoice.objects.aggregate(n=Max("number"))["n"] or 0) + 1
                return Invoice.objects.create(
                    payment=payment, number=number, buyer=buyer.strip()[:120], buyer_address=address.strip()[:400], buyer_vat=vat.strip().upper()[:20],
                    seller={k: us.get(k, "") for k in ("name", "address", "city", "country", "company_number", "vat_number", "email")},
                    lines=lines, discount_pence=line_net - net, net_pence=net, vat_percent=rate, vat_pence=payment.amount_pence - net, total_pence=payment.amount_pence)
        except IntegrityError:
            payment.refresh_from_db()
            if Invoice.objects.filter(payment=payment).exists():
                return payment.invoice
    raise ValueError("Please try again.")
