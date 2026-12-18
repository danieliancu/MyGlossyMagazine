from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import AICost, Payment, RateHit
from .money import exact


@admin.register(AICost)
class AICostAdmin(ModelAdmin):
    list_display = ("created_at", "issue", "job", "purpose", "model", "state", "cost", "input_tokens", "output_tokens")
    list_filter = ("purpose", "state", "model")
    list_select_related = ("issue", "job")
    raw_id_fields = ("issue", "job")

    @admin.display(description="Cost", ordering="micro_usd")
    def cost(self, row):
        return exact(row.micro_usd)


@admin.register(Payment)
class PaymentAdmin(ModelAdmin):
    list_display = ("created_at", "issue", "product", "amount", "state", "simulated")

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
