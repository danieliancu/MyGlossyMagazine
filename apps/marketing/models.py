"""Where buyers come from, the public IDs of the services that measure it, and what a campaign costs. No personal data: a visit is
a number on a day, a magazine keeps only the source, medium and campaign it was made from, and the click id of an ad network."""
from django.core.validators import MaxValueValidator, RegexValidator
from django.db import models

SAFE = RegexValidator(r"^[A-Za-z0-9_\-:./]*$", "Only letters, digits and - _ : . / are allowed in an ID.")


def _id(label, help_text="", length=80):
    return models.CharField(label, max_length=length, blank=True, default="", validators=[SAFE], help_text=help_text)


class MarketingSettings(models.Model):
    """One row: the public IDs, edited here. The secrets stay in .env and are only said to be there or not."""
    indexed = models.BooleanField("Let search engines index the site", default=False,
                                  help_text="Off: every page asks Google and the others to leave it out, and robots.txt names no sitemap. "
                                            "Turn it on when the site is ready to be found.")
    ga4_measurement_id = _id("GA4 measurement ID", "G-XXXXXXXXXX, in Google Analytics: Admin, Data streams.")
    ga4_property_id = _id("GA4 property ID", "The number of the property, for reading reports later.")
    search_console_site = models.CharField("Search Console site", max_length=200, blank=True, default="",
                                           help_text="As Search Console writes it, for example sc-domain:chiquemagazine.com.")
    clarity_project_id = _id("Microsoft Clarity project ID")
    google_ads_customer_id = _id("Google Ads customer ID", "123-456-7890.")
    google_ads_conversion_id = _id("Google Ads conversion ID", "AW-XXXXXXXXX.")
    google_ads_conversion_label = _id("Google Ads conversion label")
    meta_pixel_id = _id("Meta pixel ID")
    pinterest_tag_id = _id("Pinterest tag ID")
    pinterest_ad_account_id = _id("Pinterest ad account ID", "Needed to send purchases from the server.")
    tiktok_pixel_id = _id("TikTok pixel ID")

    class Meta:
        verbose_name = verbose_name_plural = "services & keys"

    def __str__(self):
        return "Services & keys"

    @classmethod
    def get(cls):
        return cls.objects.get_or_create(pk=1)[0]

    def services(self):
        """The services set up, by what a visitor has to accept for them."""
        named = lambda *pairs: [name for name, there in pairs if there]
        return {"analytics": named(("Google Analytics", self.ga4_measurement_id), ("Microsoft Clarity", self.clarity_project_id)),
                "marketing": named(("Google Ads", self.google_ads_conversion_id), ("Meta", self.meta_pixel_id),
                                   ("Pinterest", self.pinterest_tag_id), ("TikTok", self.tiktok_pixel_id))}


class Visit(models.Model):
    """Entries to the site, counted together by us, for everybody: nothing about the visitor. `analytics` and `marketing` are those
    of them that the services set up saw too, because the visitor accepted."""
    day = models.DateField(db_index=True)
    source = models.CharField(max_length=60)
    medium = models.CharField(max_length=40)
    campaign = models.CharField(max_length=80, blank=True)
    landing = models.CharField(max_length=120)
    count = models.PositiveIntegerField(default=0)
    analytics = models.PositiveIntegerField(default=0)
    marketing = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name, verbose_name_plural = "source", "sources"
        constraints = [models.UniqueConstraint(fields=["day", "source", "medium", "campaign", "landing"], name="one_visit_row")]


class Campaign(models.Model):
    name = models.CharField(max_length=80)
    utm_campaign = models.CharField("utm_campaign", max_length=80, unique=True, validators=[SAFE],
                                    help_text="Exactly as in the links of the ads, for example wedding-2027.")
    channel = models.CharField(max_length=40, blank=True, help_text="Google Ads, Meta, Pinterest, TikTok, email…")
    starts = models.DateField(null=True, blank=True)
    ends = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["-starts", "name"]

    def __str__(self):
        return self.name


class AdSpend(models.Model):
    """What a campaign cost on a day, entered by hand from the network's own report."""
    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="spend")
    day = models.DateField()
    amount_pence = models.PositiveIntegerField("amount (pence)")
    note = models.CharField(max_length=120, blank=True)

    class Meta:
        verbose_name, verbose_name_plural = "ad spend", "ad spend"
        ordering = ["-day"]


class Event(models.Model):
    """A step of a magazine told to GA4 from the server, once: view_preview, begin_checkout. Only for a visitor who accepted measuring."""
    issue_id = models.UUIDField(db_index=True)
    name = models.CharField(max_length=20)
    state = models.CharField(max_length=8, default="waiting")
    at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["issue_id", "name"], name="one_event_per_magazine")]


class Conversion(models.Model):
    """A purchase told to one service, from the server, once."""
    payment = models.ForeignKey("access.Payment", on_delete=models.CASCADE, related_name="conversions")
    service = models.CharField(max_length=12)
    state = models.CharField(max_length=8, default="waiting")       # waiting, sent, skipped, failed
    note = models.CharField(max_length=300, blank=True)
    at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["payment", "service"], name="one_conversion_per_service")]


class Discount(models.Model):
    """A code a customer types before paying. Tied to a campaign, a sale made with it counts for that campaign. Never below the least
    profit of a printed order: a code that would go under it is refused for that order."""
    BOTH, PRINT, PDF = "both", "print", "pdf"
    code = models.CharField(max_length=30, unique=True, validators=[RegexValidator(r"^[A-Z0-9-]{3,30}$", "3 to 30 capital letters, digits or dashes.")],
                            help_text="What the customer types, for example WEDDING15. Capital letters, digits and dashes.")
    percent = models.PositiveSmallIntegerField("Percent off", null=True, blank=True, validators=[MaxValueValidator(90)],
                                               help_text="Either a percent (at most 90)…")
    pence = models.PositiveIntegerField("Amount off, in pence", null=True, blank=True, help_text="…or a fixed amount, for example 300 for £3.")
    applies = models.CharField("For", max_length=5, choices=[(BOTH, "Printed and PDF"), (PRINT, "Printed only"), (PDF, "PDF only")], default=BOTH)
    campaign = models.ForeignKey(Campaign, null=True, blank=True, on_delete=models.SET_NULL, related_name="discounts",
                                 help_text="A paid order with this code counts for this campaign when nothing else says where it came from.")
    starts = models.DateField(null=True, blank=True)
    ends = models.DateField(null=True, blank=True, help_text="The last day it works.")
    most_uses = models.PositiveIntegerField("Most uses", null=True, blank=True, help_text="Empty: no limit.")
    used = models.PositiveIntegerField(default=0, editable=False)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.code

    def clean(self):
        from django.core.exceptions import ValidationError

        if (self.percent is None) == (self.pence is None):
            raise ValidationError("Give either a percent or an amount off, not both.")

    @property
    def said(self):
        return f"{self.percent}% off" if self.percent is not None else f"£{self.pence / 100:.2f} off"

    def off(self, full):
        """Pence off a price of `full`. What is left is never under 50p, the least Stripe takes."""
        cut = round(full * self.percent / 100) if self.percent is not None else self.pence
        return max(0, min(cut, full - 50))
