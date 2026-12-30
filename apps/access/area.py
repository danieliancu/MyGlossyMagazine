"""The signed-in visitor's own pages, all under /account/: magazines, orders and settings.

They are nobody else's business. Without an account there is only the way to Sign in, no browser keeps a copy, and every
answer says noindex. robots.txt does not mention them: a search engine that may not ask would never read the noindex.
"""
import json
import re
import zipfile
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.http import StreamingHttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from django.views.decorators.http import require_POST

from apps.jobs.models import Job
from apps.library.expiry import delete_magazine
from apps.library.models import Photo
from apps.library.watcher import loose_photos
from apps.magazines import countries
from apps.magazines.models import Issue
from apps.magazines.products import get_product, may_print
from apps.magazines.services import ready_pdfs
from apps.magazines.views import own_cards

from apps.orders.models import Order
from apps.orders.production import forget, holding

from . import limits
from .models import Payment, Profile, country_of, name_of, remember_country, rename
from .owners import is_local

BOUGHT = [Payment.PAID, Payment.REFUNDED]
PASSWORD_TRIES = 20         # an hour, from one address


def private(view):
    @wraps(view)
    def shown(request, *args, **kwargs):
        if request.user.is_authenticated:
            response = view(request, *args, **kwargs)
        else:
            back = request.path if request.method == "GET" else reverse("account")
            response = redirect(f"{reverse('sign_in')}?next={back}")
        add_never_cache_headers(response)
        response["X-Robots-Tag"] = "noindex"
        return response
    return shown


@private
def magazines(request):
    uploaded, folders = own_cards(request)
    rows = uploaded + folders
    for row in rows:
        row["printable"] = bool(row["issue"]) and may_print(row["issue"])
    local = is_local(request)
    return render(request, "account/magazines.html", {
        "place": "account", "rows": rows, "changing": local or any(row.get("job") for row in rows),
        "folder_root": settings.IMPORT_ROOT, "loose": loose_photos() if local else 0})


def _amount(payment):
    return "Price not set yet" if payment.amount_pence is None else f"£{payment.amount_pence / 100:,.2f}"


def _bought(user):
    return Payment.objects.filter(user=user, state__in=BOUGHT).select_related("issue").order_by("-created_at")


@private
def orders(request):
    from apps.orders.models import PrintRates

    paid = list(_bought(request.user).prefetch_related("orders__files"))
    files, copies = ready_pdfs([p.issue for p in paid if p.issue]), PrintRates.objects.filter(pk=1, copies_open=True).exists()
    rows = [{"payment": p, "title": p.about, "edition": get_product(p.product).name, "country": countries.names().get(p.country, ""),
             "amount": _amount(p), "printable": bool(p.issue) and may_print(p.issue), "file": p.issue and files.get(p.issue.pk),
             "orders": [_copyable(o, copies) for o in p.orders.all() if o.received_at]}
            for p in paid]
    from apps.orders.invoices import ready

    return render(request, "account/orders.html", {"place": "orders", "rows": rows, "simulated": any(r["payment"].simulated for r in rows), "invoices": ready()})


def _copyable(order, copies):
    """`copies`: whether other copies are sold now."""
    from apps.orders.production import copyable

    order.can_copy = not order.reprint_of_id and copyable(order, copies)
    order.copies_closed = not order.can_copy and not order.reprint_of_id and order.sent and copies
    return order


@private
def preferences(request):
    return render(request, "account/settings.html", {
        "place": "settings", "countries": countries.names().items(), "country": country_of(request.user),
        "own": Issue.objects.filter(owner=request.user).count(), "news": Profile.objects.filter(user=request.user, news=True).exists()})


def _told(request, tone, words, place=""):
    tone(request, words)
    return redirect(reverse("settings") + place)


@private
@require_POST
def username(request):
    try:
        rename(request.user, request.POST.get("username", ""))
    except ValidationError as exc:
        return _told(request, messages.error, " ".join(exc.messages), "#username")
    return _told(request, messages.success, "Your username is saved.")


@private
@require_POST
def news(request):
    wanted = bool(request.POST.get("news"))
    Profile.objects.update_or_create(user=request.user, defaults={"news": wanted})
    return _told(request, messages.success, "We remind you about magazines you have not ordered." if wanted else "We send you no reminders.", "#emails")


@private
@require_POST
def country(request):
    code = request.POST.get("country", "")
    remember_country(request.user, code if code in countries.names() else "")
    return _told(request, messages.success, "Your country is saved.")


def _not_the_owner(request):
    """What is wrong with the password, asked again before something that a stranger at an open computer must not do."""
    if limits.often(request, "password", PASSWORD_TRIES):
        return "Too many tries. Please try again in an hour."
    return "" if request.user.check_password(request.POST.get("current", "")) else "The current password is not right."


@private
@require_POST
def password(request):
    if wrong := _not_the_owner(request):
        return _told(request, messages.error, wrong, "#password")
    fresh = request.POST.get("new", "")
    try:
        validate_password(fresh, request.user)
    except ValidationError as exc:
        return _told(request, messages.error, " ".join(exc.messages), "#password")
    request.user.set_password(fresh)
    request.user.save(update_fields=["password"])
    update_session_auth_hash(request, request.user)         # this browser stays signed in, every other one does not
    return _told(request, messages.success, "Your password is changed. Other devices have to sign in again.")


# --- a copy of everything ------------------------------------------------------------------

def _safe(name):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .") or "untitled"


def _everything(user):
    """(what we hold, as one document; [(name in the archive, file)])"""
    told, files = [], []
    for n, issue in enumerate(Issue.objects.filter(owner=user).order_by("created_at"), 1):
        seen = dict(issue.analyses.filter(state="done").values_list("sha256", "data"))
        folder, photos = f"{n} {_safe(issue.title)}", []
        for k, photo in enumerate(Photo.objects.filter(origin=Photo.UPLOAD, folder=str(issue.pk)).order_by("captured_at", "pk"), 1):
            name = f"{folder}/{k:03d} {_safe(photo.name)}"
            photos.append({"file": name, "name": photo.name, "taken": photo.captured_at, "caption": photo.caption,
                           "description": seen.get(photo.sha256)})
            files.append((name, settings.UPLOAD_ROOT / (photo.original_path or photo.rel_path)))
        told.append({"title": issue.title, "made": issue.created_at, "changed": issue.updated_at, "template": issue.style_id,
                     "language": issue.language, "pages": issue.page_count, "edition": issue.product,
                     "unlocked": issue.access == Issue.UNLOCKED, "answers": issue.brief,
                     "texts": [unit.content.get("texts", {}) for unit in issue.units.all()], "photos": photos})
    bought = [{"magazine": p.about, "edition": p.product, "format": p.format, "country": p.country, "amount_pence": p.amount_pence,
               "simulated": p.simulated, "date": p.created_at} for p in _bought(user)]
    return {"made": timezone.now(), "account": {"email": user.email, "username": name_of(user), "since": user.date_joined, "country": country_of(user)},
            "magazines": told, "orders": bought}, files


class _Pipe:
    """What the archive writes goes straight to the visitor: it can be larger than the memory, and leaves no file behind."""
    def __init__(self):
        self.parts = []

    def write(self, data):
        self.parts.append(bytes(data))
        return len(data)

    def flush(self):
        pass

    def take(self):
        data, self.parts = b"".join(self.parts), []
        return data


def _archive(document, files):
    pipe = _Pipe()
    with zipfile.ZipFile(pipe, "w", zipfile.ZIP_STORED) as archive:       # photographs do not get smaller
        archive.writestr("data.json", json.dumps(document, ensure_ascii=False, indent=2, default=str))
        for name, path in files:
            if not path.exists():
                continue
            with open(path, "rb") as photo, archive.open(name, "w") as entry:
                while chunk := photo.read(2**20):
                    entry.write(chunk)
                    yield pipe.take()
    yield pipe.take()


@private
@require_POST
def copy(request):
    document, files = _everything(request.user)
    response = StreamingHttpResponse(_archive(document, files), content_type="application/zip")
    response["Content-Disposition"] = f'attachment; filename="chiquemagazine-{timezone.localdate():%Y-%m-%d}.zip"'
    return response


# --- the end of an account -----------------------------------------------------------------

@private
@require_POST
def close(request):
    """The magazines, their photos and the account go at once. Of what was bought, only the figures stay, without a name."""
    user = request.user
    if user.is_staff:
        return _told(request, messages.error, "An account of the administration cannot be deleted here.", "#delete")
    if not request.POST.get("sure"):
        return _told(request, messages.error, "Please confirm first that everything may be deleted.", "#delete")
    if wrong := _not_the_owner(request):
        return _told(request, messages.error, wrong, "#delete")
    own = Issue.objects.filter(owner=user)
    if Job.objects.filter(issue__in=own, status__in=[Job.QUEUED, Job.RUNNING]).exists():
        return _told(request, messages.error, "One of your magazines is being composed. Delete the account when it is ready.", "#delete")
    if holding(payment__user=user):
        return _told(request, messages.error, "A printed magazine is on order. You can delete the account when it is on its way.", "#delete")
    forget(user)
    for issue in own:
        delete_magazine(issue)
    mine = Payment.objects.filter(user=user)
    Order.objects.filter(payment__in=mine.exclude(state__in=BOUGHT)).delete()
    mine.exclude(state__in=BOUGHT).delete()
    mine.update(title="", user=None)
    gone = User.objects.get(pk=user.pk)                     # request.user is nobody after logout()
    logout(request)
    gone.delete()
    messages.success(request, "Your account, your magazines and their photos are deleted.")
    return redirect("home")
