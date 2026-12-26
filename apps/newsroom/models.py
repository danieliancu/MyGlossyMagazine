"""Where the newsroom keeps its place: a checkpoint after every step of a run, so a run that is stopped takes up again
from its last step and nothing written is paid for twice. In our own tables, so it is the same on SQLite and Postgres."""
from django.db import models


class Checkpoint(models.Model):
    thread = models.CharField(max_length=80, db_index=True)       # one run: "write:<job>"
    ns = models.CharField(max_length=200, blank=True)
    checkpoint_id = models.CharField(max_length=64)
    parent_id = models.CharField(max_length=64, blank=True)
    kind = models.CharField(max_length=40)
    data = models.BinaryField()
    meta_kind = models.CharField(max_length=40)
    meta = models.BinaryField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["thread", "ns", "checkpoint_id"], name="one_checkpoint")]
        ordering = ["thread", "ns", "-checkpoint_id"]

    def __str__(self):
        return f"{self.thread} {self.checkpoint_id}"


class Write(models.Model):
    """What a step had already written when it was stopped."""
    thread = models.CharField(max_length=80, db_index=True)
    ns = models.CharField(max_length=200, blank=True)
    checkpoint_id = models.CharField(max_length=64)
    task_id = models.CharField(max_length=64)
    idx = models.IntegerField()
    channel = models.CharField(max_length=200)
    kind = models.CharField(max_length=40)
    value = models.BinaryField()
    task_path = models.CharField(max_length=400, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["thread", "ns", "checkpoint_id", "task_id", "idx"], name="one_write")]
