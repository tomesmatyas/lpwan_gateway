from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0005_gateway_pipeline_and_packet_events"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="fieldmapping",
            name="unique_field_name_per_profile",
        ),
        migrations.AddField(
            model_name="fieldmapping",
            name="segment_type",
            field=models.CharField(
                choices=[
                    ("device_id", "ID zařízení"),
                    ("value", "Měřená hodnota"),
                    ("ignore", "Ignorovat / rezervováno"),
                ],
                default="value",
                max_length=16,
            ),
        ),
        migrations.AlterField(
            model_name="fieldmapping",
            name="field_name",
            field=models.CharField(blank=True, max_length=120),
        ),
        migrations.AddConstraint(
            model_name="fieldmapping",
            constraint=models.UniqueConstraint(
                condition=models.Q(("segment_type", "value")),
                fields=("profile", "field_name"),
                name="unique_field_name_per_profile",
            ),
        ),
        migrations.AddConstraint(
            model_name="fieldmapping",
            constraint=models.UniqueConstraint(
                condition=models.Q(("segment_type", "device_id")),
                fields=("profile",),
                name="unique_device_id_segment_per_profile",
            ),
        ),
    ]
