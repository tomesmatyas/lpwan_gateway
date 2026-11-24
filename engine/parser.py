from decimal import Decimal, localcontext

from api.models import DeviceProfile, FieldMapping


def parse_payload(
    hex_string: str,
    profile_id: int,
    *,
    contains_device_id: bool = True,
) -> dict[str, int | float]:
    try:
        payload = bytes.fromhex(hex_string)
    except ValueError as exc:
        raise ValueError("Payload musí být platný hexadecimální řetězec.") from exc

    mappings = DeviceProfile.objects.get(pk=profile_id).field_mappings.all()
    parsed = {}
    for mapping in mappings:
        if mapping.segment_type != FieldMapping.SegmentType.VALUE:
            continue
        if mapping.byte_length < 1:
            raise ValueError(f"Pole {mapping.field_name} musí mít délku alespoň 1 bajt.")
        start = mapping.start_byte
        if not contains_device_id:
            start -= sum(
                item.byte_length
                for item in mappings
                if item.segment_type == FieldMapping.SegmentType.DEVICE_ID
                and item.start_byte < mapping.start_byte
            )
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
        integer_digits = max(1, (abs(raw_value).bit_length() * 30103 + 99999) // 100000)
        with localcontext() as context:
            context.prec = integer_digits + 12
            value = Decimal(raw_value) * mapping.multiplier
        parsed[mapping.field_name] = (
            int(value) if value == value.to_integral_value() else float(value)
        )

    return parsed
