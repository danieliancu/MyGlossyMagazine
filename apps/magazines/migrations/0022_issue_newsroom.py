from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("magazines", "0021_no_hidden_texts")]

    operations = [
        migrations.AddField(model_name="issue", name="newsroom", field=models.JSONField(blank=True, default=dict)),
    ]
