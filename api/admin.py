from django.contrib import admin

from .models import Device, DeviceProfile, FieldMapping, PacketLog


@admin.register(DeviceProfile)
class DeviceProfileAdmin(admin.ModelAdmin):
	list_display = ("name",)
	search_fields = ("name",)


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
	list_display = ("name", "device_id", "mac_address", "profile")
	list_filter = ("profile",)
	search_fields = ("name", "device_id", "mac_address")


@admin.register(FieldMapping)
class FieldMappingAdmin(admin.ModelAdmin):
	list_display = ("field_name", "profile", "start_byte", "byte_length", "data_type", "multiplier")
	list_filter = ("profile", "data_type")
	search_fields = ("field_name", "profile__name")


@admin.register(PacketLog)
class PacketLogAdmin(admin.ModelAdmin):
	list_display = ("received_at", "source_device_id", "status", "device")
	list_filter = ("status",)
	search_fields = ("source_device_id", "payload_hex")
	readonly_fields = ("received_at",)