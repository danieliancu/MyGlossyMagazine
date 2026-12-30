from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("access", "0013_aicost_role")]

    operations = [
        migrations.AddField("aicost", "magazine", models.CharField(blank=True, db_index=True, default="", max_length=36)),
        migrations.AddField("aicost", "look", models.CharField(blank=True, default="", max_length=40)),
    ]
