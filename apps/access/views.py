"""Accounts, the human check and the simulated payment."""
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

from apps.jobs.runner import enqueue
from apps.magazines import countries
from apps.magazines.models import Issue
from apps.magazines.products import catalogue, get_product, may_print, product_ids, too_small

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


def _too_small(product):
    return f"{product.name} holds at most {product.max_photos} photos, and this magazine has more."


NOT_THERE = "We do not print in this country yet. You can take the PDF instead."


def unlock(request, pk):
    """preview -> checkout_pending -> unlocked. One payment for one magazine; simulated, nothing leaves this computer."""
    issue = get_issue(request, pk)
    if not settings.SIMULATED_PAYMENTS:
        raise Http404
    if not request.user.is_authenticated:
        return redirect(f"{reverse('sign_up')}?next={request.path}")
    if request.method != "POST":
        if "country" in request.GET:
            remember_country(request.user, request.GET["country"] if request.GET["country"] in countries.names() else "")
        country = country_of(request.user)
        pending = issue.payments.filter(state=Payment.PENDING, user=request.user).first()
        return render(request, "unlock.html", {
            "issue": issue, "products": [(p, too_small(issue, p)) for p in catalogue().products], "edition": get_product(issue.product),
            "admitted": issue.admitted.count(), "unlocked": may_print(issue),
            "countries": countries.names().items(), "country": country, "guess": not country and "country" not in request.GET, "place": countries.said(country), "prints": countries.prints_in(country),
            "pending": pending, "pending_name": pending and get_product(pending.product).name, "pending_place": pending and countries.said(pending.country)})
    action = request.POST.get("action")
    with transaction.atomic():
        issue = Issue.objects.select_for_update().get(pk=issue.pk)
        pending = issue.payments.filter(state=Payment.PENDING, user=request.user)
        wanted, country = request.POST.get("product"), request.POST.get("country", "")
        if action == "start" and wanted in (Payment.PDF, *product_ids()):
            printed = wanted != Payment.PDF                     # the PDF is of the magazine as it is now
            product = get_product(wanted if printed else issue.product)
            if printed and not countries.prints_in(country):
                messages.error(request, NOT_THERE)
                return redirect("unlock", pk=pk)
            if too_small(issue, product):
                messages.error(request, _too_small(product))
                return redirect("unlock", pk=pk)
            pending.update(state=Payment.CANCELLED)
            Payment.objects.create(issue=issue, title=issue.title, user=request.user, product=product.id, format=Payment.PRINT if printed else Payment.PDF,
                                   country=country if country in countries.names() else "", amount_pence=product.price_pence if printed else catalogue().pdf_pence)
            if issue.access != Issue.UNLOCKED:
                issue.access = Issue.CHECKOUT
                issue.save(update_fields=["access"])
            return redirect("unlock", pk=pk)
        payment = pending.first()
        if action == "cancel" and payment:
            pending.update(state=Payment.CANCELLED)
            if issue.access != Issue.UNLOCKED:
                issue.access = Issue.PREVIEW
                issue.save(update_fields=["access"])
            return redirect("magazine", pk=pk)
        if action != "pay" or not payment:
            return redirect("unlock", pk=pk)
        if too_small(issue, get_product(payment.product)):       # photos were added in the meantime
            pending.update(state=Payment.CANCELLED)
            messages.error(request, _too_small(get_product(payment.product)))
            return redirect("unlock", pk=pk)
        if payment.printed and not countries.prints_in(payment.country):       # it was switched off in the meantime
            pending.update(state=Payment.CANCELLED)
            messages.error(request, NOT_THERE)
            return redirect("unlock", pk=pk)
        if not request.POST.get("agree"):       # without it the right to cancel within 14 days is not lost
            messages.error(request, "Please confirm first that you want the print file straight away.")
            return redirect("unlock", pk=pk)
        pending.update(state=Payment.PAID)
        order = product_ids()
        better = max([payment.product, issue.unlocked_product or order[0]], key=order.index)
        changed = issue.product != payment.product
        issue.access, issue.unlocked_product, issue.product = Issue.UNLOCKED, better, payment.product
        issue.save(update_fields=["access", "unlocked_product", "product"])
    name = get_product(payment.product).name
    messages.success(request, f"Your printed {name} magazine for {countries.said(payment.country)} is ordered, as a simulation. The print PDF is yours too." if payment.printed
                     else f"{name} is unlocked. Your pages, texts and analyses are kept.")
    if changed and issue.units.exists():
        return redirect("job", pk=enqueue("build", issue).pk)
    return redirect("magazine", pk=pk)
