from django.db import migrations, models


def requeue(apps, schema_editor):
    """Of several jobs running for one magazine, the one that started first goes on; the others wait their turn."""
    Job, seen = apps.get_model("jobs", "Job"), set()
    for job in Job.objects.filter(status="running", issue__isnull=False).order_by("created_at"):
        if job.issue_id in seen:
            Job.objects.filter(pk=job.pk).update(status="queued")
        seen.add(job.issue_id)


class Migration(migrations.Migration):
    atomic = False          # PostgreSQL does not build an index on rows changed in the same transaction

    dependencies = [("jobs", "0001_initial"), ("magazines", "0001_initial")]

    operations = [
        migrations.RunPython(requeue, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="job",
            constraint=models.UniqueConstraint(condition=models.Q(("status", "running")), fields=("issue",), name="one_running_job_per_issue"),
        ),
    ]
