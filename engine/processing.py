from api.models import MQTTOutput, PacketLog
from engine.mqtt import MQTTDeliveryError, publish_packet
from engine.parser import parse_payload


def process_packet(packet: PacketLog) -> None:
    try:
        try:
            bytes.fromhex(packet.payload_hex)
        except ValueError as exc:
            raise ValueError("Payload musí být platný hexadecimální řetězec.") from exc
        if packet.device is None:
            packet.status = PacketLog.Status.RECEIVED
            packet.error_message = "Zařízení zatím není zaregistrováno."
            return

        if not packet.device.profile.field_mappings.exists():
            packet.status = PacketLog.Status.RECEIVED
            packet.error_message = "Pro profil zařízení zatím není nastavené parsování."
            return

        packet.parsed_payload = parse_payload(
            packet.payload_hex,
            packet.device.profile_id,
        )
        packet.error_message = ""
        output = MQTTOutput.objects.filter(enabled=True).order_by("-updated_at").first()
        if output is None:
            packet.status = PacketLog.Status.PARSED
            return

        publish_packet(packet, output)
        packet.status = PacketLog.Status.PROCESSED
    except (ValueError, MQTTDeliveryError) as exc:
        packet.status = PacketLog.Status.ERROR
        packet.error_message = str(exc)
    finally:
        packet.save(
            update_fields=[
                "status",
                "parsed_payload",
                "error_message",
            ]
        )
