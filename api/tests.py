import re
from unittest.mock import MagicMock, patch
from urllib.error import URLError

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase, override_settings

from .models import Device, DeviceProfile, PacketEvent, PacketLog


class ProfileProtocolMigrationTests(TransactionTestCase):
    def test_existing_profiles_inherit_old_settings_and_new_profiles_use_defaults(self):
        old_target = [("api", "0006_fieldmapping_segment_type")]
        new_target = [("api", "0007_profile_protocols")]
        executor = MigrationExecutor(connection)
        executor.migrate(old_target)
        try:
            old_apps = executor.loader.project_state(old_target).apps
            old_apps.get_model("api", "GatewaySettings").objects.create(
                pk=1, input_protocol="webhook", output_protocol="mqtt",
            )
            old_profile = old_apps.get_model("api", "DeviceProfile").objects.create(
                name="Existing profile",
            )
            executor = MigrationExecutor(connection)
            executor.migrate(new_target)
            profile_model = executor.loader.project_state(new_target).apps.get_model(
                "api", "DeviceProfile",
            )
            profile = profile_model.objects.get(pk=old_profile.pk)
            self.assertEqual(profile.input_protocol, "webhook")
            self.assertEqual(profile.output_protocol, "mqtt")
            new_profile = profile_model.objects.create(name="New profile")
            self.assertEqual(new_profile.input_protocol, "udp")
            self.assertEqual(new_profile.output_protocol, "mqtt")
        finally:
            MigrationExecutor(connection).migrate([("api", "0008_profile_mqtt_output")])


class ProfileMQTTMigrationTests(TransactionTestCase):
    def test_existing_profiles_receive_independent_copies_of_active_output(self):
        old_target = [("api", "0007_profile_protocols")]
        new_target = [("api", "0008_profile_mqtt_output")]
        executor = MigrationExecutor(connection)
        executor.migrate(old_target)
        try:
            apps = executor.loader.project_state(old_target).apps
            profiles = apps.get_model("api", "DeviceProfile")
            first = profiles.objects.create(name="First")
            second = profiles.objects.create(name="Second")
            config = {
                "enabled": True, "broker_host": "broker.example.test",
                "broker_port": 8883, "topic": "old/topic", "qos": 2,
                "username": "test-user", "password": "test-migration-secret",
                "use_tls": True,
            }
            outputs = apps.get_model("api", "MQTTOutput")
            outputs.objects.create(**config)
            outputs.objects.create(enabled=False, broker_host="disabled.example.test")
            executor = MigrationExecutor(connection)
            executor.migrate(new_target)
            outputs = executor.loader.project_state(new_target).apps.get_model("api", "MQTTOutput")
            self.assertEqual(outputs.objects.count(), 2)
            for profile in (first, second):
                output = outputs.objects.get(profile_id=profile.pk)
                for field, value in config.items():
                    self.assertEqual(getattr(output, field), value)
            first_output = outputs.objects.get(profile_id=first.pk)
            first_output.topic = "changed"
            first_output.save()
            self.assertEqual(outputs.objects.get(profile_id=second.pk).topic, "old/topic")
        finally:
            MigrationExecutor(connection).migrate(new_target)


@override_settings(SIMULATOR_URL="http://simulator:8080")
class SimulatorProxyTests(SimpleTestCase):
    @patch("api.views.urlopen")
    def test_proxy_form_submits_with_csrf_protection_enabled(self, urlopen):
        upstream = MagicMock()
        upstream.__enter__.return_value = upstream
        upstream.status = 200
        upstream.headers = {"Content-Type": "text/html; charset=utf-8"}
        upstream.read.return_value = b'<form method="post" action="/"></form>'
        urlopen.return_value = upstream
        client = Client(enforce_csrf_checks=True)

        page = client.get("/simulator/")
        token = re.search(
            r'name="csrfmiddlewaretoken" value="([^"]+)"',
            page.content.decode(),
        ).group(1)
        self.assertIn("csrftoken", client.cookies)
        response = client.post(
            "/simulator/",
            {"csrfmiddlewaretoken": token, "section_text": ["25", "26"]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertEqual(
            urlopen.call_args.args[0].data,
            b"section_text=25&section_text=26",
        )

        urlopen.reset_mock()
        response = client.post("/simulator/", {"section_text": "25"})
        self.assertEqual(response.status_code, 403)
        urlopen.assert_not_called()

    @patch("api.views.urlopen")
    def test_get_rewrites_form_action_to_proxy_route(self, urlopen):
        upstream = MagicMock()
        upstream.__enter__.return_value = upstream
        upstream.status = 200
        upstream.headers = {"Content-Type": "text/html; charset=utf-8"}
        upstream.read.return_value = b'<form method="post" action="/">'
        urlopen.return_value = upstream

        response = self.client.get("/simulator/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'action="/simulator/"')
        self.assertEqual(urlopen.call_args.args[0].full_url, "http://simulator:8080")

    @patch("api.views.urlopen")
    def test_post_forwards_packet_form_to_simulator(self, urlopen):
        upstream = MagicMock()
        upstream.__enter__.return_value = upstream
        upstream.status = 200
        upstream.headers = {"Content-Type": "text/html; charset=utf-8"}
        upstream.read.return_value = b"sent"
        urlopen.return_value = upstream

        response = self.client.post(
            "/simulator/",
            data=b"packet_hex=01+02",
            content_type="application/x-www-form-urlencoded",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(urlopen.call_args.args[0].data, b"packet_hex=01+02")

    @patch("api.views.urlopen", side_effect=URLError("connection refused"))
    def test_unavailable_simulator_returns_gateway_error(self, _urlopen):
        response = self.client.get("/simulator/")

        self.assertEqual(response.status_code, 502)
        self.assertContains(response, "LPWAN simulátor není dostupný.", status_code=502)


class PacketLogDisplayTests(TestCase):
    def test_both_pages_explain_all_states_and_show_event_only_warnings(self):
        cases = [
            ("received", "warning", "device", "Zařízení zatím není zaregistrováno."),
            ("received", "warning", "parsing", "Pro profil není nastavené parsování."),
            ("parsed", "warning", "output", "MQTT výstup není zapnutý."),
            ("error", "error", "input", "Payload musí být platný hexadecimální řetězec."),
            ("error", "error", "device", "Vstupní protokol neodpovídá profilu."),
            ("error", "error", "parsing", "Pole temperature přesahuje délku payloadu."),
            ("error", "error", "output", "MQTT broker odmítl připojení."),
            ("processed", "info", "output", "Zpráva byla odeslána na MQTT topic sensors."),
        ]
        for state, level, stage, message in cases:
            packet = PacketLog.objects.create(
                source_device_id="unknown", payload_hex="19", status=state,
            )
            PacketEvent.objects.create(
                packet=packet, stage="input", message="Paket přijat.",
            )
            PacketEvent.objects.create(
                packet=packet, stage=stage, level=level, message=message,
            )
        for url in ("/", "/logs/"):
            with self.subTest(url=url):
                response = self.client.get(url)
                for state, level, stage, message in cases:
                    self.assertContains(response, message)
                self.assertContains(response, "Vysvětlení stavu paketu #", count=8)
                self.assertContains(response, "Identifikace zařízení")
                self.assertContains(response, "MQTT výstup")

    def test_legacy_packet_explains_status_and_retains_error_without_events(self):
        packet = PacketLog.objects.create(
            source_device_id="old", payload_hex="19", status="error",
            error_message="<script>legacy failure</script>",
        )
        for url in ("/", "/logs/"):
            response = self.client.get(url)
            self.assertContains(response, "&lt;script&gt;legacy failure&lt;/script&gt;")
            self.assertNotContains(response, "<script>legacy failure</script>")
            self.assertContains(response, "Pro tento záznam nejsou události k dispozici.")
        packet.error_message = ""
        packet.save()
        self.assertContains(
            self.client.get("/"), "Podrobný důvod není zaznamenán.",
        )

    def test_log_shows_full_hex_decoded_values_and_per_packet_detail(self):
        profile = DeviceProfile.objects.create(name="Log profile")
        device = Device.objects.create(
            name="Temperature sensor",
            device_id="010aff",
            profile=profile,
        )
        packet = PacketLog.objects.create(
            device=device,
            source_device_id="010aff",
            input_protocol=PacketLog.InputProtocol.UDP,
            source_address="192.0.2.10:4242",
            payload_hex="010aff",
            parsed_payload={"temperature": 21.5},
            status=PacketLog.Status.PARSED,
        )
        PacketEvent.objects.create(
            packet=packet,
            stage="parsing",
            message="Payload byl úspěšně dekódován.",
        )

        response = self.client.get("/logs/")

        self.assertContains(response, "01 0A FF")
        self.assertContains(response, "ID zařízení: 010aff")
        self.assertContains(response, "Měřené hodnoty: temperature: 21.5")
        self.assertContains(response, f'data-bs-target="#packet-detail-{packet.pk}"')
        self.assertContains(response, "Payload byl úspěšně dekódován.")


class WebhookRequestValidationTests(SimpleTestCase):
    def test_rejects_non_object_json_body(self):
        response = self.client.post(
            "/api/webhook/",
            data="[]",
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "JSON tělo požadavku musí být objekt.")
