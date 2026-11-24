import django.db.models.deletion
from django.db import migrations, models


def copy_mqtt_to_profiles(apps, schema_editor):
    alias = schema_editor.connection.alias
    outputs = apps.get_model("api", "MQTTOutput").objects.using(alias)
    profiles = apps.get_model("api", "DeviceProfile").objects.using(alias)
    source = outputs.filter(enabled=True).order_by("-updated_at", "-pk").first()
    if source is None:
        source = outputs.order_by("-updated_at", "-pk").first()
    fields = (
        "enabled", "broker_host", "broker_port", "topic", "qos",
        "username", "password", "use_tls",
    )
    if source is not None:
        config = {field: getattr(source, field) for field in fields}
        for profile in profiles.iterator():
            outputs.create(profile_id=profile.pk, **config)
    outputs.filter(profile__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [("api", "0007_profile_protocols")]

    operations = [
        migrations.AddField(
            model_name="mqttoutput",
            name="profile",
            field=models.OneToOneField(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="mqtt_output",
                to="api.deviceprofile",
            ),
        ),
        migrations.RunPython(copy_mqtt_to_profiles, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="mqttoutput",
            name="profile",
            field=models.OneToOneField(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="mqtt_output",
                to="api.deviceprofile",
            ),
        ),
    ]
