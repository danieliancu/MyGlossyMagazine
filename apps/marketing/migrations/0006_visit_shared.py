from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("marketing", "0005_search_engines")]
    operations = [
        migrations.AddField("visit", "analytics", models.PositiveIntegerField(default=0)),
        migrations.AddField("visit", "marketing", models.PositiveIntegerField(default=0)),
    ]
