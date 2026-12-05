from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0008_profile_mqtt_output"),
    ]

    operations = [
        migrations.DeleteModel(name="GatewaySettings"),
    ]
