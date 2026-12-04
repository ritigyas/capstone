from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("dispatch", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="dispatchrun",
            name="routing_mode",
            field=models.CharField(
                choices=[("flood_pruned", "Flood-pruned graph"), ("unpruned", "Unpruned baseline")],
                default="flood_pruned",
                max_length=24,
            ),
        ),
        migrations.AddField(
            model_name="dispatchrun",
            name="cluster_assignment_diagnostics",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
