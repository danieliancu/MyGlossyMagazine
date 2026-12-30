from datetime import timedelta

from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.utils import timezone
from django.utils.dateparse import parse_date
from unfold.admin import ModelAdmin, TabularInline

from apps.access import show

from . import report
from .conversions import SECRETS, secret
from .models import AdSpend, Campaign, Discount, MarketingSettings, Visit


def pounds(pence):
    return f"{'−' if pence < 0 else ''}£{abs(pence) / 100:,.2f}"


def need(name, done, note=""):
    return {"name": name, "done": bool(done), "note": note, "href": ""}


def setup(row):
    """What Services & keys asks for: the public IDs and the secrets in .env, each said to be there or not."""
    ids = [need("GA4", row.ga4_measurement_id), need("Search Console", row.search_console_site), need("Microsoft Clarity", row.clarity_project_id),
           need("Google Ads", row.google_ads_conversion_id, "Purchases reach it through GA4: import the purchase event as a conversion in Google Ads."),
           need("Meta pixel", row.meta_pixel_id), need("Pinterest tag", row.pinterest_tag_id), need("TikTok pixel", row.tiktok_pixel_id)]
    keys = [need(name, secret(name), "There." if secret(name) else f"{name}, in the .env file on the server. {words}") for name, words in SECRETS.items()]
    return ids, keys


@admin.register(MarketingSettings)
class MarketingSettingsAdmin(show.Shown, ModelAdmin):
    """The public IDs are filled in here; the secrets are only said to be in .env or not."""
    fieldsets = [
        ("SEO", {"fields": ("indexed",)}),
        ("Google", {"fields": ("ga4_measurement_id", "ga4_property_id", "search_console_site", "google_ads_customer_id",
                               ("google_ads_conversion_id", "google_ads_conversion_label"))}),
        ("Microsoft", {"fields": ("clarity_project_id",)}),
        ("Meta, Pinterest, TikTok", {"fields": ("meta_pixel_id", ("pinterest_tag_id", "pinterest_ad_account_id"), "tiktok_pixel_id")}),
    ]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        if not self.has_view_permission(request):
            raise PermissionDenied
        return redirect("admin:marketing_marketingsettings_change", MarketingSettings.get().pk)

    def panels(self, row):
        ids, keys = setup(row)
        return [
            show.head("Services & keys", "Public IDs here, secrets only in .env", show.pill(show.OK, "Nothing to do") if all(n["done"] for n in ids + keys)
                      else show.pill(show.WARN, f"{sum(not n['done'] for n in ids + keys)} to do")),
            {"type": "needs", "title": "IDs", "sub": f"{sum(n['done'] for n in ids)} of {len(ids)}", "rows": ids, "wide": False},
            {"type": "needs", "title": "Secrets in .env", "sub": f"{sum(n['done'] for n in keys)} of {len(keys)}", "rows": keys, "wide": False},
            show.facts("How they fit together",
                       ("Links of ads", "utm_source = the network (google, meta, pinterest, tiktok), utm_medium = cpc or paid_social, utm_campaign = the Campaign's name here"),
                       ("Events", "view_preview, begin_checkout, purchase: the same names in every service"),
                       ("Counted once", "A purchase carries the payment's number as its event id, in the browser and from the server"),
                       ("Only on this site", "Our own figures under Sources: visits, magazines, previews, checkouts and sales of everybody, also of those who rejected cookies"),
                       ("Shared, only after consent", "Tags load only on public pages, after the visitor accepts, never in the editor, the account or the checkout. "
                        "The steps and the purchases sent from the server follow the same choice"),
                       ("Never sent", "Photos, texts, names, emails, addresses, IP addresses"), left=True),
        ]


TOLD = {"ga4": "Google Analytics", "meta": "Meta", "pinterest": "Pinterest", "tiktok": "TikTok"}        # the names of Conversion.service


def _outside(row, there):
    """What of a row of the funnel was told outside: a line under each figure, and the names for the label of the row."""
    out, lines, names = row["out"], {}, []
    if out["analytics"] or out["marketing"]:
        kinds = [k for k in ("analytics", "marketing") if out[k]]
        names += [n for k in kinds for n in there[k]] or ["services set up then"]
        lines["visits"] = max(out[k] for k in kinds)
    for step in ("previews", "checkouts"):
        if out[step]:
            names.append("Google Analytics")
            lines[step] = out[step]
    if out["paid"]:
        names += [TOLD.get(s, s) for s in out["paid"]]
        lines["paid"] = max(out["paid"].values())
    return lines, list(dict.fromkeys(names))


@admin.register(Visit)
class VisitAdmin(show.OnlyShown, ModelAdmin):
    """The funnel by source: visits, magazines begun, made, opened, checkouts, paid. Real payments only. One page, not a list of rows."""
    PERIODS = [(7, "7 days"), (30, "30 days"), (90, "90 days"), (365, "A year")]

    def changelist_view(self, request, extra_context=None):
        if not self.has_view_permission(request):
            raise PermissionDenied
        days = int(request.GET["days"]) if request.GET.get("days", "").isdigit() else None
        end = parse_date(request.GET.get("end", "")) or timezone.localdate()
        start = parse_date(request.GET.get("start", "")) or end - timedelta(days=(days or 30) - 1)
        if days:
            end, start = timezone.localdate(), timezone.localdate() - timedelta(days=days - 1)
        chosen = days or ((end - start).days + 1 if end == timezone.localdate() else None)
        rows, there = report.funnel(start, end), MarketingSettings.get().services()
        for r in rows:
            r["lines"], r["names"] = _outside(r, there)
        told = {k: sum(r["lines"].get(k, 0) for r in rows) for k in ("visits", "previews", "checkouts", "paid")}
        services = there["analytics"] + there["marketing"]
        totals = {k: sum(r[k] for r in rows) for k in ("visits", "made", "built", "previews", "checkouts", "paid", "income")}
        rate = lambda part, whole: f"{100 * part / whole:.0f}%" if whole and part else ""
        shown = [r | {"money": pounds(r["income"]), "unknown": r["source"] == "not known",
                      "source_said": "Not known" if r["source"] == "not known" else r["source"].capitalize() if r["source"] == "direct" else r["source"],
                      "medium_said": {"none": "—", "no consent": "From before we kept it for everybody"}.get(r["medium"], r["medium"]),
                      "preview_rate": rate(r["previews"], r["built"]), "paid_rate": rate(r["paid"], r["made"])} for r in rows]
        steps = [
            {"title": "Visits", "icon": "travel_explore", "value": totals["visits"], "note": "entries to the public pages"},
            {"title": "Magazines begun", "icon": "add_photo_alternate", "value": totals["made"], "note": "photos brought"},
            {"title": "Magazines made", "icon": "auto_awesome", "value": totals["built"], "note": rate(totals["built"], totals["made"]) and f"{rate(totals['built'], totals['made'])} of those begun"},
            {"title": "Previews opened", "icon": "auto_stories", "value": totals["previews"], "note": rate(totals["previews"], totals["built"]) and f"{rate(totals['previews'], totals['built'])} of those made, seen at the cover"},
            {"title": "Checkouts started", "icon": "shopping_cart", "value": totals["checkouts"], "note": rate(totals["checkouts"], totals["previews"]) and f"{rate(totals['checkouts'], totals['previews'])} of the previews"},
            {"title": "Paid", "icon": "payments", "value": totals["paid"], "note": f"{pounds(totals['income'])}, real payments only"},
        ]
        both = lambda k: {"here": totals[k], "out": told.get(k, 0), "only": totals[k] - told.get(k, 0)}
        split = [("Visits", both("visits"), "The services someone accepted see the page itself"), ("Magazines begun", both("made"), "Never told outside"),
                 ("Magazines made", both("built"), "Never told outside"), ("Previews opened", both("previews"), "Google Analytics, if measuring was accepted"),
                 ("Checkouts started", both("checkouts"), "Google Analytics, if measuring was accepted"),
                 ("Paid", both("paid"), "Google Analytics if measuring was accepted; Meta, Pinterest or TikTok if advertising was, and their own ad brought the buyer")]
        context = self.admin_site.each_context(request) | {
            "split": split, "services": services, "title": "Sources", "opts": self.model._meta, "start": start, "end": end, "periods": self.PERIODS, "chosen": chosen,
            "rows": shown, "totals": totals | {"money": pounds(totals["income"])}, "steps": steps} | (extra_context or {})
        return TemplateResponse(request, "admin/marketing_funnel.html", context)


class SpendInline(TabularInline):
    model = AdSpend
    extra = 1
    fields = ("day", "amount_pence", "note")


@admin.register(Campaign)
class CampaignAdmin(show.Shown, ModelAdmin):
    list_display = ("name", "utm_campaign", "channel", "starts", "ends", "orders", "left")
    inlines = [SpendInline]
    list_before_template = "admin/campaign_totals.html"

    def changelist_view(self, request, extra_context=None):
        c = report.overall()
        said = [("Paid orders", str(c["orders"])), ("Paid, after what was given back", pounds(c["income"])),
                ("What the orders leave", pounds(c["left"])), ("Ads, every campaign", "−" + pounds(c["spend"])),
                ("AI, every magazine, also those never bought", "−" + pounds(c["ai"])), ("Contribution", pounds(c["contribution"]))]
        return super().changelist_view(request, (extra_context or {}) | {"overall": said, "overall_loss": c["contribution"] < 0})

    @admin.display(description="Paid orders")
    def orders(self, row):
        return report.contribution(row)["orders"]

    @admin.display(description="Contribution")
    def left(self, row):
        return pounds(report.contribution(row)["contribution"])

    def panels(self, row):
        c = report.contribution(row)
        return [
            show.head(row.name, f"utm_campaign={row.utm_campaign}" + (f" · {row.channel}" if row.channel else "")),
            show.tiles(show.tile("Paid orders", c["orders"], "shopping_bag", f"{pounds(c['income'])} paid after what was given back, real payments only"),
                       show.tile("What the orders leave", pounds(c["left"]), "savings", "after printing, delivery, Stripe and VAT"),
                       show.tile("Contribution", pounds(c["contribution"]), "account_balance", "after ads and AI", alert=c["contribution"] < 0)),
            show.facts("How it is reckoned", ("Given back to customers, not counted as income", pounds(c["refunded"])),
                       ("What the orders leave, after what they cost even when the money was given back", pounds(c["left"])), ("Ads, entered below", "−" + pounds(c["spend"])),
                       ("AI for every magazine of the campaign, also those never bought", "−" + pounds(c["ai"])), ("Contribution", pounds(c["contribution"]))),
            show.note(show.PLAIN, "Deciding the budget", "Decide by what remains here, not by visits or clicks. We tie every magazine to its campaign ourselves, "
                      "whatever the visitor chose about cookies. Who comes back later in another browser is not recognised, so the true figure is at least this."),
        ]


@admin.register(Discount)
class DiscountAdmin(ModelAdmin):
    list_display = ("code", "said", "applies", "campaign", "starts", "ends", "uses", "active")
    list_filter = ("active", "applies", "campaign")
    search_fields = ("code",)
    readonly_fields = ("used",)
    fieldsets = [(None, {"fields": ("code", "active", "applies", "campaign")}), ("How much", {"fields": ("percent", "pence")}),
                 ("When and how often", {"fields": ("starts", "ends", "most_uses", "used"),
                                         "description": "Counted when a payment with the code is confirmed; while a checkout with it is open, that use is held for it. A printed order keeps at least the least profit: "
                                                        "a code that would go under it is refused for that order."})]

    @admin.display(description="Off")
    def said(self, row):
        return row.said

    @admin.display(description="Used")
    def uses(self, row):
        from apps.orders.discounts import held

        now = held(row.code)
        return (f"{row.used} of {row.most_uses}" if row.most_uses is not None else str(row.used)) + (f", {now} being paid" if now else "")

    def save_model(self, request, obj, form, change):
        obj.code = obj.code.strip().upper()
        super().save_model(request, obj, form, change)
