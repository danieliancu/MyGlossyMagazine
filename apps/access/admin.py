from django.conf import settings
from django.contrib import admin, messages
from django.utils.html import format_html
from unfold.admin import ModelAdmin

from . import activity, show
from apps.magazines.countries import names

from .closing import close_account, why_kept
from .models import AICost, Payment, RateHit, person_of
from .money import exact


@admin.register(AICost)
class AICostAdmin(show.OnlyShown, ModelAdmin):
    list_display = ("created_at", "issue", "job", "what", "who", "model", "status", "cost", "input_tokens", "output_tokens")
    list_filter = ("purpose", "role", "state", "model", ("issue__owner", admin.RelatedOnlyFieldListFilter))
    list_select_related = ("issue", "job")
    fieldsets = [("Technical details", {"fields": ("model", "created_at")})]
    # what each state means: (colour, name, explanation)
    STATES = {AICost.SETTLED: (show.OK, "Paid", "The real cost of the request."), AICost.RELEASED: (show.PLAIN, "Cost nothing", "The request was not made or was refused, so the money set aside was freed."),
              AICost.RESERVED: (show.NEW, "Set aside", "An estimate, kept until the answer arrives."),
              AICost.UNCERTAIN: (show.WARN, "Estimated", "No clear answer came back, so the estimate is counted to be safe.")}

    @admin.display(description="Cost", ordering="micro_usd")
    def cost(self, row):
        return exact(0 if row.state == AICost.RELEASED else row.micro_usd)

    @admin.display(description="For", ordering="purpose")
    def what(self, row):
        return str(row)

    @admin.display(description="Spent by", ordering="role")
    def who(self, row):
        return row.role or {AICost.PHOTO: "Photo Editor", AICost.TEXT: "Writer"}.get(row.purpose, "")

    @admin.display(description="State", ordering="state")
    def status(self, row):
        return show.chip(*self.STATES[row.state][:2])

    def panels(self, row):
        tone, name, meaning = self.STATES[row.state]
        return [
            show.head(str(row), f"{row.issue.title if row.issue else 'Magazine deleted'} · {show.day(row.created_at)}", show.pill(tone, name), href=show.link(row.issue) if row.issue else None),
            show.tiles(
                show.tile("Cost", self.cost(row), "payments", f"£{0 if row.state == AICost.RELEASED else row.micro_usd / 1_000_000 * settings.USD_TO_GBP:.6f}"),
                show.tile("Sent to the AI", f"{row.input_tokens:,}", "upload", "tokens: pieces of words and of the photo"),
                show.tile("Received", f"{row.output_tokens:,}", "download", "tokens")),
            show.facts("About this request", ("State", meaning), ("Magazine", row.issue.title, show.link(row.issue)) if row.issue else None,
                       ("Job", str(row.job), show.link(row.job)) if row.job else ("Job", "None: words rewritten one at a time"),
                       ("Counted towards", "The budget for paid magazines" if row.paid else "The free budget")),
        ]


@admin.register(Payment)
class PaymentAdmin(show.OnlyShown, ModelAdmin):
    """To look at: only Stripe can say that something is paid (apps/orders/payments.py)."""
    list_display = ("created_at", "magazine", "product", "format", "where", "amount", "state", "simulated")
    list_filter = ("format", "state", ("user", admin.RelatedOnlyFieldListFilter))
    list_select_related = ("issue",)

    def has_delete_permission(self, request, obj=None):
        return False                            # a record of a sale

    @admin.display(description="Magazine", ordering="issue__title")
    def magazine(self, row):
        return row.about or "Deleted"

    @admin.display(description="Country", ordering="country")
    def where(self, row):
        return names().get(row.country, "")

    @admin.display(description="Amount", ordering="amount_pence")
    def amount(self, row):
        return "" if row.amount_pence is None else f"£{row.amount_pence / 100:,.3f}"


@admin.register(RateHit)
class RequestLimitAdmin(ModelAdmin):
    """How many costly requests one visitor (a hash of the address) made in one hour; old rows go after a day."""
    list_display = ("key", "window", "count")


# Users and groups, with the admin theme's own forms
from django.contrib.auth.admin import GroupAdmin as _GroupAdmin, UserAdmin as _UserAdmin  # noqa: E402
from django.contrib.auth.models import Group, User  # noqa: E402
from unfold.forms import AdminPasswordChangeForm, UserChangeForm, UserCreationForm  # noqa: E402

admin.site.unregister(User)
admin.site.unregister(Group)


@admin.register(User)
class UserAdmin(show.Shown, _UserAdmin, ModelAdmin):
    """The list shows what every account did, and one click on it everything about it; its own fields come after."""
    form, add_form, change_password_form = UserChangeForm, UserCreationForm, AdminPasswordChangeForm
    list_display = ("person", "called", "magazines_count", "ai_cost", "bought", "active_at", "last_login", "date_joined")
    list_select_related = ("profile",)
    ordering = ("-date_joined",)
    search_fields = ("username", "email", "first_name", "last_name", "profile__username")

    def get_queryset(self, request):
        return activity.counted(super().get_queryset(request))

    # An account goes from here as from its own Settings: magazines, photographs, files and addresses with it.
    def has_delete_permission(self, request, obj=None):
        return super().has_delete_permission(request, obj) and not (obj and why_kept(obj))

    def delete_model(self, request, obj):
        close_account(obj)

    def delete_queryset(self, request, queryset):
        for user in User.objects.filter(pk__in=[u.pk for u in queryset]):
            if why := why_kept(user):
                messages.warning(request, f"{user} was kept. {why}")
            else:
                close_account(user)

    def shown_panels(self, request, row):
        return activity.panels(row, request.GET.get("show", ""))

    @admin.display(description="Account", ordering="email")
    def person(self, row):
        return row.email or row.username

    @admin.display(description="Called", ordering="profile__username")
    def called(self, row):
        chosen = getattr(getattr(row, "profile", None), "username", "")          # read with the list, not once for every row
        return chosen or person_of(row)

    @admin.display(description="Magazines", ordering="magazines_made")
    def magazines_count(self, row):
        return self.figure(row, "magazines", row.magazines_made or 0)

    @admin.display(description="AI cost", ordering="ai_spent")
    def ai_cost(self, row):
        return self.figure(row, "ai", exact(row.ai_spent))

    @admin.display(description="Bought", ordering="pence_paid")
    def bought(self, row):
        return self.figure(row, "orders", show.chip(show.OK, activity.bought(row.orders_paid, row.pence_paid))) if row.orders_paid else show.chip(show.PLAIN, "Nothing yet")

    @admin.display(description="Last change to a magazine", ordering="last_made")
    def active_at(self, row):
        return row.last_made

    def figure(self, row, what, text):
        return format_html('<a href="{}?show={}#activity">{}</a>', show.link(row), what, text)


@admin.register(Group)
class GroupAdmin(_GroupAdmin, ModelAdmin):
    pass
