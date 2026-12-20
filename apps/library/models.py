import uuid

from django.db import models


class Photo(models.Model):
    """One original: a file in a folder of the import root, or an uploaded one. Originals are only ever read."""
    FOLDER, UPLOAD = "folder", "upload"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    origin = models.CharField(max_length=6, default=FOLDER)
    rel_path = models.CharField(max_length=700, unique=True)     # uploads: <magazine id>/<photo id>.<ext>
    folder = models.CharField(max_length=700, blank=True, db_index=True)
    original_name = models.CharField(max_length=200, blank=True)
    sha256 = models.CharField(max_length=64, db_index=True, blank=True)
    file_size = models.BigIntegerField(default=0)
    file_mtime = models.FloatField(default=0)

    # The browser sends large photographs smaller first, so that the magazine can be made, and the originals afterwards.
    shrunk = models.BooleanField(default=False)
    original_path = models.CharField(max_length=700, blank=True, default="")     # once it has arrived: below UPLOAD_ROOT, for print only
    original_size = models.BigIntegerField(default=0)

    # Pixel size after EXIF orientation has been applied.
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    captured_at = models.DateTimeField(null=True, blank=True)  # EXIF only, camera local time
    sharpness = models.FloatField(default=0)
    contrast = models.FloatField(default=0)
    dhash = models.CharField(max_length=16, blank=True)     # looks of the picture, to find near duplicates
    focus_x = models.FloatField(default=0.5)
    focus_y = models.FloatField(default=0.45)

    caption = models.TextField(blank=True)   # the user's words: from captions.json, or written when it was uploaded
    error = models.CharField(max_length=300, blank=True)
    missing = models.BooleanField(default=False)

    class Meta:
        ordering = ["folder", "rel_path"]

    def __str__(self):
        return self.rel_path

    @property
    def waits(self):
        """Its original is still on its way."""
        return self.shrunk and not self.original_path

    @property
    def name(self):
        return self.original_name or self.rel_path.rsplit("/", 1)[-1]
