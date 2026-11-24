from django.core.validators import MinValueValidator
from django.db import migrations, models


def copy_protocols_to_profiles(apps, schema_editor):
    settings_record = (
        apps.get_model("api", "GatewaySettings").objects.using(schema_editor.connection.alias)
        .filter(pk=1).first()
    )
    if settings_record is not None:
        apps.get_model("api", "DeviceProfile").objects.using(
            schema_editor.connection.alias,
        ).update(
            input_protocol=settings_record.input_protocol,
            output_protocol=settings_record.output_protocol,
        )


class Migration(migrations.Migration):
    dependencies = [("api", "0006_fieldmapping_segment_type")]

    operations = [
        migrations.AddField(
            model_name="deviceprofile",
            name="input_protocol",
            field=models.CharField(
                choices=[("udp", "UDP"), ("webhook", "HTTP webhook")],
                default="udp",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="deviceprofile",
            name="output_protocol",
            field=models.CharField(
                choices=[("mqtt", "MQTT")], default="mqtt", max_length=16,
            ),
        ),
        migrations.RunPython(copy_protocols_to_profiles, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="fieldmapping",
            name="byte_length",
            field=models.PositiveSmallIntegerField(validators=[MinValueValidator(1)]),
        ),
    ]
