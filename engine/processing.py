from api.models import DeviceProfile, MQTTOutput, PacketEvent, PacketLog
from engine.mqtt import MQTTDeliveryError, publish_packet
from engine.parser import parse_payload


def process_packet(packet: PacketLog) -> None:
    stage = "input"
    try:
        try:
            bytes.fromhex(packet.payload_hex)
        except ValueError as exc:
            raise ValueError("Payload musí být platný hexadecimální řetězec.") from exc
        stage = "device"
        if packet.device is None:
            packet.status = PacketLog.Status.RECEIVED
            packet.error_message = "Zařízení zatím není zaregistrováno."
            PacketEvent.objects.create(
                packet=packet,
                stage="device",
                level=PacketEvent.Level.WARNING,
                message=packet.error_message,
            )
            return

        PacketEvent.objects.create(
            packet=packet,
            stage="device",
            message=f"ID zařízení bylo přiřazeno profilu {packet.device.profile.name}.",
        )
        profile = packet.device.profile
        if profile.input_protocol != packet.input_protocol:
            raise ValueError(
                f"Vstupní protokol paketu neodpovídá profilu {profile.name} "
                f"({profile.get_input_protocol_display()})."
            )

        stage = "parsing"
        if not packet.device.profile.field_mappings.exists():
            packet.status = PacketLog.Status.RECEIVED
            packet.error_message = "Pro profil zařízení zatím není nastavené parsování."
            PacketEvent.objects.create(
                packet=packet,
                stage="parsing",
                level=PacketEvent.Level.WARNING,
                message=packet.error_message,
            )
            return

        packet.parsed_payload = parse_payload(
            packet.payload_hex,
            packet.device.profile_id,
            contains_device_id=packet.input_protocol == PacketLog.InputProtocol.UDP,
        )
        packet.error_message = ""
        PacketEvent.objects.create(
            packet=packet,
            stage="parsing",
            message="Payload byl úspěšně dekódován podle profilu zařízení.",
        )
        stage = "output"
        if profile.output_protocol != DeviceProfile.OutputProtocol.MQTT:
            raise ValueError(f"Nepodporovaný výstupní protokol profilu {profile.name}.")
        output = MQTTOutput.objects.filter(profile=profile, enabled=True).first()
        if output is None:
            packet.status = PacketLog.Status.PARSED
            PacketEvent.objects.create(
                packet=packet,
                stage="output",
                level=PacketEvent.Level.WARNING,
                message="Paket je parsován, ale MQTT výstup není zapnutý.",
            )
            return

        publish_packet(packet, output)
        packet.status = PacketLog.Status.PROCESSED
        PacketEvent.objects.create(
            packet=packet,
            stage="output",
            message=f"Zpráva byla odeslána na MQTT topic {output.topic}.",
        )
    except (ValueError, MQTTDeliveryError) as exc:
        packet.status = PacketLog.Status.ERROR
        packet.error_message = str(exc)
        PacketEvent.objects.create(
            packet=packet,
            stage=stage,
            level=PacketEvent.Level.ERROR,
            message=packet.error_message,
        )
    finally:
        packet.save(
            update_fields=[
                "status",
                "parsed_payload",
                "error_message",
            ]
        )
