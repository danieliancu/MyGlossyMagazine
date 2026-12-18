from django.db import migrations, models


def find_jobs(apps, schema_editor):
    """The requests made before the job was recorded: one job runs at a time for a magazine, so its hours tell which one it was."""
    cost, job = apps.get_model("access", "AICost"), apps.get_model("jobs", "Job")
    for j in job.objects.filter(kind="build", issue__isnull=False, finished_at__isnull=False):
        cost.objects.filter(issue_id=j.issue_id, job=None, created_at__range=(j.created_at, j.finished_at)).update(job=j)


class Migration(migrations.Migration):
    dependencies = [
        ("access", "0002_alter_aicost_options_alter_ratehit_options"),
        ("jobs", "0001_initial"),
    ]

    operations = [
        migrations.AddField("aicost", "job", models.ForeignKey(
            null=True, blank=True, on_delete=models.deletion.SET_NULL, related_name="ai_costs", to="jobs.job")),
        migrations.RunPython(find_jobs, migrations.RunPython.noop),
    ]
