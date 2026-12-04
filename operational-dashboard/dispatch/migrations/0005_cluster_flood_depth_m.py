from django.core.validators import MinValueValidator
from django.db import migrations, models


def clear_unvalidated_depth_values(apps, schema_editor):
    # Previous demo seeds used random values that were never model predictions.
    # Clear them during the transition to a measured metre-valued field.
    Cluster = apps.get_model("dispatch", "Cluster")
    Cluster.objects.all().update(flood_depth_m=None)


class Migration(migrations.Migration):
    dependencies = [("dispatch", "0004_dispatchrun_configuration_snapshot")]

    operations = [
        migrations.RenameField("cluster", "flood_depth_proxy", "flood_depth_m"),
        migrations.AlterField(
            model_name="cluster", name="flood_depth_m",
            field=models.FloatField(
                blank=True, default=None, null=True,
                validators=[MinValueValidator(0.0)],
            ),
        ),
        migrations.RunPython(clear_unvalidated_depth_values, migrations.RunPython.noop),
    ]
