from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dispatch", "0003_roadedge_is_oneway")]

    operations = [
        migrations.AddField(
            model_name="dispatchrun",
            name="configuration_snapshot",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
