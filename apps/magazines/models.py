import re
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models


TITLE_LENGTH = 16      # characters: what still stands large on a cover


class Issue(models.Model):
    """One magazine, from a folder in data/input or from uploaded photographs.

    Three things are kept apart: the analyses of the photographs, what the user decided (`edits`), and the template.
    The pages (Unit) follow from them and can be composed again at any time.
    """
    PREVIEW, CHECKOUT, UNLOCKED = "preview", "checkout_pending", "unlocked"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    origin = models.CharField(max_length=6, default="folder")
    source = models.CharField(max_length=20, default="browser")   # where uploaded photographs came from, see config/sources.json
    came_from = models.JSONField(default=dict, blank=True)          # {source, medium, campaign, clicks, shared}: for us; only what is in shared may be told outside (apps/marketing)
    opened_at = models.DateTimeField(null=True, blank=True)          # the first time its owner's browser showed it, at its cover
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="magazines")
    owner_token = models.CharField(max_length=64, blank=True, db_index=True)
    folder = models.CharField(max_length=200, default="", db_index=True)
    hidden = models.BooleanField(default=False)              # taken off the first page; its folder and photographs stay
    signature = models.CharField(max_length=64, blank=True)   # state of the folder when it was last composed
    problem = models.CharField(max_length=300, blank=True)    # why there is no magazine yet
    title = models.CharField(max_length=60, default="My magazine")
    page_count = models.PositiveSmallIntegerField(default=12)
    style_id = models.CharField(max_length=60, default="starter_classic")   # the design and its style pack share an id: a collection's own, or a starter
    look = models.CharField(max_length=40, blank=True, default="")    # Wedding, Sports...: the collection, editorial_templates/looks/<look>/
    product = models.CharField(max_length=20, default="standard")
    access = models.CharField(max_length=20, default=PREVIEW)
    unlocked_product = models.CharField(max_length=20, blank=True)
    selection = models.JSONField(null=True, blank=True)      # photo ids chosen by the user; None: all of them
    edits = models.JSONField(default=dict)                   # see apps/magazines/state.py
    language = models.CharField(max_length=8, default="en")  # of everything printed, see config/languages.json
    story = models.BooleanField(default=False)               # the user asked for generated words
    copy = models.JSONField(default=dict)                    # generated words by place, see apps/magazines/story.py
    brief = models.JSONField(default=dict)                   # what the user told us, see apps/magazines/brief.py
    voice = models.CharField(max_length=12, default="editorial")         # the tone of the story: editorial or warm (playful, from before, is written as editorial)
    writing_failures = models.JSONField(default=list, blank=True)       # texts we could not write or fit: for the admin only
    newsroom = models.JSONField(default=dict, blank=True)    # the Editor-in-Chief's plan and the desk's notes, see apps/newsroom
    cover = models.CharField(max_length=36, blank=True)      # id of the photograph the user wants on the cover
    bleed_mm = models.FloatField(default=3)
    notes = models.JSONField(default=list)
    left_out = models.JSONField(default=list, blank=True)     # ids of the photos the arranging left out, shown with its note
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    share = models.CharField(max_length=40, blank=True, default="", db_index=True)   # the link to leaf through it, see apps/magazines/sharing.py
    # How long it is kept, see apps/library/expiry.py
    seen_at = models.DateTimeField(null=True, blank=True)     # without an account: last used; None: made before this was counted
    warned_at = models.DateTimeField(null=True, blank=True)   # with an account: when the email about its deletion was sent

    # large, and never shown in a list of magazines or of what belongs to them
    LARGE = ("selection", "edits", "copy", "brief", "writing_failures", "newsroom", "notes", "left_out")

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return self.title

    @property
    def deletes_on(self):
        """When a magazine whose owner was warned is deleted. None: not announced, or changed since."""
        if not (settings.EMAIL_READY and self.owner_id and self.access != self.UNLOCKED and self.warned_at and self.warned_at > self.updated_at):
            return None
        return max(self.updated_at + timedelta(days=settings.ACCOUNT_PROJECT_MONTHS * 30.5),
                   self.warned_at + timedelta(days=settings.DELETE_WARNING_DAYS))


class Unit(models.Model):
    """A page or a two-page spread. `content` is what was chosen, `instance` the resolved geometry."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    issue = models.ForeignKey(Issue, on_delete=models.CASCADE, related_name="units")
    first_page = models.PositiveSmallIntegerField()
    span = models.PositiveSmallIntegerField(default=1)
    content = models.JSONField()
    instance = models.JSONField()

    class Meta:
        ordering = ["first_page"]

    def __str__(self):
        return f"{self.issue}, {'page' if self.span == 1 else 'pages'} {self.label}"

    @property
    def last_page(self):
        return self.first_page + self.span - 1

    @property
    def label(self):
        return str(self.first_page) if self.span == 1 else f"{self.first_page}–{self.last_page}"


class Revision(models.Model):
    issue = models.ForeignKey(Issue, on_delete=models.CASCADE, related_name="revisions")
    number = models.PositiveIntegerField()
    label = models.CharField(max_length=160)
    data = models.JSONField()
    undo_to = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-number"]
        constraints = [models.UniqueConstraint(fields=["issue", "number"], name="unique_revision")]

    def __str__(self):
        return f"{self.issue}, version {self.number}"


class Export(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    issue = models.ForeignKey(Issue, on_delete=models.CASCADE, related_name="exports")
    revision = models.PositiveIntegerField()
    filename = models.CharField(max_length=200)
    report = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.download_name

    @property
    def download_name(self):
        """Without the id of the job, which only keeps the files apart here."""
        return re.sub(r"-[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}(?=\.pdf$)", "", self.filename)


class AdmittedPhoto(models.Model):
    """Every distinct photograph this magazine has ever used. Removing one and adding another does not free a place."""
    issue = models.ForeignKey(Issue, on_delete=models.CASCADE, related_name="admitted")
    sha256 = models.CharField(max_length=64)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["issue", "sha256"], name="admitted_once")]


class MissedSearch(models.Model):
    """Words somebody searched for and nothing answered: what to add to config/meanings.json. Not who it was."""
    text = models.CharField("searched for", max_length=60, unique=True)
    count = models.PositiveIntegerField("times", default=0)
    first_at = models.DateTimeField("first time", auto_now_add=True)
    last_at = models.DateTimeField("last time", auto_now=True)

    class Meta:
        ordering = ["-count", "-last_at"]
        verbose_name, verbose_name_plural = "search without an answer", "searches without an answer"

    def __str__(self):
        return self.text


class Country(models.Model):
    """Every country, from config/countries.json. A printed magazine can be ordered where `prints` is ticked; the PDF everywhere."""
    code = models.CharField(max_length=2, primary_key=True)
    name = models.CharField("country", max_length=60)
    prints = models.BooleanField("printing available", default=False)

    class Meta:
        ordering = ["-prints", "name"]
        verbose_name, verbose_name_plural = "country for print", "countries for print"

    def __str__(self):
        return self.name
