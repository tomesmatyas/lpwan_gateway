from http.server import ThreadingHTTPServer
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import server
from server import MAX_PACKET_BYTES, compose_packet_sections


class ComposePacketSectionsTests(unittest.TestCase):
    def test_converts_text_sections_to_utf8_and_keeps_names_for_display(self):
        sections, packet = compose_packet_sections(
            ["Label", "Measurement"],
            ["ID", "č"],
        )

        self.assertEqual(packet, b"ID\xc4\x8d")
        self.assertEqual(
            sections,
            [
                {"name": "Label", "value": "ID", "encoding": "text"},
                {"name": "Measurement", "value": "č", "encoding": "text"},
            ],
        )

    def test_uses_default_name_when_section_name_is_empty(self):
        sections, packet = compose_packet_sections([""], ["A"])

        self.assertEqual(packet, b"A")
        self.assertEqual(sections[0]["name"], "Sekce 1")

    def test_packs_uint8_and_uint16_values_as_raw_bytes(self):
        sections, packet = compose_packet_sections(
            ["Byte", "Word"],
            ["25", "25"],
            ["uint8", "uint16"],
        )

        self.assertEqual(packet, b"\x19\x00\x19")
        self.assertEqual(
            sections,
            [
                {"name": "Byte", "value": "25", "encoding": "uint8"},
                {"name": "Word", "value": "25", "encoding": "uint16"},
            ],
        )

    def test_rejects_out_of_range_numeric_values(self):
        with self.assertRaisesRegex(ValueError, "není platná pro uint8"):
            compose_packet_sections(["Value"], ["256"], ["uint8"])
        with self.assertRaisesRegex(ValueError, "není platná pro uint16"):
            compose_packet_sections(["Value"], ["65536"], ["uint16"])

    def test_rejects_non_integer_numeric_values(self):
        with self.assertRaisesRegex(ValueError, "není platná pro uint8"):
            compose_packet_sections(["Value"], ["25.5"], ["uint8"])

    def test_rejects_empty_sections(self):
        with self.assertRaisesRegex(ValueError, "Sekce 2.*napiš data"):
            compose_packet_sections(["ID", "Data"], ["01", ""])

    def test_accepts_maximum_udp_datagram(self):
        _, packet = compose_packet_sections(["Data"], ["a" * MAX_PACKET_BYTES])

        self.assertEqual(len(packet), MAX_PACKET_BYTES)

    def test_rejects_composed_packet_over_udp_limit(self):
        with self.assertRaisesRegex(ValueError, "Paket je příliš dlouhý"):
            compose_packet_sections(["A", "B"], ["a" * MAX_PACKET_BYTES, "b"])


class SendUdpPacketTests(unittest.TestCase):
    @patch("server.socket.socket")
    def test_sends_datagram_to_gateway_udp_service(self, socket_factory):
        udp_socket = socket_factory.return_value.__enter__.return_value
        udp_socket.sendto.return_value = 4

        sent = server.send_udp_packet(bytes.fromhex("01020304"))

        self.assertEqual(sent, 4)
        udp_socket.sendto.assert_called_once_with(
            bytes.fromhex("01020304"),
            ("udp", 9999),
        )


class SimulatorPostTests(unittest.TestCase):
    @patch("server.send_udp_packet", return_value=4)
    def test_posts_named_sections_as_one_ordered_datagram(self, send_packet):
        http_server = ThreadingHTTPServer(("127.0.0.1", 0), server.SimulatorHandler)
        thread = Thread(target=http_server.serve_forever)
        thread.start()
        try:
            body = urlencode(
                [
                    ("section_name", "ID"),
                    ("section_text", "ID"),
                    ("section_encoding", "text"),
                    ("section_name", "Measurement"),
                    ("section_text", "č"),
                    ("section_encoding", "text"),
                ]
            ).encode()
            request = Request(
                f"http://127.0.0.1:{http_server.server_port}/",
                data=body,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            with urlopen(request) as response:
                page = response.read().decode()

            send_packet.assert_called_once_with(b"ID\xc4\x8d")
            self.assertIn("ID", page)
            self.assertIn("Measurement", page)
            self.assertIn("49 44 C4 8D", page)
        finally:
            http_server.shutdown()
            http_server.server_close()
            thread.join()

    @patch("server.send_udp_packet", return_value=3)
    def test_posts_numeric_sections_as_binary_datagram(self, send_packet):
        http_server = ThreadingHTTPServer(("127.0.0.1", 0), server.SimulatorHandler)
        thread = Thread(target=http_server.serve_forever)
        thread.start()
        try:
            body = urlencode(
                [
                    ("section_name", "Byte"),
                    ("section_text", "25"),
                    ("section_encoding", "uint8"),
                    ("section_name", "Word"),
                    ("section_text", "25"),
                    ("section_encoding", "uint16"),
                ]
            ).encode()
            request = Request(
                f"http://127.0.0.1:{http_server.server_port}/",
                data=body,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            with urlopen(request) as response:
                page = response.read().decode()

            send_packet.assert_called_once_with(b"\x19\x00\x19")
            self.assertIn("19 00 19", page)
        finally:
            http_server.shutdown()
            http_server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
