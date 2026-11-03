from decimal import Decimal

from api.models import DeviceProfile


def parse_payload(hex_string: str, profile_id: int) -> dict[str, int | float]:
    try:
        payload = bytes.fromhex(hex_string)
    except ValueError as exc:
        raise ValueError("Payload musí být platný hexadecimální řetězec.") from exc

    mappings = DeviceProfile.objects.get(pk=profile_id).field_mappings.all()
    parsed = {}
    for mapping in mappings:
        if not 1 <= mapping.byte_length <= 8:
            raise ValueError(f"Pole {mapping.field_name} musí mít délku 1 až 8 bajtů.")
        start = mapping.start_byte
        end = start + mapping.byte_length
        if end > len(payload):
            raise ValueError(
                f"Pole {mapping.field_name} přesahuje délku payloadu "
                f"({len(payload)} bajtů)."
            )

        raw_value = int.from_bytes(
            payload[start:end],
            byteorder="big",
            signed=mapping.data_type == "signed_int",
        )
        value = Decimal(raw_value) * mapping.multiplier
        parsed[mapping.field_name] = (
            int(value) if value == value.to_integral_value() else float(value)
        )

    return parsed
