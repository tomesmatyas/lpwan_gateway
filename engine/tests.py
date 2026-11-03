from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from api.models import Device, DeviceProfile, FieldMapping, MQTTOutput, PacketLog
from engine.parser import parse_payload


class PayloadParserTests(TestCase):
    def setUp(self):
        self.profile = DeviceProfile.objects.create(name="Test profile")

    def test_decodes_unsigned_and_signed_fields_with_multiplier(self):
        FieldMapping.objects.create(
            profile=self.profile,
            field_name="temperature",
            start_byte=0,
            byte_length=2,
            data_type=FieldMapping.DataType.SIGNED_INT,
            multiplier="0.1",
        )
        FieldMapping.objects.create(
            profile=self.profile,
            field_name="humidity",
            start_byte=2,
            byte_length=1,
            data_type=FieldMapping.DataType.UNSIGNED_INT,
            multiplier="1",
        )

        self.assertEqual(
            parse_payload("ff9c64", self.profile.pk),
            {"temperature": -10, "humidity": 100},
        )

    def test_rejects_mapping_past_payload_end(self):
        FieldMapping.objects.create(
            profile=self.profile,
            field_name="temperature",
            start_byte=1,
            byte_length=2,
            data_type=FieldMapping.DataType.UNSIGNED_INT,
        )

        with self.assertRaisesMessage(ValueError, "přesahuje délku"):
            parse_payload("01", self.profile.pk)


class WebhookProcessingTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.profile = DeviceProfile.objects.create(name="Webhook profile")
        self.device = Device.objects.create(
            device_id="sensor-001",
            name="Sensor",
            profile=self.profile,
        )
        FieldMapping.objects.create(
            profile=self.profile,
            field_name="value",
            start_byte=0,
            byte_length=1,
            data_type=FieldMapping.DataType.UNSIGNED_INT,
        )

    def post_packet(self, device_id="sensor-001", payload_hex="2a"):
        return self.client.post(
            "/api/webhook/",
            {"device_id": device_id, "payload_hex": payload_hex},
            format="json",
        )

    def test_parses_known_device_and_logs_packet(self):
        response = self.post_packet()

        packet = PacketLog.objects.get(pk=response.data["packet_id"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(packet.status, PacketLog.Status.PARSED)
        self.assertEqual(packet.parsed_payload, {"value": 42})

    def test_publishes_to_enabled_mqtt_output(self):
        MQTTOutput.objects.create(
            enabled=True,
            broker_host="broker.example.test",
            topic="sensors/readings",
        )

        with patch("engine.processing.publish_packet") as publish:
            response = self.post_packet()

        packet = PacketLog.objects.get(pk=response.data["packet_id"])
        self.assertEqual(packet.status, PacketLog.Status.PROCESSED)
        publish.assert_called_once()

    def test_invalid_hex_payload_is_retained_as_error(self):
        response = self.post_packet(payload_hex="not-hex")

        packet = PacketLog.objects.get(pk=response.data["packet_id"])
        self.assertEqual(packet.status, PacketLog.Status.ERROR)
        self.assertIn("hexadecimální", packet.error_message)

    def test_unknown_device_is_retained_for_setup(self):
        response = self.post_packet(device_id="unknown")

        packet = PacketLog.objects.get(pk=response.data["packet_id"])
        self.assertEqual(packet.status, PacketLog.Status.RECEIVED)
        self.assertIn("zaregistrováno", packet.error_message)


class DashboardConfigurationTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(
            username="operator",
            password="test-password",
            is_staff=True,
        )
        self.client = APIClient()
        self.client.force_login(user)

    def test_staff_can_configure_device_to_mqtt_flow(self):
        for path in ("/devices/", "/parsing/", "/outputs/"):
            self.assertEqual(self.client.get(path).status_code, 200)

        self.client.post(
            "/parsing/",
            {"name": "Environment sensor", "description": "Sensor profile"},
        )
        profile = DeviceProfile.objects.get(name="Environment sensor")
        self.client.post(
            "/devices/",
            {
                "name": "Room sensor",
                "device_id": "room-001",
                "mac_address": "",
                "profile": profile.pk,
            },
        )
        self.client.post(
            f"/parsing/profiles/{profile.pk}/",
            {
                "field_name": "temperature",
                "start_byte": 0,
                "byte_length": 1,
                "data_type": FieldMapping.DataType.UNSIGNED_INT,
                "multiplier": "0.1",
            },
        )
        self.client.post(
            "/outputs/",
            {
                "enabled": "on",
                "broker_host": "broker.example.test",
                "broker_port": 1883,
                "topic": "sensors/temperature",
                "qos": 1,
            },
        )

        with patch("engine.processing.publish_packet") as publish:
            response = self.client.post(
                "/api/webhook/",
                {"device_id": "room-001", "payload_hex": "fa"},
                format="json",
            )

        packet = PacketLog.objects.get(pk=response.data["packet_id"])
        self.assertEqual(packet.status, PacketLog.Status.PROCESSED)
        self.assertEqual(packet.parsed_payload, {"temperature": 25})
        publish.assert_called_once()
