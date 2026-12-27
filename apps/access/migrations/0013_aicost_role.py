from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("access", "0012_profile_followups")]

    operations = [
        migrations.AddField(model_name="aicost", name="role",
                            field=models.CharField(blank=True, default="", max_length=40)),
    ]
