from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from api.models import (
    Device,
    DeviceProfile,
    FieldMapping,
    MQTTOutput,
    PacketLog,
)
from api.forms import LayoutSegmentFormSet
from engine.parser import parse_payload
from engine.udp import process_datagram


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

    def test_decodes_unsigned_field_longer_than_eight_bytes(self):
        FieldMapping.objects.create(
            profile=self.profile,
            field_name="wide_value",
            start_byte=0,
            byte_length=13,
            data_type=FieldMapping.DataType.UNSIGNED_INT,
        )

        self.assertEqual(
            parse_payload("ff" * 13, self.profile.pk),
            {"wide_value": (1 << 104) - 1},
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

    def test_webhook_payload_skips_the_device_id_segment(self):
        FieldMapping.objects.create(
            profile=self.profile,
            field_name="",
            segment_type=FieldMapping.SegmentType.DEVICE_ID,
            start_byte=0,
            byte_length=2,
            data_type=FieldMapping.DataType.UNSIGNED_INT,
        )
        FieldMapping.objects.create(
            profile=self.profile,
            field_name="temperature",
            start_byte=2,
            byte_length=1,
            data_type=FieldMapping.DataType.UNSIGNED_INT,
        )

        self.assertEqual(
            parse_payload("2a", self.profile.pk, contains_device_id=False),
            {"temperature": 42},
        )


class WebhookProcessingTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.profile = DeviceProfile.objects.create(
            name="Webhook profile",
            input_protocol=DeviceProfile.InputProtocol.WEBHOOK,
        )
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
        self.assertEqual(packet.input_protocol, PacketLog.InputProtocol.WEBHOOK)
        self.assertEqual(packet.events.count(), 4)

    def test_publishes_to_enabled_mqtt_output(self):
        MQTTOutput.objects.create(
            profile=self.profile,
            enabled=True,
            broker_host="broker.example.test",
            topic="sensors/readings",
        )

        with patch("engine.processing.publish_packet") as publish:
            response = self.post_packet()

        packet = PacketLog.objects.get(pk=response.data["packet_id"])
        self.assertEqual(packet.status, PacketLog.Status.PROCESSED)
        publish.assert_called_once()

    def test_only_uses_own_profile_output(self):
        other = DeviceProfile.objects.create(
            name="Other output profile", input_protocol="webhook",
        )
        other_output = MQTTOutput.objects.create(
            profile=other, enabled=True, broker_host="other.example.test",
            topic="other/topic", broker_port=8883, qos=2,
            username="other", password="other-test", use_tls=True,
        )
        with patch("engine.processing.publish_packet") as publish:
            response = self.post_packet()
            self.assertEqual(response.data["status"], PacketLog.Status.PARSED)
            publish.assert_not_called()
        own_output = MQTTOutput.objects.create(
            profile=self.profile, enabled=True, broker_host="own.example.test",
            topic="own/topic", qos=1,
        )
        with patch("engine.processing.publish_packet") as publish:
            response = self.post_packet()
            self.assertEqual(response.data["status"], PacketLog.Status.PROCESSED)
            self.assertEqual(publish.call_args.args[1].pk, own_output.pk)
        own_output.enabled = False
        own_output.save()
        with patch("engine.processing.publish_packet") as publish:
            response = self.post_packet()
            self.assertEqual(response.data["status"], PacketLog.Status.PARSED)
            publish.assert_not_called()
        other_output.refresh_from_db()
        self.assertTrue(other_output.enabled)

    def test_invalid_hex_payload_is_retained_as_error(self):
        response = self.post_packet(payload_hex="not-hex")

        packet = PacketLog.objects.get(pk=response.data["packet_id"])
        self.assertEqual(packet.status, PacketLog.Status.ERROR)
        self.assertIn("hexadecimální", packet.error_message)
        self.assertEqual(packet.events.last().stage, "input")

    def test_processing_errors_record_the_stage_where_they_occurred(self):
        from engine.mqtt import MQTTDeliveryError

        with patch("engine.processing.parse_payload", side_effect=ValueError("Invalid mapping")):
            response = self.post_packet()
        packet = PacketLog.objects.get(pk=response.data["packet_id"])
        self.assertEqual(packet.events.last().stage, "parsing")
        self.assertEqual(packet.status, PacketLog.Status.ERROR)

        MQTTOutput.objects.create(
            profile=self.profile, enabled=True, broker_host="broker.example.test",
        )
        with patch(
            "engine.processing.publish_packet",
            side_effect=MQTTDeliveryError("Broker unavailable"),
        ):
            response = self.post_packet()
        packet = PacketLog.objects.get(pk=response.data["packet_id"])
        self.assertEqual(packet.events.last().stage, "output")
        self.assertEqual(packet.parsed_payload, {"value": 42})
        self.assertEqual(packet.error_message, "Broker unavailable")

    def test_unknown_device_is_retained_for_setup(self):
        response = self.post_packet(device_id="unknown")

        packet = PacketLog.objects.get(pk=response.data["packet_id"])
        self.assertEqual(packet.status, PacketLog.Status.RECEIVED)
        self.assertIn("zaregistrováno", packet.error_message)

    def test_webhook_rejects_input_not_selected_in_device_profile_and_logs_it(self):
        self.profile.input_protocol = DeviceProfile.InputProtocol.UDP
        self.profile.save(update_fields=["input_protocol"])

        with patch("engine.processing.publish_packet") as publish:
            response = self.post_packet()

        packet = PacketLog.objects.get(pk=response.data["packet_id"])
        self.assertEqual(packet.status, PacketLog.Status.ERROR)
        self.assertIn("neodpovídá profilu", packet.error_message)
        self.assertTrue(packet.events.filter(level="error").exists())
        publish.assert_not_called()

    def test_udp_and_webhook_profiles_can_receive_at_the_same_time(self):
        udp_profile = DeviceProfile.objects.create(name="Parallel UDP")
        Device.objects.create(
            name="UDP device", device_id="01", profile=udp_profile,
        )
        FieldMapping.objects.create(
            profile=udp_profile, segment_type=FieldMapping.SegmentType.DEVICE_ID,
            start_byte=0, byte_length=1, data_type=FieldMapping.DataType.UNSIGNED_INT,
        )
        FieldMapping.objects.create(
            profile=udp_profile, field_name="value", start_byte=1, byte_length=1,
            data_type=FieldMapping.DataType.UNSIGNED_INT,
        )

        udp_packet = process_datagram(bytes.fromhex("012a"), ("192.0.2.10", 4242))
        response = self.post_packet()
        webhook_packet = PacketLog.objects.get(pk=response.data["packet_id"])

        self.assertEqual(udp_packet.status, PacketLog.Status.PARSED)
        self.assertEqual(webhook_packet.status, PacketLog.Status.PARSED)
        self.assertEqual(udp_packet.parsed_payload, {"value": 42})
        self.assertEqual(webhook_packet.parsed_payload, {"value": 42})


class DashboardConfigurationTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(
            username="operator",
            password="test-password",
            is_staff=True,
        )
        self.client = APIClient()
        self.client.force_login(user)

    def test_profile_page_shows_dynamic_segment_editor(self):
        profile = DeviceProfile.objects.create(name="Layout profile")

        response = self.client.get(f"/parsing/profiles/{profile.pk}/")

        self.assertContains(response, "Přidat segment")
        self.assertContains(response, "ID zařízení")
        self.assertContains(response, "empty-segment-template")

    def test_device_creation_form_is_collapsed_and_opens_on_validation_error(self):
        response = self.client.get("/devices/")
        self.assertContains(response, 'class="collapse" id="add-device-form"')
        self.assertContains(response, 'aria-expanded="false"')
        response = self.client.post("/devices/", {"name": "Incomplete device"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertContains(response, 'class="collapse show" id="add-device-form"')
        self.assertContains(response, 'aria-expanded="true"')
        self.assertContains(response, 'value="Incomplete device"')

    def test_removed_pages_redirect_and_dashboard_has_no_flow_link(self):
        for path in ("/flow/", "/outputs/"):
            self.assertRedirects(self.client.get(path), "/parsing/")
        response = self.client.get("/")
        self.assertNotContains(response, 'href="/flow/"')
        self.assertNotContains(response, "Nastavení toku dat")
        self.assertContains(response, 'href="/parsing/"')

    def test_mqtt_settings_are_independent_and_blank_password_is_preserved(self):
        first = DeviceProfile.objects.create(name="First output")
        second = DeviceProfile.objects.create(name="Second output")
        outputs = []
        for profile in (first, second):
            prefix = f"mqtt-{profile.pk}"
            data = {
                "section": "output",
                f"{prefix}-enabled": "on",
                f"{prefix}-broker_host": f"broker-{profile.pk}.example.test",
                f"{prefix}-broker_port": 8883,
                f"{prefix}-topic": f"device/{profile.pk}",
                f"{prefix}-qos": 2,
                f"{prefix}-username": f"user-{profile.pk}",
                f"{prefix}-password": f"test-secret-{profile.pk}",
                f"{prefix}-use_tls": "on",
            }
            url = f"/parsing/profiles/{profile.pk}/"
            self.assertRedirects(self.client.post(url, data), url)
            output = MQTTOutput.objects.get(profile=profile)
            outputs.append(output)
            self.assertEqual(output.broker_host, data[f"{prefix}-broker_host"])
            self.assertEqual(output.topic, data[f"{prefix}-topic"])
            self.assertEqual(output.username, data[f"{prefix}-username"])
            self.assertTrue(output.use_tls)
            self.assertEqual(output.qos, 2)
            self.assertNotContains(self.client.get(url), data[f"{prefix}-password"])
            data[f"{prefix}-password"] = ""
            self.assertRedirects(self.client.post(url, data), url)
            output.refresh_from_db()
            self.assertEqual(output.password, f"test-secret-{profile.pk}")
            data[f"{prefix}-broker_port"] = 0
            response = self.client.post(url, data)
            self.assertTrue(response.context["output_form"].errors)
        self.assertEqual(MQTTOutput.objects.filter(enabled=True).count(), 2)
        outputs[0].enabled = False
        outputs[0].save()
        outputs[1].refresh_from_db()
        self.assertTrue(outputs[1].enabled)

    def test_profile_protocols_are_saved_independently(self):
        first = DeviceProfile.objects.create(name="First")
        second = DeviceProfile.objects.create(name="Second")
        for path, profile in [
            (f"/parsing/profiles/{first.pk}/", first),
            (f"/parsing/profiles/{second.pk}/", second),
        ]:
            data = {
                "section": "protocols",
                "profile_id": profile.pk,
                f"protocol-{profile.pk}-input_protocol": "webhook",
                f"protocol-{profile.pk}-output_protocol": "mqtt",
            }
            self.assertEqual(self.client.post(path, data).status_code, 302)
            profile.refresh_from_db()
            self.assertEqual(profile.input_protocol, "webhook")
            self.assertEqual(profile.output_protocol, "mqtt")
            if profile.pk == first.pk:
                second.refresh_from_db()
                self.assertEqual(second.input_protocol, "udp")
            data[f"protocol-{profile.pk}-output_protocol"] = "unsupported"
            response = self.client.post(path, data)
            self.assertEqual(response.status_code, 200)
            profile.refresh_from_db()
            self.assertEqual(profile.output_protocol, "mqtt")
            self.assertContains(response, "unsupported")

    def test_staff_can_configure_device_to_mqtt_flow(self):
        for path in ("/devices/", "/parsing/"):
            self.assertEqual(self.client.get(path).status_code, 200)

        self.client.post(
            "/parsing/",
            {
                "name": "Environment sensor", "description": "Sensor profile",
            },
        )
        profile = DeviceProfile.objects.get(name="Environment sensor")
        self.client.post(
            f"/parsing/profiles/{profile.pk}/",
            {
                "section": "protocols",
                f"protocol-{profile.pk}-input_protocol": "webhook",
                f"protocol-{profile.pk}-output_protocol": "mqtt",
            },
        )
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
                "section": "layout",
                f"profile-{profile.pk}-TOTAL_FORMS": 2,
                f"profile-{profile.pk}-INITIAL_FORMS": 0,
                f"profile-{profile.pk}-0-field_name": "device",
                f"profile-{profile.pk}-0-segment_type": FieldMapping.SegmentType.DEVICE_ID,
                f"profile-{profile.pk}-0-byte_length": 1,
                f"profile-{profile.pk}-0-data_type": FieldMapping.DataType.UNSIGNED_INT,
                f"profile-{profile.pk}-0-multiplier": "1",
                f"profile-{profile.pk}-1-field_name": "temperature",
                f"profile-{profile.pk}-1-segment_type": FieldMapping.SegmentType.VALUE,
                f"profile-{profile.pk}-1-byte_length": 1,
                f"profile-{profile.pk}-1-data_type": FieldMapping.DataType.UNSIGNED_INT,
                f"profile-{profile.pk}-1-multiplier": "0.1",
            },
        )
        self.client.post(
            f"/parsing/profiles/{profile.pk}/",
            {
                "section": "output",
                f"mqtt-{profile.pk}-enabled": "on",
                f"mqtt-{profile.pk}-broker_host": "broker.example.test",
                f"mqtt-{profile.pk}-broker_port": 1883,
                f"mqtt-{profile.pk}-topic": "sensors/temperature",
                f"mqtt-{profile.pk}-qos": 1,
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

    def test_profile_creation_only_needs_name_and_description(self):
        response = self.client.get("/parsing/")
        self.assertContains(response, 'class="collapse" id="add-profile-form"')
        self.assertContains(response, 'aria-expanded="false"')
        self.assertNotContains(response, 'name="input_protocol"')
        self.assertNotContains(response, 'name="output_protocol"')
        response = self.client.post(
            "/parsing/", {"name": "Simple profile", "description": "Test"},
        )
        profile = DeviceProfile.objects.get(name="Simple profile")
        self.assertRedirects(response, f"/parsing/profiles/{profile.pk}/")
        self.assertEqual(profile.input_protocol, "udp")
        self.assertEqual(profile.output_protocol, "mqtt")
        response = self.client.get(f"/parsing/profiles/{profile.pk}/")
        self.assertContains(response, f'name="protocol-{profile.pk}-input_protocol"')
        self.assertContains(response, f'name="protocol-{profile.pk}-output_protocol"')

    def test_invalid_profile_creation_expands_form_and_preserves_input(self):
        response = self.client.post("/parsing/", {"description": "Unfinished profile"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertContains(response, 'class="collapse show" id="add-profile-form"')
        self.assertContains(response, 'aria-expanded="true"')
        self.assertContains(response, "Unfinished profile")

    def test_profile_cards_save_resize_and_remove_contiguous_segments(self):
        profile = DeviceProfile.objects.create(name="Card profile")
        url = f"/parsing/profiles/{profile.pk}/"
        response = self.client.get(url)
        self.assertContains(response, "segment-layout-form")
        self.assertNotContains(response, 'name="start_byte"')
        prefix = f"profile-{profile.pk}"
        post_data = {
            "section": "layout",
            f"{prefix}-TOTAL_FORMS": 3,
            f"{prefix}-INITIAL_FORMS": 0,
        }
        for index, (name, kind, length) in enumerate([
            ("Device", FieldMapping.SegmentType.DEVICE_ID, 8),
            ("Reserved", FieldMapping.SegmentType.IGNORE, 8),
            ("Reading", FieldMapping.SegmentType.VALUE, 16),
        ]):
            post_data.update({
                f"{prefix}-{index}-field_name": name,
                f"{prefix}-{index}-segment_type": kind,
                f"{prefix}-{index}-byte_length": length,
                f"{prefix}-{index}-data_type": FieldMapping.DataType.UNSIGNED_INT,
                f"{prefix}-{index}-multiplier": "1",
            })
        self.assertRedirects(self.client.post(url, post_data), url)
        mappings = list(profile.field_mappings.all())
        self.assertEqual(
            [(item.field_name, item.start_byte, item.byte_length) for item in mappings],
            [("Device", 0, 8), ("Reserved", 8, 8), ("Reading", 16, 16)],
        )
        post_data[f"{prefix}-INITIAL_FORMS"] = 3
        for index, mapping in enumerate(mappings):
            post_data[f"{prefix}-{index}-id"] = mapping.pk
        post_data[f"{prefix}-0-byte_length"] = 16
        post_data[f"{prefix}-1-DELETE"] = "on"
        self.assertRedirects(self.client.post(url, post_data), url)
        self.assertEqual(
            list(profile.field_mappings.values_list("field_name", "start_byte", "byte_length")),
            [("Device", 0, 16), ("Reading", 16, 16)],
        )
        self.assertEqual(
            parse_payload(("00" * 16) + ("00" * 15) + "2a", profile.pk),
            {"Reading": 42},
        )
        post_data[f"{prefix}-0-byte_length"] = 0
        response = self.client.post(url, post_data)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["formset"].errors)
        mappings[0].refresh_from_db()
        self.assertEqual(mappings[0].byte_length, 16)

    def test_staff_can_add_ordered_segments_from_profile_page(self):
        profile = DeviceProfile.objects.create(name="Ordered profile")
        prefix = f"profile-{profile.pk}"
        post_data = {
            "section": "layout",
            "profile_id": profile.pk,
            f"{prefix}-TOTAL_FORMS": 3,
            f"{prefix}-INITIAL_FORMS": 0,
            f"{prefix}-MIN_NUM_FORMS": 0,
            f"{prefix}-MAX_NUM_FORMS": 64,
        }
        segments = [
            {
                "segment_type": FieldMapping.SegmentType.VALUE,
                "field_name": "temperature",
                "byte_length": 2,
                "data_type": FieldMapping.DataType.UNSIGNED_INT,
                "multiplier": "0.1",
            },
            {
                "segment_type": FieldMapping.SegmentType.IGNORE,
                "field_name": "",
                "byte_length": 1,
                "data_type": FieldMapping.DataType.UNSIGNED_INT,
                "multiplier": "1",
            },
            {
                "segment_type": FieldMapping.SegmentType.DEVICE_ID,
                "field_name": "",
                "byte_length": 2,
                "data_type": FieldMapping.DataType.UNSIGNED_INT,
                "multiplier": "1",
            },
        ]
        for index, segment in enumerate(segments):
            for name, value in segment.items():
                post_data[f"{prefix}-{index}-{name}"] = value

        response = self.client.post(f"/parsing/profiles/{profile.pk}/", post_data)

        self.assertEqual(response.status_code, 302)
        mappings = list(profile.field_mappings.order_by("start_byte"))
        self.assertEqual(
            [(mapping.segment_type, mapping.start_byte, mapping.byte_length) for mapping in mappings],
            [
                (FieldMapping.SegmentType.VALUE, 0, 2),
                (FieldMapping.SegmentType.IGNORE, 2, 1),
                (FieldMapping.SegmentType.DEVICE_ID, 3, 2),
            ],
        )


class UDPInputTests(TestCase):
    def setUp(self):
        self.profile = DeviceProfile.objects.create(name="UDP profile")
        self.device = Device.objects.create(
            device_id="01020304",
            name="UDP sensor",
            profile=self.profile,
        )
        FieldMapping.objects.create(
            profile=self.profile,
            field_name="temperature",
            start_byte=0,
            byte_length=1,
            data_type=FieldMapping.DataType.UNSIGNED_INT,
            multiplier="0.5",
        )
        FieldMapping.objects.create(
            profile=self.profile,
            field_name="",
            segment_type=FieldMapping.SegmentType.DEVICE_ID,
            start_byte=1,
            byte_length=4,
            data_type=FieldMapping.DataType.UNSIGNED_INT,
        )

    def test_udp_datagram_extracts_device_id_from_configured_segment(self):
        with patch("engine.processing.publish_packet") as publish:
            packet = process_datagram(bytes.fromhex("4201020304"), ("192.0.2.10", 4242))

        packet.refresh_from_db()
        self.assertEqual(packet.source_device_id, "01020304")
        self.assertEqual(packet.payload_hex, "4201020304")
        self.assertEqual(packet.source_address, "192.0.2.10:4242")
        self.assertEqual(packet.input_protocol, PacketLog.InputProtocol.UDP)
        self.assertEqual(packet.parsed_payload, {"temperature": 33})
        self.assertEqual(packet.status, PacketLog.Status.PARSED)
        self.assertEqual(packet.events.count(), 4)
        publish.assert_not_called()

    def test_udp_packet_is_not_processed_when_another_input_is_selected(self):
        self.profile.input_protocol = DeviceProfile.InputProtocol.WEBHOOK
        self.profile.save(update_fields=["input_protocol"])

        packet = process_datagram(bytes.fromhex("4201020304"), ("192.0.2.10", 4242))

        self.assertEqual(packet.status, PacketLog.Status.ERROR)
        self.assertIn("UDP profilu", packet.error_message)

    def test_udp_packet_is_published_after_parsing(self):
        MQTTOutput.objects.create(
            profile=self.profile,
            enabled=True,
            broker_host="broker.example.test",
            topic="sensors/readings",
        )

        with patch("engine.processing.publish_packet") as publish:
            packet = process_datagram(bytes.fromhex("4201020304"), ("192.0.2.10", 4242))

        self.assertEqual(packet.status, PacketLog.Status.PROCESSED)
        self.assertEqual(packet.parsed_payload, {"temperature": 33})
        publish.assert_called_once()

    def test_short_udp_datagram_is_logged_as_error(self):
        packet = process_datagram(bytes.fromhex("010203"), ("192.0.2.10", 4242))

        self.assertEqual(packet.status, PacketLog.Status.ERROR)
        self.assertIn("kratší", packet.error_message)
        self.assertEqual(packet.events.count(), 2)
