import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0003_mqttoutput_packetlog_parsed_status"),
    ]

    operations = [
        migrations.AlterField(
            model_name="fieldmapping",
            name="byte_length",
            field=models.PositiveSmallIntegerField(
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(8),
                ]
            ),
        ),
        migrations.AlterField(
            model_name="mqttoutput",
            name="broker_port",
            field=models.PositiveIntegerField(
                default=1883,
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(65535),
                ],
            ),
        ),
    ]
