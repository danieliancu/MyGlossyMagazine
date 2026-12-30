"""From a paid order to a printed magazine on its way: prepare() the two files, send() them, sync() what the printer says.

Everything that does not add up stops this one order, with the reason in `review`, and waits for a person. The same send() serves
the admin's button and automatic sending, so that neither can skip a check. One order never becomes two: it is marked as being sent
before the printer is asked, and when no clear answer came the printer is asked whether it has it before anything is sent again.
"""
import hashlib
import io
import logging
import os
import shutil
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.db import transaction
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.access.models import Payment
from apps.jobs.runner import enqueue
from apps.layouts.constraints import ERROR, Finding, check, check_sequence
from apps.layouts.schema import Instance
from apps.magazines.products import get_product
from apps.marketing import conversions
from apps.rendering.images import LibrarySource, MissingSource, load_assets
from apps.rendering.pdf import PdfRenderer, cover_sheets, inside_sheets
from apps.rendering.preflight import inspect, summarise

from . import delays, followups, mail, payments
from .models import Feedback, Order, OrderFile, PrintSetup, Report, setup_of
from .offers import Blocked, offer
from .printer import STAGES, Job, Made, NotSetUp, PrinterDown, PrinterError, as_row, printer

log = logging.getLogger(__name__)
LOOKUPS = 3                     # times we ask whether an order without an answer has arrived, before a person has to look
WIDEST_SPINE = 6                # mm that the pictures of both sides can cover, see cover_sheets()


def stop(order, reason, tone="warn"):
    """Needs manual review."""
    if order.review != reason[:400]:
        order.tell(reason, tone)
    order.review = reason[:400]
    Order.objects.filter(pk=order.pk).update(review=order.review)


# --- the files ------------------------------------------------------------------------------------

def freeze(issue):
    """The pages as they are printed, kept with the order: what is changed in the magazine afterwards does not touch them."""
    from apps.magazines import services

    units = list(issue.units.all())
    services.without_placeholders(issue, units)
    return {"units": [{"first_page": u.first_page, "span": u.span, "instance": u.instance} for u in units]}


def pages_of(frozen):
    """[(first page, Instance)]"""
    return [(u["first_page"], Instance.model_validate(u["instance"])) for u in frozen["units"]]


def flaws(product_id, pages, count):
    """(everything there is to say about frozen pages, the assets they use)"""
    from apps.jobs.handlers import _verify_sources
    from apps.library.models import Photo

    product, instances = get_product(product_id), [i for _, i in pages]
    assets = load_assets(e.asset_id for i in instances for e in i.elements if e.type == "image")
    found = [f for first, i in pages for f in check(i, assets, first)]
    found += check_sequence([(first, i.span, i.kind) for first, i in pages], count) + _verify_sources(assets)
    try:
        product.inside(count)
    except ValueError as exc:
        found.append(Finding("pages", ERROR, str(exc)))
    if late := [p.name for p in Photo.objects.filter(pk__in=list(assets)) if p.waits]:
        found.append(Finding("original", ERROR, f"The original of {late[0]}{f' and {len(late) - 1} more' if len(late) > 1 else ''} has not arrived."))
    return found, assets


def errors_in(found):
    return list(dict.fromkeys(f"{f'Page {f.page}: ' if f.page else ''}{f.message}" for f in found if f.severity == ERROR))


def _sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as data:
        while chunk := data.read(2**20):
            digest.update(chunk)
    return digest.hexdigest()


def prepare(order_id, tell=lambda fraction, message: None):
    """Draw the cover and the inside from the original photographs, and read both back."""
    order = Order.objects.select_related("payment").get(pk=order_id)
    if order.production != Order.PREPARING:
        return
    if order.reprint_of_id or order.copy_of_id:     # the approved files again, never drawn anew
        _copy(order)
        return
    product = get_product(order.product)
    try:
        made = Made(**order.made) if order.made else printer().made(order.product, order.pages)
    except PrinterDown as exc:                       # the size of the cover is theirs to say: without it there is nothing to draw
        Order.objects.filter(pk=order.pk).update(retry_at=timezone.now() + timedelta(minutes=5))
        order.tell(str(exc), "warn")
        return
    except PrinterError as exc:
        stop(order, str(exc))
        return
    if made.spine_mm > WIDEST_SPINE:
        stop(order, f"A spine of {made.spine_mm:g} mm is wider than our cover can be drawn for.")
        return
    pages = pages_of(order.frozen)
    found, assets = flaws(order.product, pages, order.pages)
    if errors := errors_in(found):
        stop(order, "The print files were not made. " + " ".join(errors[:4]), "bad")
        return
    instances, rows = [i for _, i in pages], []
    plans = {OrderFile.INSIDE: inside_sheets(instances), OrderFile.COVER: cover_sheets(instances, made.spine_mm)}
    total, before = sum(map(len, plans.values())), 0
    if len(plans[OrderFile.INSIDE]) != product.inside(order.pages):
        stop(order, "The file with the inside has the wrong number of pages.", "bad")
        return
    settings.ORDERS_DIR.mkdir(parents=True, exist_ok=True)
    for kind, sheets in plans.items():
        partial = settings.ORDERS_DIR / f"{order.reference}-{kind}.partial"
        try:
            PdfRenderer(LibrarySource("source"), assets).render(
                instances, partial, {"title": f"{order.reference} {kind}"},
                lambda done, n: tell((before + done) / total * .9, f"{kind}, page {min(done + 1, n)} of {n}"), sheets)
            extra, facts = inspect(partial, instances, sheets)
            if errors := errors_in(extra):
                stop(order, f"The file {kind} is not right. " + " ".join(errors[:4]), "bad")
                return
            name = f"{order.reference}-{kind}-{_sha(partial)[:12]}.pdf"
            os.replace(partial, settings.ORDERS_DIR / name)
        except MissingSource:
            stop(order, "A photo can no longer be read.", "bad")
            return
        finally:
            partial.unlink(missing_ok=True)
        before += len(sheets)
        if kind == OrderFile.COVER:
            facts |= {"spine_mm": made.spine_mm}
        rows.append((kind, name, summarise((found if kind == OrderFile.INSIDE else []) + extra) | {"facts": facts}))
    _keep(order, rows, made)


def _keep(order, rows, made=None):
    old = {f.filename for f in order.files.all()}
    with transaction.atomic():
        for kind, name, report in rows:
            path = settings.ORDERS_DIR / name
            OrderFile.objects.update_or_create(order=order, kind=kind, defaults={
                "filename": name, "sha256": _sha(path), "size": path.stat().st_size, "report": report, "open_until": None, "fetched_at": None})
        changed = Order.objects.filter(pk=order.pk, production=Order.PREPARING).update(
            production=Order.READY, retry_at=None, **({"made": as_row(made)} if made else {}))
    _remove(old - {name for _, name, _ in rows})
    if changed:
        order.tell("The print files are ready.", "ok")
        offer_to_send(order.pk)


def _remove(names):
    for name in names:
        if not OrderFile.objects.filter(filename=name).exists():
            (settings.ORDERS_DIR / Path(name).name).unlink(missing_ok=True)


def _copy(order):
    """A reprint, or another copy the customer paid for, is the approved files again, under a name of its own."""
    rows, source = [], order.reprint_of or order.copy_of
    for file in source.files.all():
        if not file.path.exists() or _sha(file.path) != file.sha256:
            stop(order, f"The file {file.kind} of {source} is gone or has changed, so it cannot be printed again.", "bad")
            return
        name = f"{order.reference}-{file.kind}-{file.sha256[:12]}.pdf"
        shutil.copyfile(file.path, settings.ORDERS_DIR / name)
        rows.append((file.kind, name, file.report))
    if len(rows) != 2:
        stop(order, f"{source} has no print files any more.", "bad")
        return
    _keep(order, rows)


def again(order, user):
    """Make the files once more, with a fresh answer about the size of the cover. Only while nothing was sent."""
    if not Order.objects.filter(pk=order.pk, production__in=[Order.PREPARING, Order.READY]).update(
            production=Order.PREPARING, review="", retry_at=None, **({} if order.reprint_of_id or order.copy_of_id else {"made": {}})):
        return False
    order.tell("The print files are made again.", by=str(user))
    enqueue("prepare_order", order=order.pk)
    return True


# --- sending --------------------------------------------------------------------------------------

def approve(order, user):
    """“Approve & send to print”. It takes the doubts away that a person can decide about; what must not be printed stays stopped."""
    if not Order.objects.filter(pk=order.pk, production__in=[Order.READY, Order.SENDING]).update(review="", retry_at=None, approved_by=user, lookups=0):
        return False
    order.tell("Approved to be printed.", by=str(user))
    enqueue("send_order", order=order.pk, approved=True)
    return True


def offer_to_send(order_id):
    """Automatic sending, for an edition where it is switched on. A reprint always waits for a person."""
    order, now = Order.objects.get(pk=order_id), timezone.now()
    setup = setup_of(order.product)
    if order.production == Order.READY and not order.review and not order.reprint_of_id and setup.automatic and not setup.stopped and not (
            order.retry_at and order.retry_at > now):
        enqueue("send_order", order=order.pk, approved=False)


def _failed(order, reason):
    """Counts errors of the printer in a row. After enough of them automatic sending stops, until somebody switches it on again."""
    setup_of(order.product)
    PrintSetup.objects.filter(pk=order.product).update(failures=F("failures") + 1)
    setup = setup_of(order.product)
    if setup.automatic and not setup.stopped and setup.failures >= setup.stop_after:
        PrintSetup.objects.filter(pk=setup.pk).update(stopped=f"{setup.failures} errors in a row, the last one with {order}: {reason}"[:300])
        order.tell(f"Automatic sending of {setup} stopped after {setup.failures} errors in a row.", "bad")


def _blocks(order):
    """What stops it here already, whoever approved it."""
    payment, provider, product = order.payment, settings.BOOKVAULT["provider"], get_product(order.product)
    if payment.disputed:
        yield "The customer asked their bank for the money back."
    if payment.state != Payment.PAID or not order.received_at:
        yield "The payment is not confirmed, or was given back."
    if not order.reprint_of_id and payment.amount_pence != order.price_pence:
        yield "The payment is not for the price of this order."
    if order.simulated and provider != "simulated":
        yield "It was paid in a simulation or in Stripe's test mode. No real printer gets it."
    if provider == "bookvault" and not settings.PRINT_LIVE:
        yield "PRINT_LIVE is 0: no order reaches the printer."
    if provider == "bookvault" and not settings.PUBLIC_SITE_URL.startswith("https://"):
        yield "The printer cannot fetch the files: PUBLIC_SITE_URL needs an address with https."
    if order.pages not in product.pages:
        yield f"{order.pages} pages cannot be printed as {product.name}."
    files = list(order.files.all())
    if len(files) != 2:
        yield "The print files are missing. Make them again."
    for file in files:
        if file.report.get("blocked") or not file.path.exists() or _sha(file.path) != file.sha256:
            yield f"The file {file.kind} has errors, is gone or has changed. Make the files again."


def _job(order):
    links = {f.kind: settings.PUBLIC_SITE_URL + reverse("print_file", args=[f.token]) for f in order.files.all()}
    return Job(order.reference, order.product, order.pages, order.made["sku"], order.title, order.service_id,
               {k: getattr(order, k) for k in ("name", "line1", "line2", "town", "county", "postcode", "phone")}, links[OrderFile.COVER], links[OrderFile.INSIDE],
               order.copies)


def send(order_id, approved=False):
    order = Order.objects.select_related("payment", "reprint_of").get(pk=order_id)
    if order.production == Order.SENDING:
        look_up(order, approved)
        return
    if order.production != Order.READY or order.review:
        return
    if not approved:
        setup = setup_of(order.product)
        if order.reprint_of_id or not setup.automatic or setup.stopped:
            return
    if blocks := list(_blocks(order)):
        stop(order, " ".join(blocks[:3]))
        return
    income = 0 if order.reprint_of_id else order.income_pence
    try:
        ask = printer()
        if order.attempts and (known := ask.find(order.reference)):
            _accepted(order, known.id)
            return
        # no least margin for a reprint: it brings nothing in, and a person decided to pay for it
        found = offer(order.product, order.pages, order.postcode, income, least=-10**9 if order.reprint_of_id else None, copies=order.copies)
        size = ("sku", "spine_mm", "cover_width_mm", "cover_height_mm")
        if any(getattr(found.made, name) != order.made.get(name) for name in size):
            stop(order, "The printer now gives another size for the cover than the files were made for. Make the files again.")
            return
        asked, quoted = found.production + found.delivery + found.tax, (order.production_pence or 0) + (order.delivery_pence or 0) + (order.tax_pence or 0)
        doubts = []
        if not order.reprint_of_id and asked > quoted:
            doubts.append(f"The printer now asks £{asked / 100:.2f} instead of £{quoted / 100:.2f}. £{found.margin / 100:.2f} would be left.")
        if not order.reprint_of_id and order.payment.refunded_pence:
            doubts.append(f"£{order.payment.refunded_pence / 100:.2f} of the price was given back.")
        if doubts and not approved:
            stop(order, " ".join(doubts))
            return
        fields = found.fields() | {"quoted_at": timezone.now()}
        for name, value in fields.items():
            setattr(order, name, value)
        order.save(update_fields=list(fields))
        job = _job(order)
        if problems := ask.validate(job):
            stop(order, "The printer would not accept it: " + " ".join(map(str, problems))[:300])
            return
    except Blocked as exc:
        stop(order, exc.reason)
        return
    except NotSetUp as exc:
        stop(order, str(exc))
        return
    except PrinterError as exc:
        _failed(order, str(exc))
        stop(order, str(exc))
        return
    except PrinterDown as exc:                              # nothing was sent yet
        _failed(order, str(exc))
        if approved:
            stop(order, f"{exc} Nothing was sent. Approve it again in a while.")
        else:
            Order.objects.filter(pk=order.pk).update(retry_at=timezone.now() + timedelta(minutes=5))
            order.tell(f"{exc} Nothing was sent; it is tried again.", "warn")
        return
    _place(order, ask, job)


def _place(order, ask, job):
    now = timezone.now()
    with transaction.atomic():              # written down before the printer is asked, by one worker alone, and only if nothing changed
        paid = Payment.objects.filter(state=Payment.PAID, disputed=False)
        if not Order.objects.filter(pk=order.pk, production=Order.READY, review="", payment__in=paid).update(
                production=Order.SENDING, sending_at=now, attempts=F("attempts") + 1, lookups=0, retry_at=now + timedelta(minutes=2)):
            return
        order.files.update(open_until=now + timedelta(days=settings.PRINT_LINK_DAYS))
    try:
        number = ask.place(job)
    except PrinterError as exc:                             # a clear no
        Order.objects.filter(pk=order.pk, production=Order.SENDING).update(production=Order.READY, retry_at=None)
        order.files.update(open_until=None)
        _failed(order, str(exc))
        stop(order, str(exc), "bad")
        return
    except PrinterDown as exc:                              # it may have arrived: look_up() finds out
        _failed(order, str(exc))
        order.tell(f"{exc} We ask whether the order has arrived before anything is sent again.", "warn")
        return
    _accepted(order, number)


def _accepted(order, number):
    if Order.objects.filter(pk=order.pk, production__in=[Order.READY, Order.SENDING]).update(
            production=Order.SENT, provider_id=number, retry_at=None, review=""):
        order.files.filter(open_until=None).update(open_until=timezone.now() + timedelta(days=settings.PRINT_LINK_DAYS))
        order.tell(f"The printer accepted the order, as number {number}.", "ok")
        PrintSetup.objects.filter(pk=order.product).update(failures=0)
        enqueue("sync_order", order=order.pk)


def look_up(order, approved=False):
    """An order we sent without a clear answer: has it arrived? It is only sent again after a person said so, and not found once more."""
    if order.retry_at and order.retry_at > timezone.now() and not approved:
        return
    try:
        known = printer().find(order.reference)
    except PrinterError as exc:
        stop(order, str(exc))
        return
    except PrinterDown:
        known = None
    else:
        if known:
            _accepted(order, known.id)
            return
        if approved:
            if Order.objects.filter(pk=order.pk, production=Order.SENDING).update(production=Order.READY, retry_at=None):
                order.tell("The printer has no order with our number, so it is sent again.")
                send(order.pk, approved=True)
            return
    tries = order.lookups + 1
    Order.objects.filter(pk=order.pk).update(lookups=tries, retry_at=timezone.now() + timedelta(minutes=5 * 3 ** tries))
    if tries >= LOOKUPS or approved:
        stop(order, "The printer gave no clear answer, and we could not find the order there. Look for our number in the printer's own portal "
                    "before you approve it again.", "bad")


# --- afterwards -----------------------------------------------------------------------------------

def _rank(stage):
    return STAGES.index(stage) if stage in STAGES else -1


def _moment(text):
    found = parse_datetime(str(text)) if text else None
    return timezone.make_aware(found) if found and timezone.is_naive(found) else found


def sync(order_id):
    """What the printer says now. Its messages only make us look here, so that none of them can be false, early or late."""
    order = Order.objects.get(pk=order_id)
    if not order.provider_id:
        return
    try:
        known = printer().find(order.provider_id, "PodRef")
    except (PrinterError, PrinterDown) as exc:
        Order.objects.filter(pk=order.pk).update(synced_at=timezone.now())
        if isinstance(exc, PrinterError):
            order.tell(str(exc), "warn")
        return
    if known is None:
        stop(order, "The printer no longer knows this order.", "bad")
        return
    if known.reference and known.reference != order.reference:
        stop(order, f"The printer's number {order.provider_id} belongs to another order.", "bad")
        return
    with transaction.atomic():
        Order.objects.filter(pk=order.pk).update(synced_at=timezone.now())      # takes the write lock on SQLite as well
        order = Order.objects.select_for_update().get(pk=order.pk)
        now, news = timezone.now(), []
        if known.reached("SentToPrint") and not order.production_at:
            order.production_at = _moment(known.print_at) or now
            news.append("In production, says the printer.")
        rank = [Order.SENT, Order.PRINTING, Order.PRINTED]                      # never back
        wanted = Order.PRINTED if known.reached("Printed") else Order.PRINTING if known.reached("SentToPrint") else Order.SENT
        if order.production in rank and rank.index(wanted) > rank.index(order.production):
            order.production = wanted
        if _rank(known.stage) > _rank(order.provider_stage):
            order.provider_stage = known.stage
        shipped = known.reached("Dispatched")
        first = shipped and not order.shipped_at
        if first:
            order.shipped_at = _moment(known.shipped_at) or now
            order.ship_from, order.ship_by = delays.after_shipping(order.shipped_at)
            news.append(f"Shipped{f' with {known.carrier}' if known.carrier else ''}, says the printer.")
        if shipped:
            order.carrier = known.carrier[:120] or order.carrier
            order.tracking_number = known.tracking_number[:80] or order.tracking_number
            if known.tracking_url.startswith("https://") and len(known.tracking_url) <= 500:
                order.tracking_url = known.tracking_url
        for name in ("production_pence", "delivery_pence", "tax_pence"):
            if getattr(known, name) is not None:
                setattr(order, f"real_{name}", getattr(known, name))
        order.save()
        for line in news:
            order.tell(line, "ok")
        if first:
            mail.announce(order.payment, "shipped", order)
    if known.gone and not shipped:
        stop(order, "The order was deleted at the printer.", "bad")
    elif known.draft:
        stop(order, "The printer waits for our payment: there is not enough credit in the account. Pay it in the printer's portal.", "bad")


def reprint(order, user, why=""):
    """Another copy of the same approved files: an order of its own, with its own number, that the customer does not pay."""
    keep = ("issue", "title", "product", "pages", "revision", "frozen", "name", "line1", "line2", "town", "county", "postcode", "country", "phone", "email", "price_pence",
            "production_pence", "delivery_pence", "tax_pence", "service_id", "service_name", "service_tracked", "made", "simulated", "copies")
    first = order.reprint_of or order
    copy = Order.objects.create(payment=order.payment, reprint_of=first, fee_pence=0, vat_pence=0, received_at=timezone.now(), production=Order.PREPARING,
                                approved_by=user, **{name: getattr(order, name) for name in keep})
    copy.tell(f"A reprint of {first}.{f' {why}' if why else ''}", by=str(user))
    first.tell(f"Ordered once more, as {copy}.", by=str(user))
    enqueue("prepare_order", order=copy.pk)
    return copy


def routine():
    """Every minute, in the worker: picks up whatever was left lying, by a restart, a lost message or an error somewhere else."""
    now = timezone.now()
    due = Q(retry_at=None) | Q(retry_at__lte=now)
    payments.look_after()
    for pk in Order.objects.filter(due, production=Order.PREPARING, review="").values_list("pk", flat=True):
        enqueue("prepare_order", order=pk)
    for pk in Order.objects.filter(due, production=Order.READY, review="", reprint_of=None).values_list("pk", flat=True):
        offer_to_send(pk)
    for pk in Order.objects.filter(due, production=Order.SENDING, review="").values_list("pk", flat=True):
        enqueue("send_order", order=pk, approved=False)
    old = now - timedelta(minutes=settings.PRINT_POLL_MINUTES)
    waiting = Order.objects.filter(production__in=Order.AT_PRINTER).filter(
        Q(shipped_at=None) | Q(real_production_pence=None, shipped_at__gt=now - timedelta(days=7)))
    for pk in waiting.filter(Q(synced_at=None) | Q(synced_at__lt=old)).values_list("pk", flat=True)[:100]:
        enqueue("sync_order", order=pk)
    mail.look_after()
    delays.look_after()
    followups.look_after()
    from apps.access.letters import confirm_later, remind

    confirm_later()
    remind()
    for file in OrderFile.objects.filter(order__shipped_at__lt=now - timedelta(days=settings.PRINT_FILE_DAYS)):
        name = file.filename
        file.delete()
        _remove([name])


# --- for the rest of the site ---------------------------------------------------------------------

def copyable(order, copies=None):
    """Whether the customer can order another copy of exactly these pages: once we allow it, for a copy that has been made, while its
    approved files are still kept. The files are read through before printing (see _copy); here it is enough that they are there."""
    from .models import PrintRates

    if order.reprint_of_id or not order.sent or not (PrintRates.objects.filter(pk=1, copies_open=True).exists() if copies is None else copies):
        return False
    files = list(order.files.all())
    return len(files) == 2 and all(f.path.exists() and f.path.stat().st_size == f.size for f in files)


def holding(**where):
    """Whether a magazine or an account has an order that still needs it."""
    rows = Order.objects.filter(**where, shipped_at=None).exclude(production=Order.CANCELLED).select_related("payment")
    return any(o.holding for o in rows)


def forget(user):
    """The account goes: where it was sent and the files with the photographs go too. The figures stay, without a name."""
    orders = Order.objects.filter(payment__user=user)
    files = OrderFile.objects.filter(order__in=orders)
    names = list(files.values_list("filename", flat=True))
    files.delete()
    _remove(names)
    for report in Report.objects.filter(order__in=orders):
        report.delete()                                     # one by one: its photo goes with it
    Feedback.objects.filter(order__in=orders).delete()
    orders.update(gift_note="", delay_note="", name="", line1="", line2="", town="", county="", postcode="", phone="", email="", title="", frozen={}, tracking_number="", tracking_url="")


def call_off(order, user):
    """A person closes it: it is not made, or not waited for any more. Nothing is given back by this: that is done in Stripe."""
    if not Order.objects.filter(pk=order.pk, shipped_at=None).exclude(received_at=None).exclude(
            production__in=[Order.WAITING, Order.SENDING, Order.CANCELLED]).update(production=Order.CANCELLED, review="", retry_at=None):
        return False
    order.tell("Cancelled." + (f" The printer has it as number {order.provider_id}: it has to be stopped there too." if order.provider_id else ""), "warn", by=str(user))
    return True


def job(work):
    """As the job queue calls it. Something unexpected stops the order instead of trying it for ever."""
    def run(ctx):
        params = ctx.job.params
        try:
            return work(params, ctx)
        except Exception:
            order = Order.objects.filter(pk=params.get("order")).first()
            if order and order.production in (Order.PREPARING, Order.READY, Order.SENDING):
                stop(order, "Something went wrong on our side. Details are in the application window.", "bad")
            raise
    return run


HANDLERS = {
    "prepare_order": job(lambda p, ctx: prepare(p["order"], lambda f, m: ctx.stage("Making the print files", f, m))),
    "send_order": job(lambda p, ctx: send(p["order"], p.get("approved", False))),
    "sync_order": job(lambda p, ctx: sync(p["order"])),
    "send_email": job(lambda p, ctx: mail.send(p["mail"])),
    "send_conversions": job(lambda p, ctx: conversions.send(p["payment"])),
    "send_event": job(lambda p, ctx: conversions.send_step(p["magazine"], p["name"])),
    "ask_printer": job(lambda p, ctx: call_command("check_bookvault", stdout=io.StringIO(), stderr=io.StringIO())),
    "validate_sample": job(lambda p, ctx: call_command("validate_sample", closed=p.get("closed", False), by=p.get("by", ""),
                                                       stdout=io.StringIO(), stderr=io.StringIO())),
}
