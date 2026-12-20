"""What one account did, for its page in the admin: magazines, AI requests, orders and print files, each a table.

`?show=magazines` (ai, orders, files) leaves only that table, with more rows; "View all" opens the admin list of it, filtered.
"""
from urllib.parse import urlencode

from django.db.models import Count, OuterRef, Q, Subquery, Sum
from django.urls import reverse

from apps.magazines.countries import names
from apps.magazines.models import AdmittedPhoto, Export, Issue, Unit

from . import show
from .models import AICost, Payment, name_of
from .money import exact, with_costs

FEW, MANY = 5, 100
SPENT = ~Q(state=AICost.RELEASED)
ORDERS = {Payment.PAID: (show.OK, "Paid"), Payment.PENDING: (show.WARN, "Not finished"), Payment.CANCELLED: (show.PLAIN, "Cancelled"),
          Payment.EXPIRED: (show.PLAIN, "Not finished in time"), Payment.REFUNDED: (show.WARN, "Refunded")}


def sterling(pence):
    return "" if pence is None else f"£{pence / 100:,.2f}"


def bought(count, pence):
    """The sum, or only how many while a price was not known."""
    return sterling(pence) if pence or not count else f"{count} order{'' if count == 1 else 's'}"


def listed(model, **filters):
    """The admin list of a model, filtered."""
    return f"{reverse(f'admin:{model._meta.app_label}_{model._meta.model_name}_changelist')}?{urlencode(filters)}"


def lists(user):
    return {"magazines": listed(Issue, owner__id__exact=user.pk), "ai": listed(AICost, issue__owner__id__exact=user.pk),
            "orders": listed(Payment, user__id__exact=user.pk), "files": listed(Export, issue__owner__id__exact=user.pk)}


def counted(users):
    """Users with the figures of their list. Each is counted apart, so that none multiplies another."""
    def one(rows, owner, figure):
        return Subquery(rows.filter(**{owner: OuterRef("pk")}).order_by().values(owner).annotate(n=figure).values("n"))

    costs, paid = AICost.objects.filter(SPENT), Payment.objects.filter(state=Payment.PAID)
    return users.annotate(
        magazines_made=one(Issue.objects, "owner", Count("pk")), ai_spent=one(costs, "issue__owner", Sum("micro_usd")),
        orders_paid=one(paid, "user", Count("pk")), pence_paid=one(paid, "user", Sum("amount_pence")),
        last_made=Subquery(Issue.objects.filter(owner=OuterRef("pk")).order_by("-updated_at").values("updated_at")[:1]))


def _magazines(user, limit):
    from apps.magazines.admin import ACCESS, edition

    spans = Unit.objects.filter(issue=OuterRef("pk")).order_by().values("issue").annotate(n=Sum("span")).values("n")
    rows = with_costs(Issue.objects.filter(owner=user)).annotate(made=Subquery(spans)).order_by("-updated_at")[:limit]
    return show.table("Magazines", ["Magazine", "State", "#Pages", "#AI cost", "Made", "Last change"], [[
        show.cell(m.title, f"{edition(m.product)} · {show.words(m.style_id)}", show.link(m)),
        show.cell(show.chip(show.BAD, "Not made") if m.problem else show.chip(*ACCESS.get(m.access, (show.PLAIN, m.access)))),
        show.cell(m.made or "-"), show.cell(exact(m.ai_all, m.ai_estimated), f"{m.ai_requests} request{'' if m.ai_requests == 1 else 's'}"),
        show.cell(show.day(m.created_at)), show.cell(show.day(m.updated_at))] for m in rows], "No magazines yet.")


def _ai(user, limit):
    from .admin import AICostAdmin

    rows = AICost.objects.filter(issue__owner=user).select_related("issue").order_by("-created_at")[:limit]
    return show.table("AI requests", ["When", "Magazine", "For", "State", "#Tokens", "#Cost"], [[
        show.cell(show.day(c.created_at), c.model, show.link(c)), show.cell(c.issue.title, href=show.link(c.issue)), show.cell(str(c)),
        show.cell(show.chip(*AICostAdmin.STATES[c.state][:2])), show.cell(f"{c.input_tokens + c.output_tokens:,}", f"{c.input_tokens:,} sent"),
        show.cell(exact(0 if c.state == AICost.RELEASED else c.micro_usd))] for c in rows], "No AI requests yet.")


def _orders(user, limit):
    from apps.magazines.admin import edition

    rows = Payment.objects.filter(user=user).select_related("issue").order_by("-created_at")[:limit]
    return show.table("Orders", ["When", "Magazine", "Ordered", "Country", "State", "#Amount"], [[
        show.cell(show.day(p.created_at), href=show.link(p)), show.cell(p.about or "Deleted", "" if p.issue else "No longer on the site", show.link(p.issue) if p.issue else None),
        show.cell(p.get_format_display(), edition(p.product)), show.cell(names().get(p.country, "-")), show.cell(show.chip(*ORDERS.get(p.state, (show.PLAIN, show.words(p.state))))),
        show.cell(sterling(p.amount_pence) or "-", "simulated" if p.simulated else "")] for p in rows], "Nothing ordered yet.")


def _files(user, limit):
    rows = Export.objects.filter(issue__owner=user).select_related("issue").order_by("-created_at")[:limit]
    return show.table("Print files", ["File", "Magazine", "#Version", "Made"], [[
        show.cell(e.download_name, href=show.link(e)), show.cell(e.issue.title, href=show.link(e.issue)), show.cell(e.revision), show.cell(show.day(e.created_at))] for e in rows],
        "No print files yet.")


TABLES = {"magazines": ("Magazines", _magazines), "ai": ("AI", _ai), "orders": ("Orders", _orders), "files": ("Print files", _files)}


def panels(user, chosen=""):
    mine, costs, orders = Issue.objects.filter(owner=user), AICost.objects.filter(issue__owner=user), Payment.objects.filter(user=user)
    paid = orders.filter(state=Payment.PAID).aggregate(n=Count("pk"), pence=Sum("amount_pence"))
    spent = costs.filter(SPENT).aggregate(n=Count("pk"), all=Sum("micro_usd"), photo=Sum("micro_usd", filter=Q(purpose=AICost.PHOTO)), text=Sum("micro_usd", filter=Q(purpose=AICost.TEXT)))
    counts = {"magazines": mine.count(), "ai": costs.count(), "orders": orders.count(), "files": Export.objects.filter(issue__owner=user).count()}
    simulated = orders.filter(state=Payment.PAID, simulated=True).exists()
    chosen, every = chosen if chosen in TABLES else "", lists(user)
    sections = []
    for key in [chosen] if chosen else TABLES:
        if not chosen and key != "magazines" and not counts[key]:
            continue                                                # what there is none of stands in the tabs as 0
        block = TABLES[key][1](user, MANY if chosen else FEW)
        if counts[key] > len(block["rows"]):
            block["more"] = {"href": every[key], "text": f"View all {counts[key]}"}
        sections.append(block)
    state = show.pill(show.BAD, "Switched off", "block") if not user.is_active else show.pill(show.NEW, "Admin", "shield_person") if user.is_staff else \
        show.pill(show.OK, "Customer", "shopping_bag") if paid["n"] else show.pill(show.PLAIN, "Has not bought", "person")
    return [
        show.head(name_of(user), user.email or user.username, state),
        show.tiles(
            show.tile("Magazines", counts["magazines"], "menu_book", f"{mine.filter(access=Issue.UNLOCKED).count()} paid", "?show=magazines"),
            show.tile("AI cost", exact(spent["all"]), "payments", f"{exact(spent['photo'])} photos, {exact(spent['text'])} writing", "?show=ai"),
            show.tile("Bought", bought(paid["n"], paid["pence"] or 0), "shopping_bag", f"{paid['n']} order{'' if paid['n'] == 1 else 's'}{', simulated' if simulated else ''}", "?show=orders"),
            show.tile("Photos", AdmittedPhoto.objects.filter(issue__owner=user).count(), "photo_library", "added to their magazines")),
        show.tabs("What to show", [("Everything", None, "?", not chosen), *((name, counts[key], f"?show={key}", key == chosen) for key, (name, _) in TABLES.items())]),
        *sections,
        show.facts("Account", ("Email", user.email), ("Joined", show.day(user.date_joined)), ("Last sign-in", show.day(user.last_login) or "Never"),
                   ("Country", names().get(getattr(getattr(user, "profile", None), "country", ""), "")),
                   ("Last change to a magazine", show.day(mine.order_by("-updated_at").values_list("updated_at", flat=True).first())),
                   ("Not counted here", "The AI cost of magazines that were deleted") if spent["n"] else None) if not chosen else None,
    ]
