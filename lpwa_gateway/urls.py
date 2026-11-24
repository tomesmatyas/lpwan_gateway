from django.contrib import admin
from django.urls import include, path

from api import views


urlpatterns = [
    path("admin/", admin.site.urls),
    path("", views.dashboard_view, name="dashboard"),
    path("input/", views.input_view, name="input"),
    path("logs/", views.logs_view, name="logs"),
    path("devices/", views.devices_view, name="devices"),
    path("devices/<int:pk>/edit/", views.device_edit_view, name="device-edit"),
    path("devices/<int:pk>/delete/", views.device_delete_view, name="device-delete"),
    path("parsing/", views.parsing_view, name="parsing"),
    path(
        "parsing/profiles/<int:pk>/",
        views.parsing_profile_view,
        name="parsing-profile",
    ),
    path("flow/", views.old_flow_view, name="flow"),
    path("outputs/", views.old_outputs_view, name="outputs"),
    path("simulator/", views.simulator_proxy_view, name="simulator"),
    path("api/", include("api.urls")),
]