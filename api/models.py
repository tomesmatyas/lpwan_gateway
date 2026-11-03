from django.db import models


class DeviceProfile(models.Model):
    name = models.CharField(max_length=120, unique=True)
    description = models.TextField(blank=True)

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
    class DataType(models.TextChoices):
        SIGNED_INT = "signed_int", "Signed integer"
        UNSIGNED_INT = "unsigned_int", "Unsigned integer"

    profile = models.ForeignKey(
        DeviceProfile,
        on_delete=models.CASCADE,
        related_name="field_mappings",
    )
    field_name = models.CharField(max_length=120)
    start_byte = models.PositiveIntegerField(help_text="Zero-based byte offset")
    byte_length = models.PositiveSmallIntegerField()
    data_type = models.CharField(max_length=16, choices=DataType.choices)
    multiplier = models.DecimalField(max_digits=12, decimal_places=6, default=1)

    class Meta:
        ordering = ["profile", "start_byte"]
        constraints = [
            models.UniqueConstraint(
                fields=["profile", "field_name"],
                name="unique_field_name_per_profile",
            ),
        ]

    def __str__(self):
        return f"{self.profile}: {self.field_name}"


class PacketLog(models.Model):
    class Status(models.TextChoices):
        RECEIVED = "received", "Přijato"
        PROCESSED = "processed", "Zpracováno"
        ERROR = "error", "Chyba"

    device = models.ForeignKey(
        Device,
        on_delete=models.SET_NULL,
        related_name="packet_logs",
        null=True,
        blank=True,
    )
    source_device_id = models.CharField(max_length=120, db_index=True)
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