from django.db import models


class PhotoAnalysis(models.Model):
    """What the AI saw in one photograph, once. Kept apart from templates and from the state of the magazine.

    The unique row is written before the request is sent: whoever creates it makes the request, nobody else does.
    """
    RUNNING, DONE, FAILED = "running", "done", "failed"

    issue = models.ForeignKey("magazines.Issue", on_delete=models.CASCADE, related_name="analyses")
    sha256 = models.CharField(max_length=64)
    model = models.CharField(max_length=100)
    version = models.PositiveSmallIntegerField()          # of the prompt and the answer format
    state = models.CharField(max_length=10, default=RUNNING)
    attempts = models.PositiveSmallIntegerField(default=1)
    data = models.JSONField(default=dict)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["issue", "sha256", "model", "version"], name="one_analysis_per_photo")]
        verbose_name_plural = "photo analyses"

    def __str__(self):
        return (self.data or {}).get("subject") or f"Photo analysis, {self.state}"
