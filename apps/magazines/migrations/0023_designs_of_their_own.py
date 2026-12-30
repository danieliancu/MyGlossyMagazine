"""The two families of designs are gone: a collection with pages of its own is its own design, and the others begin from a
starter. The magazines made before were deleted; what is left without pages is given its starter."""
from django.db import migrations, models

NAMES = {"editorial_classic": "starter_classic", "modern_visual": "starter_modern"}


def rename(apps, schema_editor):
    Issue = apps.get_model("magazines", "Issue")
    for old, new in NAMES.items():
        Issue.objects.filter(style_id=old).update(style_id=new)


class Migration(migrations.Migration):
    dependencies = [("magazines", "0022_issue_newsroom")]

    operations = [
        migrations.AlterField("issue", "style_id", models.CharField(default="starter_classic", max_length=60)),
        migrations.RunPython(rename, migrations.RunPython.noop),
    ]
