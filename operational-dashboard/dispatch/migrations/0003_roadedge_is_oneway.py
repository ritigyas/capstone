from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dispatch", "0002_dispatchrun_routing_diagnostics")]

    operations = [
        migrations.AddField(
            model_name="roadedge",
            name="is_oneway",
            field=models.BooleanField(default=False),
        ),
    ]
