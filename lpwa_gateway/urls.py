from django.contrib import admin
from django.urls import include, path

from api.views import (
    WebhookView,
    dashboard_view,
    device_delete_view,
    device_edit_view,
    devices_view,
    input_view,
    logs_view,
    mapping_delete_view,
    outputs_view,
    parsing_profile_view,
    parsing_view,
)


urlpatterns = [
    path("admin/", admin.site.urls),
    path("", dashboard_view, name="dashboard"),
    path("input/", input_view, name="input"),
    path("logs/", logs_view, name="logs"),
    path("devices/", devices_view, name="devices"),
    path("devices/<int:device_id>/edit/", device_edit_view, name="device-edit"),
    path("devices/<int:device_id>/delete/", device_delete_view, name="device-delete"),
    path("parsing/", parsing_view, name="parsing"),
    path(
        "parsing/profiles/<int:profile_id>/",
        parsing_profile_view,
        name="parsing-profile",
    ),
    path(
        "parsing/mappings/<int:mapping_id>/delete/",
        mapping_delete_view,
        name="mapping-delete",
    ),
    path("outputs/", outputs_view, name="outputs"),
    path("api/", include("api.urls")),
]