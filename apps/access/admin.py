from django.contrib import admin
from unfold.admin import ModelAdmin

from . import show
from apps.magazines.countries import names

from .models import AICost, Payment, RateHit
from .money import exact


@admin.register(AICost)
class AICostAdmin(show.OnlyShown, ModelAdmin):
    list_display = ("created_at", "issue", "job", "what", "model", "status", "cost", "input_tokens", "output_tokens")
    list_filter = ("purpose", "state", "model")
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

    @admin.display(description="State", ordering="state")
    def status(self, row):
        return show.chip(*self.STATES[row.state][:2])

    def panels(self, row):
        tone, name, meaning = self.STATES[row.state]
        return [
            show.head(str(row), f"{row.issue.title if row.issue else 'Magazine deleted'} · {show.day(row.created_at)}", show.pill(tone, name), href=show.link(row.issue) if row.issue else None),
            show.tiles(
                show.tile("Cost", self.cost(row), "payments", f"${0 if row.state == AICost.RELEASED else row.micro_usd / 1_000_000:.6f}"),
                show.tile("Sent to the AI", f"{row.input_tokens:,}", "upload", "tokens: pieces of words and of the photo"),
                show.tile("Received", f"{row.output_tokens:,}", "download", "tokens")),
            show.facts("About this request", ("State", meaning), ("Magazine", row.issue.title, show.link(row.issue)) if row.issue else None,
                       ("Job", str(row.job), show.link(row.job)) if row.job else ("Job", "None: words rewritten one at a time"),
                       ("Counted towards", "The budget for paid magazines" if row.paid else "The free budget")),
        ]


@admin.register(Payment)
class PaymentAdmin(ModelAdmin):
    list_display = ("created_at", "issue", "product", "format", "where", "amount", "state", "simulated")
    list_filter = ("format", "state")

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
class UserAdmin(_UserAdmin, ModelAdmin):
    form, add_form, change_password_form = UserChangeForm, UserCreationForm, AdminPasswordChangeForm


@admin.register(Group)
class GroupAdmin(_GroupAdmin, ModelAdmin):
    pass
