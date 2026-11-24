import logging

from api.models import (
    Device,
    DeviceProfile,
    FieldMapping,
    PacketEvent,
    PacketLog,
)
from engine.processing import process_packet


logger = logging.getLogger(__name__)


def process_datagram(data: bytes, address: tuple[str, int]) -> PacketLog:
    packet = PacketLog.objects.create(
        source_device_id="unidentified",
        input_protocol=PacketLog.InputProtocol.UDP,
        source_address=f"{address[0]}:{address[1]}",
        payload_hex=data.hex(),
    )
    PacketEvent.objects.create(
        packet=packet,
        stage="input",
        message=(
            f"UDP datagram přijat od {packet.source_address}; "
            f"délka {len(data)} bajtů."
        ),
    )

    profiles = DeviceProfile.objects.filter(
        input_protocol=DeviceProfile.InputProtocol.UDP,
    ).prefetch_related("field_mappings")
    has_device_id_segment = False
    detected_device_id = ""
    for profile in profiles:
        for segment in profile.field_mappings.all():
            if segment.segment_type != FieldMapping.SegmentType.DEVICE_ID:
                continue
            has_device_id_segment = True
            end = segment.start_byte + segment.byte_length
            if end > len(data):
                continue

            candidate = data[segment.start_byte:end].hex()
            if not detected_device_id:
                detected_device_id = candidate
            device = (
                Device.objects.filter(device_id=candidate, profile=profile)
                .select_related("profile")
                .first()
            )
            if device is not None:
                packet.device = device
                packet.source_device_id = candidate
                packet.save(update_fields=["device", "source_device_id"])
                break
        if packet.device_id:
            break

    if not has_device_id_segment:
        packet.status = PacketLog.Status.ERROR
        packet.error_message = "V žádném UDP profilu není nastaven segment ID zařízení."
        packet.save(update_fields=["status", "error_message"])
        PacketEvent.objects.create(
            packet=packet,
            stage="device",
            level=PacketEvent.Level.ERROR,
            message=packet.error_message,
        )
        return packet

    if packet.device is None and detected_device_id:
        packet.source_device_id = detected_device_id
        packet.save(update_fields=["source_device_id"])
    if packet.device is None and not detected_device_id:
        packet.status = PacketLog.Status.ERROR
        packet.error_message = "Paket je kratší než segment ID zařízení nastavený v profilu."
        packet.save(update_fields=["status", "error_message"])
        PacketEvent.objects.create(
            packet=packet,
            stage="device",
            level=PacketEvent.Level.ERROR,
            message=packet.error_message,
        )
        return packet

    process_packet(packet)
    return packet


def serve_udp(host: str, port: int) -> None:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp_socket:
        udp_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        udp_socket.bind((host, port))
        logger.info("UDP listener naslouchá na %s:%s", host, port)
        while True:
            data, address = udp_socket.recvfrom(65507)
            try:
                packet = process_datagram(data, address)
                logger.info(
                    "UDP packet id=%s status=%s source=%s",
                    packet.pk,
                    packet.status,
                    packet.source_address,
                )
            except Exception:
                logger.exception("Zpracování UDP datagramu od %s selhalo", address)
