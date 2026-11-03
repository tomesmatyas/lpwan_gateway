import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="DeviceProfile",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=120, unique=True)),
                ("description", models.TextField(blank=True)),
            ],
            options={"ordering": ["name"]},
        ),
        migrations.CreateModel(
            name="Device",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("device_id", models.CharField(max_length=120, unique=True)),
                ("mac_address", models.CharField(blank=True, max_length=32)),
                ("name", models.CharField(max_length=120)),
                (
                    "profile",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="devices",
                        to="api.deviceprofile",
                    ),
                ),
            ],
            options={"ordering": ["name"]},
        ),
        migrations.CreateModel(
            name="FieldMapping",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("field_name", models.CharField(max_length=120)),
                ("start_byte", models.PositiveIntegerField(help_text="Zero-based byte offset")),
                ("byte_length", models.PositiveSmallIntegerField()),
                (
                    "data_type",
                    models.CharField(
                        choices=[("signed_int", "Signed integer"), ("unsigned_int", "Unsigned integer")],
                        max_length=16,
                    ),
                ),
                ("multiplier", models.DecimalField(decimal_places=6, default=1, max_digits=12)),
                (
                    "profile",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="field_mappings",
                        to="api.deviceprofile",
                    ),
                ),
            ],
            options={"ordering": ["profile", "start_byte"]},
        ),
        migrations.AddConstraint(
            model_name="fieldmapping",
            constraint=models.UniqueConstraint(
                fields=("profile", "field_name"),
                name="unique_field_name_per_profile",
            ),
        ),
    ]