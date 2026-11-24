from django.contrib import admin

from .models import (
    Device,
    DeviceProfile,
    FieldMapping,
    GatewaySettings,
    MQTTOutput,
    PacketEvent,
    PacketLog,
)


@admin.register(DeviceProfile)
class DeviceProfileAdmin(admin.ModelAdmin):
    list_display = ("name", "input_protocol", "output_protocol")
    search_fields = ("name",)


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
	list_display = ("name", "device_id", "mac_address", "profile")
	list_filter = ("profile",)
	search_fields = ("name", "device_id", "mac_address")


@admin.register(FieldMapping)
class FieldMappingAdmin(admin.ModelAdmin):
    list_display = (
        "field_name",
        "profile",
        "segment_type",
        "start_byte",
        "byte_length",
        "data_type",
        "multiplier",
    )
    list_filter = ("profile", "segment_type", "data_type")
    search_fields = ("field_name", "profile__name")


@admin.register(PacketLog)
class PacketLogAdmin(admin.ModelAdmin):
    list_display = (
        "received_at",
        "source_device_id",
        "input_protocol",
        "status",
        "device",
    )
    list_filter = ("input_protocol", "status")
    search_fields = ("source_device_id", "payload_hex")
    readonly_fields = ("received_at",)


@admin.register(PacketEvent)
class PacketEventAdmin(admin.ModelAdmin):
    list_display = ("created_at", "packet", "stage", "level")
    list_filter = ("level", "stage")
    search_fields = ("packet__source_device_id", "message")
    readonly_fields = ("created_at",)


@admin.register(MQTTOutput)
class MQTTOutputAdmin(admin.ModelAdmin):
    list_display = ("profile", "enabled", "broker_host", "broker_port", "topic")
    list_filter = ("enabled", "use_tls")
    search_fields = ("profile__name", "broker_host", "topic")
    exclude = ("password",)


@admin.register(GatewaySettings)
class GatewaySettingsAdmin(admin.ModelAdmin):
    list_display = ("input_protocol", "output_protocol", "updated_at")
    readonly_fields = ("updated_at",)