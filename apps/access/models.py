import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class AICost(models.Model):
    """One paid request. The estimate is reserved before the request is sent, the real cost replaces it afterwards."""
    PHOTO, TEXT = "photo", "text"
    RESERVED, SETTLED, RELEASED, UNCERTAIN = "reserved", "settled", "released", "uncertain"

    issue = models.ForeignKey("magazines.Issue", null=True, on_delete=models.SET_NULL, related_name="ai_costs")
    job = models.ForeignKey("jobs.Job", null=True, blank=True, on_delete=models.SET_NULL, related_name="ai_costs")     # none: words rewritten one at a time
    purpose = models.CharField(max_length=8)
    role = models.CharField(max_length=40, blank=True, default="")     # who in the newsroom spent it, or "Owner" when the customer asked
    campaign = models.CharField(max_length=80, blank=True, default="")      # of the magazine, kept when a guest's magazine is deleted
    magazine = models.CharField(max_length=36, blank=True, default="", db_index=True)    # its id and collection, once it was deleted:
    look = models.CharField(max_length=40, blank=True, default="")                       # what a magazine costs is still told in admin
    paid = models.BooleanField(default=False)          # for an unlocked magazine: outside the free budget
    state = models.CharField(max_length=10, default=RESERVED)
    micro_usd = models.PositiveBigIntegerField()       # what counts towards the ceiling now
    model = models.CharField(max_length=100)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name, verbose_name_plural = "AI cost", "AI costs"

    def __str__(self):
        return {self.PHOTO: "Looking at a photo", self.TEXT: "Writing"}.get(self.purpose, self.purpose)


class BudgetLock(models.Model):
    """A single row that serialises reservations on databases with row locks."""


class RateHit(models.Model):
    """How many costly requests one visitor (a hash of their address) made in one hour."""
    key = models.CharField(max_length=100)
    window = models.BigIntegerField()
    count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["key", "window"], name="one_row_per_window")]
        verbose_name, verbose_name_plural = "request limit", "request limits"


class Payment(models.Model):
    """One checkout: through Stripe, or simulated while no payment service is connected. Only apps/orders/payments.py says it is paid."""
    PENDING, PAID, CANCELLED, EXPIRED, REFUNDED = "pending", "paid", "cancelled", "expired", "refunded"
    PDF, PRINT = "pdf", "print"

    # What was sold stays when the magazine or the account is deleted: the law asks for records of sales.
    issue = models.ForeignKey("magazines.Issue", null=True, on_delete=models.SET_NULL, related_name="payments")
    title = models.CharField(max_length=60, blank=True, default="")       # of the magazine, for when it is gone; emptied with the account
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    product = models.CharField(max_length=20)
    format = models.CharField(max_length=5, choices=[(PDF, "PDF"), (PRINT, "Printed, with the PDF")], default=PDF)
    country = models.CharField(max_length=2, blank=True, default="")      # where it is delivered or, for a PDF, what the buyer chose
    amount_pence = models.PositiveIntegerField(null=True)
    state = models.CharField(max_length=10, default=PENDING)
    simulated = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    currency = models.CharField(max_length=3, default="gbp")
    session_id = models.CharField("Stripe checkout", max_length=120, blank=True, default="", db_index=True)
    intent_id = models.CharField("Stripe payment", max_length=120, blank=True, default="", db_index=True)
    session_until = models.DateTimeField(null=True, blank=True)          # after it Stripe takes no money for this checkout
    paid_at = models.DateTimeField(null=True, blank=True)
    fee_pence = models.PositiveIntegerField("Stripe fee, in pence", null=True, blank=True)
    came_from = models.JSONField(default=dict, blank=True)          # of the magazine when it was paid: kept if the magazine is deleted
    discount_code = models.CharField(max_length=30, blank=True, default="")
    discount_pence = models.PositiveIntegerField(default=0)              # taken off amount_pence already
    refunded_pence = models.PositiveIntegerField(default=0)
    disputed = models.BooleanField(default=False)                        # the customer asked their bank for the money back
    note = models.CharField(max_length=300, blank=True, default="")      # what does not add up

    @property
    def printed(self):
        return self.format == self.PRINT

    @property
    def total(self):
        return f"£{(self.amount_pence or 0) / 100:.2f}"

    @property
    def discount_said(self):
        return f"£{self.discount_pence / 100:.2f}"

    @property
    def about(self):
        return self.issue.title if self.issue else self.title


class Profile(models.Model):
    """What an account holds besides the email address and the password. One signs in with the email address: the username is
    only how the site calls its owner, and nobody else sees it, so two people may have the same."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, primary_key=True, on_delete=models.CASCADE, related_name="profile")
    username = models.CharField(max_length=30, blank=True, default="")
    country = models.CharField(max_length=2, blank=True, default="")
    email_confirmed_at = models.DateTimeField(null=True, blank=True)        # the link in the email was opened
    confirm_again_at = models.DateTimeField(null=True, blank=True, editable=False)        # that email did not go out: when it is tried again
    news = models.BooleanField("emails about magazines left unbought", default=False)     # asked for, never assumed
    followups = models.BooleanField("one email after a printed copy should have arrived", default=True)     # a customer's; a link in it stops them


def country_of(user):
    return Profile.objects.filter(user=user).values_list("country", flat=True).first() or ""


def person_of(user):
    return (user.email or user.username).split("@")[0][:30]


def name_of(user):
    """Without a username of their own: what stands before the @."""
    chosen = Profile.objects.filter(user=user).values_list("username", flat=True).first()
    return chosen or person_of(user)


def rename(user, name):
    """Keeps a username, or raises ValidationError."""
    name = " ".join(name.split())
    if not re.fullmatch(r"[\w .'’-]{2,30}", name) or not re.search(r"\w", name):
        raise ValidationError("A username has 2 to 30 letters, numbers, spaces, dots or dashes.")
    Profile.objects.update_or_create(user=user, defaults={"username": name})


def remember_country(user, code):
    Profile.objects.update_or_create(user=user, defaults={"country": code})


class Reminder(models.Model):
    """The one email about a magazine made and not ordered, for an account that asked for it."""
    issue = models.OneToOneField("magazines.Issue", on_delete=models.CASCADE, related_name="reminder")
    sent_at = models.DateTimeField(auto_now_add=True)
