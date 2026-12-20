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
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.magazines import countries
from apps.magazines.models import Issue
from apps.magazines.products import catalogue, get_product, may_print, product_ids
from apps.magazines.services import originals_missing, originals_of

from . import limits
from .models import Payment, country_of, remember_country, rename
from .owners import adopt, get_issue


def _next(request):
    target = request.POST.get("next") or request.GET.get("next") or ""
    safe = url_has_allowed_host_and_scheme(target, {request.get_host()}, require_https=request.is_secure())
    return target if safe else reverse("account")


def account(request, creating):
    """Sign in, or create an account. Magazines made before in this browser move into it."""
    context = {"creating": creating, "next": _next(request), "email": "", "name": ""}
    if request.method != "POST":
        return render(request, "account.html", context)
    email, password = request.POST.get("email", "").strip().lower()[:150], request.POST.get("password", "")
    context["email"], context["name"] = email, request.POST.get("username", "")[:60]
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
    adopt(request, user)            # before login() renews the session
    login(request, user)
    request.session.set_expiry(settings.SESSION_COOKIE_AGE)     # without an account it ends with the browser
    return redirect(context["next"])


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


def unlock(request, pk):
    """preview -> checkout_pending -> unlocked. Here one chooses: the PDF is paid from here, a printed copy needs an address first
    (apps/orders/views.py)."""
    from apps.orders import offers, payments
    from apps.orders.views import obstacles, pay

    issue, provider = get_issue(request, pk), payments.provider()
    if not provider:
        raise Http404
    if not request.user.is_authenticated:
        return redirect(f"{reverse('sign_up')}?next={request.path}")
    pending = issue.payments.filter(state=Payment.PENDING, user=request.user)
    if request.method != "POST":
        if "country" in request.GET:
            remember_country(request.user, request.GET["country"] if request.GET["country"] in countries.names() else "")
        country = country_of(request.user)
        waiting, originals = pending.filter(format=Payment.PDF).first(), originals_of(issue)
        return render(request, "unlock.html", {
            "issue": issue, "products": catalogue().products, "edition": get_product(issue.product), "unlocked": may_print(issue), "simulated": provider == "simulated",
            "countries": countries.names().items(), "country": country, "guess": not country and "country" not in request.GET, "place": countries.said(country),
            "prints": offers.prints_to(country), "pending": waiting, "pending_name": waiting and get_product(waiting.product).name,
            "wrong": "" if originals_missing(issue) else obstacles(issue), "originals": originals | {"saved": originals["total"] - originals["left"], "needed": originals_missing(issue)}})
    action, wanted, country = request.POST.get("action"), request.POST.get("product"), request.POST.get("country", "")
    if action == "start" and wanted in product_ids():
        if not offers.prints_to(country):
            messages.error(request, NOT_THERE)
        elif wanted != issue.product:           # another edition has other pages: it is composed and looked at before anybody pays for it
            messages.error(request, f"This magazine is made as {get_product(issue.product).name}. Make it as {get_product(wanted).name} first, and look at its pages.")
        elif wrong := obstacles(issue):
            messages.error(request, wrong)
        else:
            return redirect("checkout", pk=pk)
        return redirect("unlock", pk=pk)
    if action == "start" and wanted == Payment.PDF and not may_print(issue):
        for payment in pending:
            payments.cancel(payment)
        Payment.objects.create(issue=issue, title=issue.title, user=request.user, product=issue.product, format=Payment.PDF,
                               country=country if country in countries.names() else "", amount_pence=catalogue().pdf_pence)
        if issue.access == Issue.PREVIEW:
            Issue.objects.filter(pk=issue.pk).update(access=Issue.CHECKOUT)
        return redirect("unlock", pk=pk)
    payment = pending.filter(format=Payment.PDF).first()
    if action == "cancel" and payment:
        payments.cancel(payment)
        payments.back_to_preview(Issue.objects.get(pk=issue.pk))
        return redirect("magazine", pk=pk)
    if action != "pay" or not payment:
        return redirect("unlock", pk=pk)
    if payment.product != issue.product:        # it was made as another edition in the meantime
        Payment.objects.filter(pk=payment.pk, session_id="").update(product=issue.product)
    if not request.POST.get("agree"):           # without it the right to cancel within 14 days is not lost
        messages.error(request, "Please confirm first that you want the print file straight away.")
        return redirect("unlock", pk=pk)
    try:
        return pay(request, payment)
    except offers.Blocked as exc:
        messages.error(request, str(exc))
        return redirect("unlock", pk=pk)
