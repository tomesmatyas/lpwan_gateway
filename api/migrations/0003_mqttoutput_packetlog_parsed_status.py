from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0002_packetlog"),
    ]

    operations = [
        migrations.AlterField(
            model_name="packetlog",
            name="status",
            field=models.CharField(
                choices=[
                    ("received", "Přijato"),
                    ("parsed", "Parsováno"),
                    ("processed", "Zpracováno"),
                    ("error", "Chyba"),
                ],
                db_index=True,
                default="received",
                max_length=16,
            ),
        ),
        migrations.CreateModel(
            name="MQTTOutput",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("enabled", models.BooleanField(default=False)),
                ("broker_host", models.CharField(blank=True, max_length=255)),
                ("broker_port", models.PositiveSmallIntegerField(default=1883)),
                ("topic", models.CharField(default="lpwan/packets", max_length=255)),
                ("qos", models.PositiveSmallIntegerField(default=0)),
                ("username", models.CharField(blank=True, max_length=120)),
                ("password", models.CharField(blank=True, max_length=255)),
                ("use_tls", models.BooleanField(default=False)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
        ),
        migrations.AddConstraint(
            model_name="mqttoutput",
            constraint=models.CheckConstraint(
                condition=models.Q(("qos__lte", 2)),
                name="mqtt_output_qos_at_most_2",
            ),
        ),
    ]
