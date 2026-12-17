import uuid

from django.db import models


class Job(models.Model):
    QUEUED, RUNNING, DONE, FAILED, CANCELLED = "queued", "running", "done", "failed", "cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=20)
    issue = models.ForeignKey("magazines.Issue", null=True, blank=True, on_delete=models.CASCADE, related_name="jobs")
    params = models.JSONField(default=dict)
    status = models.CharField(max_length=12, default=QUEUED, db_index=True)
    stage = models.CharField(max_length=80, blank=True)
    message = models.CharField(max_length=400, blank=True)
    progress = models.FloatField(default=0)
    error = models.TextField(blank=True)
    result = models.JSONField(default=dict)
    attempts = models.PositiveSmallIntegerField(default=0)
    cancel_requested = models.BooleanField(default=False)
    heartbeat = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def active(self):
        return self.status in (self.QUEUED, self.RUNNING)

    @property
    def percent(self):
        return round(self.progress * 100)
