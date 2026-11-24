from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0004_validate_mapping_and_mqtt_port"),
    ]

    operations = [
        migrations.AddField(
            model_name="packetlog",
            name="input_protocol",
            field=models.CharField(
                choices=[("udp", "UDP"), ("webhook", "HTTP webhook")],
                db_index=True,
                default="webhook",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="packetlog",
            name="source_address",
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.CreateModel(
            name="GatewaySettings",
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
                (
                    "input_protocol",
                    models.CharField(
                        choices=[("udp", "UDP"), ("webhook", "HTTP webhook")],
                        default="udp",
                        max_length=16,
                    ),
                ),
                (
                    "output_protocol",
                    models.CharField(
                        choices=[("mqtt", "MQTT")],
                        default="mqtt",
                        max_length=16,
                    ),
                ),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
        ),
        migrations.CreateModel(
            name="PacketEvent",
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
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("stage", models.CharField(max_length=32)),
                (
                    "level",
                    models.CharField(
                        choices=[
                            ("info", "Informace"),
                            ("warning", "Varování"),
                            ("error", "Chyba"),
                        ],
                        default="info",
                        max_length=16,
                    ),
                ),
                ("message", models.TextField()),
                (
                    "packet",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="events",
                        to="api.packetlog",
                    ),
                ),
            ],
            options={"ordering": ["created_at", "pk"]},
        ),
    ]
