"""Accounts, the human check and the choice of what to buy."""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.views.decorators.http import require_POST

from apps.magazines import countries
from apps.magazines.models import Issue
from apps.magazines.products import catalogue, get_product, may_print, product_ids
from apps.magazines.services import empty_places, originals_missing, originals_of

from . import letters, limits
from .models import Payment, Profile, country_of, remember_country, rename
from .owners import adopt, get_issue


def _next(request):
    target = request.POST.get("next") or request.GET.get("next") or ""
    safe = url_has_allowed_host_and_scheme(target, {request.get_host()}, require_https=request.is_secure())
    return target if safe else reverse("account")


def account(request, creating):
    """Sign in, or create an account. Magazines made before in this browser move into it."""
    context = {"creating": creating, "next": _next(request), "email": request.GET.get("email", "")[:150], "name": ""}
    if request.method != "POST":
        return render(request, "account.html", context)
    email, password = request.POST.get("email", "").strip().lower()[:150], request.POST.get("password", "")
    context["email"], context["name"], context["news"] = email, request.POST.get("username", "")[:60], bool(request.POST.get("news"))
    try:
        limits.check(request, "account")
        if creating:
            validate_email(email)
            validate_password(password, User(username=email, email=email))
            with transaction.atomic():
                user = User.objects.create_user(email, email, password)
                if context["name"].strip():
                    rename(user, context["name"])
        else:
            user = authenticate(request, username=email, password=password)
            if user is None:
                raise ValidationError("The email address or the password is not right.")
    except limits.Refused as exc:
        return render(request, "account.html", context | {"errors": [str(exc)], "challenge": exc.challenge}, status=exc.status)
    except IntegrityError:
        return render(request, "account.html", context | {"errors": ["This address cannot be used. Sign in if you have an account."]}, status=422)
    except ValidationError as exc:
        return render(request, "account.html", context | {"errors": exc.messages}, status=422)
    if creating:                    # the address is confirmed by a link; nothing waits for it, but the account shows it until then
        if context["news"]:
            Profile.objects.update_or_create(user=user, defaults={"news": True})
        _ask_to_confirm(request, user)
    adopt(request, user)            # before login() renews the session: the same magazines, only those of this browser
    chosen = request.session.get(COUNTRY, "")
    login(request, user)
    if chosen in countries.names() and not country_of(user):     # an account that has a country keeps it
        remember_country(user, chosen)
    request.session.set_expiry(settings.SESSION_COOKIE_AGE)     # without an account it ends with the browser
    return redirect(context["next"])


def _ask_to_confirm(request, user):
    link = letters.confirm_link(request, user)
    sent = letters.send(user.email, "Confirm your email address", f"Please confirm that this is your address, so that the news about your "
                        f"orders reaches you:\n\n{link}\n\nThe link works for {letters.CONFIRM_DAYS} days. If you did not create an account, ignore this email.")
    if not sent and settings.DEBUG:
        messages.info(request, f"Email is not set up here. The link to confirm the address: {link}")


def account_context(request):
    """For the account's own pages: the address, while it is not confirmed."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated or user.is_staff:
        return {}
    return {} if letters.is_confirmed(user) else {"unconfirmed": user.email}


def forgot(request):
    """A link for a new password, by email. The same answer whether the address has an account or not."""
    if request.method != "POST":
        return render(request, "forgot.html", {"email": request.GET.get("email", "")})
    email = request.POST.get("email", "").strip().lower()[:150]
    try:
        limits.check(request, "account")
    except limits.Refused as exc:
        return render(request, "forgot.html", {"email": email, "errors": [str(exc)], "challenge": exc.challenge}, status=exc.status)
    user = User.objects.filter(email__iexact=email, is_active=True).first() if email else None
    if user and user.has_usable_password():
        link = letters.reset_link(request, user)
        sent = letters.send(user.email, "A new password for Chique Magazine", f"Someone asked for a new password for this account. If it was you, "
                            f"choose it here:\n\n{link}\n\nThe link works for three hours and only once. If it was not you, ignore this email: "
                            "nothing changes.")
        if not sent and settings.DEBUG:
            messages.info(request, f"Email is not set up here. The link: {link}")
    return render(request, "forgot.html", {"sent": True, "email": email})


def reset(request, uid, token):
    """The new password, from the link. The link ends when it is used: the token depends on the old password."""
    from django.contrib.auth.tokens import default_token_generator
    from django.utils.http import urlsafe_base64_decode

    try:
        user = User.objects.get(pk=urlsafe_base64_decode(uid).decode(), is_active=True)
    except (User.DoesNotExist, ValueError, TypeError, OverflowError):
        user = None
    if user is None or not default_token_generator.check_token(user, token):
        return render(request, "reset.html", {"wrong": True}, status=400)
    if request.method != "POST":
        return render(request, "reset.html", {})
    password = request.POST.get("password", "")
    try:
        validate_password(password, user)
    except ValidationError as exc:
        return render(request, "reset.html", {"errors": exc.messages}, status=422)
    user.set_password(password)
    user.save(update_fields=["password"])          # signed out everywhere else
    letters.mark_confirmed(user)                  # the link came to this address
    messages.success(request, "Your new password is set. Sign in with it.")
    return redirect(f"{reverse('sign_in')}?{urlencode({'email': user.email})}")


def confirm(request, token):
    user = letters.confirmed_user(token)
    if user is None:
        messages.error(request, "This link is not valid any more. Sign in and ask for a new one in your account.")
        return redirect("sign_in")
    letters.mark_confirmed(user)
    messages.success(request, "Thank you, your email address is confirmed.")
    return redirect("account" if request.user.is_authenticated else "sign_in")


@require_POST
def confirm_again(request):
    if not request.user.is_authenticated:
        return redirect("sign_in")
    try:
        limits.check(request, "account")
    except limits.Refused as exc:
        messages.error(request, str(exc))
        return redirect(_next(request))
    _ask_to_confirm(request, request.user)
    if settings.EMAIL_READY:
        messages.success(request, f"We sent the link again to {request.user.email}.")
    return redirect(_next(request))


def no_reminders(request, token):
    """The link at the end of a reminder: no account needed, nothing else changes."""
    user = letters.no_reminders_user(token)
    if user:
        Profile.objects.update_or_create(user=user, defaults={"news": False})
        messages.success(request, "We send you no more reminders.")
    else:
        messages.error(request, "This link does not work. Sign in and change it in your settings.")
    return redirect("home")


def sign_in(request):
    return account(request, False)


def sign_up(request):
    return account(request, True)


@require_POST
def sign_out(request):
    logout(request)
    return redirect("home")


@require_POST
def human(request):
    if limits.solve_challenge(request, request.POST.get("answer", "")):
        return JsonResponse({"ok": True})
    return JsonResponse({"error": "The check did not succeed. Please try again."}, status=403)


NOT_THERE = "We do not print in this country yet. You can take the PDF instead."


COUNTRY, CHOICE = "offer_country", "offer_choice"


def _country(request):
    """Chosen for this offer in this browser, else the account's own."""
    chosen = request.session.get(COUNTRY, "")
    if chosen in countries.names():
        return chosen
    return country_of(request.user) if request.user.is_authenticated else ""


def _remember(request, code):
    """Chosen by hand. A guess from the time zone never comes here."""
    code = code if code in countries.names() else ""
    request.session[COUNTRY] = code
    if request.user.is_authenticated:
        remember_country(request.user, code)


def _chosen(request, pk, wanted=None):
    """What was chosen for this magazine before the account: kept, or taken back once."""
    kept = dict(request.session.get(CHOICE, {}))
    if wanted is not None:
        kept[str(pk)] = wanted
    else:
        wanted = kept.pop(str(pk), None)
    request.session[CHOICE] = kept
    return wanted


def _start(request, issue, wanted, country):
    """The choice made: a printed copy goes on to the address, the PDF to its payment. Anything against it is said on the offer."""
    from apps.orders import offers, payments
    from apps.orders.views import obstacles

    pk = issue.pk
    if wanted in product_ids():
        if not offers.prints_to(country):
            messages.error(request, NOT_THERE)
        elif wanted != issue.product:           # another edition has other pages: it is composed and looked at before anybody pays for it
            messages.error(request, f"This magazine is made as {get_product(issue.product).name}. Make it as {get_product(wanted).name} first, and look at its pages.")
        elif wrong := obstacles(issue):
            messages.error(request, wrong)
        else:
            return redirect("checkout", pk=pk)
        return redirect("unlock", pk=pk)
    if wanted == Payment.PDF and not may_print(issue):
        for payment in issue.payments.filter(state=Payment.PENDING, user=request.user):
            payments.cancel(payment)
        Payment.objects.create(issue=issue, title=issue.title, user=request.user, product=issue.product, format=Payment.PDF,
                               country=country if country in countries.names() else "", amount_pence=catalogue().pdf_pence)
        if issue.access == Issue.PREVIEW:
            Issue.objects.filter(pk=issue.pk).update(access=Issue.CHECKOUT)
    return redirect("unlock", pk=pk)


def unlock(request, pk):
    """preview -> checkout_pending -> unlocked. The offer is shown to everyone; an account is asked for when one chooses, and after it
    the choice goes on by itself. The PDF is paid from here, a printed copy needs an address first (apps/orders/views.py)."""
    from apps.magazines.services import photo_count
    from apps.magazines.views import _editions
    from apps.orders import offers, payments
    from apps.orders.views import obstacles, pay

    issue, provider = get_issue(request, pk), payments.provider()
    if not provider:
        raise Http404
    signed = request.user.is_authenticated
    pending = issue.payments.filter(state=Payment.PENDING, user=request.user) if signed else Payment.objects.none()
    if request.method != "POST":
        guessed = "guess" in request.GET and request.GET.get("country") in countries.names()
        if "country" in request.GET and not guessed:
            _remember(request, request.GET["country"])
        country = request.GET["country"] if guessed else _country(request)
        if signed and (wanted := _chosen(request, pk)) in (Payment.PDF, *product_ids()):
            # back from the account: on to what was chosen, checked again. Nothing is paid without the person pressing Pay.
            return _start(request, issue, wanted, country)
        waiting, originals = pending.filter(format=Payment.PDF).first(), originals_of(issue)
        fitting = {row["product"].id for row in _editions(issue, photo_count(issue)) if row["fits"]}
        return render(request, "unlock.html", {
            "issue": issue, "products": [p for p in catalogue().products if p.id == issue.product or p.id in fitting],
            "edition": get_product(issue.product), "unlocked": may_print(issue), "simulated": provider == "simulated", "signed": signed,
            "countries": countries.names().items(), "country": country, "guess": not country and "country" not in request.GET, "guessed": guessed, "place": countries.said(country),
            "prints": offers.prints_to(country), "pending": waiting, "pending_name": waiting and get_product(waiting.product).name,
            "wrong": "" if originals_missing(issue) else obstacles(issue), "originals": originals | {"saved": originals["total"] - originals["left"], "needed": originals_missing(issue)},
            "empty": None if may_print(issue) else empty_places(issue)})
    action, wanted, country = request.POST.get("action"), request.POST.get("product"), request.POST.get("country", "")
    if action == "start" and not signed:        # the account comes now, and then straight back to this choice
        if wanted not in (Payment.PDF, *product_ids()):
            return redirect("unlock", pk=pk)
        _remember(request, country)             # pressed with this country showing: now it is chosen
        _chosen(request, pk, wanted)
        return redirect(f"{reverse('sign_up')}?{urlencode({'next': request.path})}")
    if not signed:
        return redirect("unlock", pk=pk)
    if action == "start":
        return _start(request, issue, wanted, country)
    payment = pending.filter(format=Payment.PDF).first()
    if action == "cancel" and payment:
        payments.cancel(payment)
        payments.back_to_preview(Issue.objects.get(pk=issue.pk))
        return redirect("magazine", pk=pk)
    if action in ("code", "uncode") and payment:
        from apps.orders.views import _code

        _code(request, payment)
        return redirect("unlock", pk=pk)
    if action != "pay" or not payment:
        return redirect("unlock", pk=pk)
    if payment.product != issue.product:        # it was made as another edition in the meantime
        Payment.objects.filter(pk=payment.pk, session_id="").update(product=issue.product)
    if not request.POST.get("agree"):           # without it the right to cancel within 14 days is not lost
        messages.error(request, "Please confirm first that you want the print file straight away.")
        return redirect("unlock", pk=pk)
    try:
        from apps.orders import discounts

        discounts.still(payment)
        return pay(request, payment)
    except offers.Blocked as exc:
        messages.error(request, str(exc))
        return redirect("unlock", pk=pk)
