from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class DeviceProfile(models.Model):
    class InputProtocol(models.TextChoices):
        UDP = "udp", "UDP"
        WEBHOOK = "webhook", "HTTP webhook"

    class OutputProtocol(models.TextChoices):
        MQTT = "mqtt", "MQTT"
    
    name = models.CharField(max_length=120, unique=True)
    description = models.TextField(blank=True)
    input_protocol = models.CharField(
        max_length=16,
        choices=InputProtocol.choices,
        default=InputProtocol.UDP,
    )
    output_protocol = models.CharField(
        max_length=16,
        choices=OutputProtocol.choices,
        default=OutputProtocol.MQTT,
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Device(models.Model):
    device_id = models.CharField(max_length=120, unique=True)
    mac_address = models.CharField(max_length=32, blank=True)
    name = models.CharField(max_length=120)
    profile = models.ForeignKey(
        DeviceProfile,
        on_delete=models.PROTECT,
        related_name="devices",
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.device_id})"


class FieldMapping(models.Model):
    class SegmentType(models.TextChoices):
        DEVICE_ID = "device_id", "ID zařízení"
        VALUE = "value", "Měřená hodnota"
        IGNORE = "ignore", "Ignorovat / rezervováno"

    class DataType(models.TextChoices):
        SIGNED_INT = "signed_int", "Signed integer"
        UNSIGNED_INT = "unsigned_int", "Unsigned integer"

    profile = models.ForeignKey(
        DeviceProfile,
        on_delete=models.CASCADE,
        related_name="field_mappings",
    )
    field_name = models.CharField(max_length=120, blank=True)
    segment_type = models.CharField(
        max_length=16,
        choices=SegmentType.choices,
        default=SegmentType.VALUE,
    )
    start_byte = models.PositiveIntegerField(help_text="Zero-based byte offset")
    byte_length = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    data_type = models.CharField(max_length=16, choices=DataType.choices)
    multiplier = models.DecimalField(max_digits=12, decimal_places=6, default=1)

    class Meta:
        ordering = ["profile", "start_byte"]
        constraints = [
            models.UniqueConstraint(
                fields=["profile", "field_name"],
                condition=models.Q(segment_type="value"),
                name="unique_field_name_per_profile",
            ),
            models.UniqueConstraint(
                fields=["profile"],
                condition=models.Q(segment_type="device_id"),
                name="unique_device_id_segment_per_profile",
            ),
        ]

    def __str__(self):
        return f"{self.profile}: {self.field_name or self.get_segment_type_display()}"


class PacketLog(models.Model):
    class Status(models.TextChoices):
        RECEIVED = "received", "Přijato"
        PARSED = "parsed", "Parsováno"
        PROCESSED = "processed", "Zpracováno"
        ERROR = "error", "Chyba"

    class InputProtocol(models.TextChoices):
        UDP = "udp", "UDP"
        WEBHOOK = "webhook", "HTTP webhook"

    device = models.ForeignKey(
        Device,
        on_delete=models.SET_NULL,
        related_name="packet_logs",
        null=True,
        blank=True,
    )
    source_device_id = models.CharField(max_length=120, db_index=True)
    input_protocol = models.CharField(
        max_length=16,
        choices=InputProtocol.choices,
        default=InputProtocol.WEBHOOK,
        db_index=True,
    )
    source_address = models.CharField(max_length=255, blank=True)
    received_at = models.DateTimeField(auto_now_add=True, db_index=True)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.RECEIVED,
        db_index=True,
    )
    payload_hex = models.TextField()
    parsed_payload = models.JSONField(default=dict, blank=True)
    error_message = models.TextField(blank=True)

    class Meta:
        ordering = ["-received_at"]

    def __str__(self):
        return f"{self.source_device_id} ({self.get_status_display()})"


class GatewaySettings(models.Model):
    class InputProtocol(models.TextChoices):
        UDP = "udp", "UDP"
        WEBHOOK = "webhook", "HTTP webhook"

    class OutputProtocol(models.TextChoices):
        MQTT = "mqtt", "MQTT"

    input_protocol = models.CharField(
        max_length=16,
        choices=InputProtocol.choices,
        default=InputProtocol.UDP,
    )
    output_protocol = models.CharField(
        max_length=16,
        choices=OutputProtocol.choices,
        default=OutputProtocol.MQTT,
    )
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.get_input_protocol_display()} → {self.get_output_protocol_display()}"


class PacketEvent(models.Model):
    class Level(models.TextChoices):
        INFO = "info", "Informace"
        WARNING = "warning", "Varování"
        ERROR = "error", "Chyba"

    packet = models.ForeignKey(
        PacketLog,
        on_delete=models.CASCADE,
        related_name="events",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    stage = models.CharField(max_length=32)
    level = models.CharField(max_length=16, choices=Level.choices, default=Level.INFO)
    message = models.TextField()

    class Meta:
        ordering = ["created_at", "pk"]

    def __str__(self):
        return f"{self.packet_id}: {self.stage} ({self.get_level_display()})"


class MQTTOutput(models.Model):
    profile = models.OneToOneField(
        DeviceProfile,
        on_delete=models.CASCADE,
        related_name="mqtt_output",
    )
    enabled = models.BooleanField(default=False)
    broker_host = models.CharField(max_length=255, blank=True)
    broker_port = models.PositiveIntegerField(
        default=1883,
        validators=[MinValueValidator(1), MaxValueValidator(65535)],
    )
    topic = models.CharField(max_length=255, default="lpwan/packets")
    qos = models.PositiveSmallIntegerField(default=0)
    username = models.CharField(max_length=120, blank=True)
    password = models.CharField(max_length=255, blank=True)
    use_tls = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(qos__lte=2),
                name="mqtt_output_qos_at_most_2",
            ),
        ]

    def __str__(self):
        return f"MQTT výstup: {self.profile.name}"
