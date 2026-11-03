import json

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import get_object_or_404, redirect, render
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from engine.processing import process_packet

from .forms import DeviceForm, DeviceProfileForm, FieldMappingForm, MQTTOutputForm
from .models import Device, DeviceProfile, FieldMapping, MQTTOutput, PacketLog


def dashboard_view(request):
    cards = [
        {
            "title": "Vstup dat",
            "description": "Webhook adresa a formát příchozích paketů.",
            "url": "input",
            "count": "HTTP webhook",
        },
        {
            "title": "Zařízení",
            "description": "IoT zařízení a přiřazení profilu parsování.",
            "url": "devices",
            "count": f"{Device.objects.count()} zařízení",
        },
        {
            "title": "Parsování",
            "description": "Profily a mapování bajtů payloadu na hodnoty.",
            "url": "parsing",
            "count": f"{DeviceProfile.objects.count()} profilů",
        },
        {
            "title": "Výstup MQTT",
            "description": "Broker, topic a předávání zpracovaných dat.",
            "url": "outputs",
            "count": "Nastavení výstupu",
        },
        {
            "title": "Logování",
            "description": "Přijaté pakety, výsledek parsování a stav doručení.",
            "url": "logs",
            "count": f"{PacketLog.objects.count()} paketů",
        },
    ]
    return render(request, "dashboard.html", {"cards": cards})


def logs_view(request):
    packet_logs = PacketLog.objects.select_related("device").order_by("-received_at")[:50]
    for packet_log in packet_logs:
        packet_log.parsed_payload_pretty = json.dumps(
            packet_log.parsed_payload,
            ensure_ascii=False,
            indent=2,
        )
    return render(request, "logs.html", {"packet_logs": packet_logs})


def input_view(request):
    return render(
        request,
        "input.html",
        {"webhook_url": request.build_absolute_uri("/api/webhook/")},
    )


@staff_member_required
def devices_view(request):
    form = DeviceForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Zařízení bylo přidáno.")
        return redirect("devices")

    return render(
        request,
        "devices.html",
        {"form": form, "devices": Device.objects.select_related("profile")},
    )


@staff_member_required
def device_edit_view(request, device_id):
    device = get_object_or_404(Device, pk=device_id)
    form = DeviceForm(request.POST or None, instance=device)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Nastavení zařízení bylo uloženo.")
        return redirect("devices")
    return render(
        request,
        "device_form.html",
        {"form": form, "device": device},
    )


@staff_member_required
def device_delete_view(request, device_id):
    device = get_object_or_404(Device, pk=device_id)
    if request.method == "POST":
        device.delete()
        messages.success(request, "Zařízení bylo odstraněno.")
        return redirect("devices")
    return render(
        request,
        "confirm_delete.html",
        {"object": device, "cancel_url": "devices"},
    )


@staff_member_required
def parsing_view(request):
    form = DeviceProfileForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        profile = form.save()
        messages.success(request, "Profil parsování byl vytvořen.")
        return redirect("parsing-profile", profile_id=profile.pk)
    return render(
        request,
        "parsing.html",
        {"form": form, "profiles": DeviceProfile.objects.prefetch_related("field_mappings")},
    )


@staff_member_required
def parsing_profile_view(request, profile_id):
    profile = get_object_or_404(
        DeviceProfile.objects.prefetch_related("field_mappings"),
        pk=profile_id,
    )
    form = FieldMappingForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        mapping = form.save(commit=False)
        mapping.profile = profile
        mapping.save()
        messages.success(request, "Mapování pole bylo přidáno.")
        return redirect("parsing-profile", profile_id=profile.pk)
    return render(
        request,
        "parsing_profile.html",
        {"profile": profile, "form": form},
    )


@staff_member_required
def mapping_delete_view(request, mapping_id):
    mapping = get_object_or_404(FieldMapping, pk=mapping_id)
    profile_id = mapping.profile_id
    if request.method == "POST":
        mapping.delete()
        messages.success(request, "Mapování pole bylo odstraněno.")
    return redirect("parsing-profile", profile_id=profile_id)


@staff_member_required
def outputs_view(request):
    output = MQTTOutput.objects.order_by("-updated_at").first()
    form = MQTTOutputForm(request.POST or None, instance=output)
    if request.method == "POST" and form.is_valid():
        output = form.save()
        MQTTOutput.objects.exclude(pk=output.pk).update(enabled=False)
        messages.success(request, "Nastavení MQTT výstupu bylo uloženo.")
        return redirect("outputs")
    return render(request, "outputs.html", {"form": form, "output": output})


class WebhookView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        data = request.data
        if not isinstance(data, dict):
            return Response(
                {"detail": "JSON body must be an object."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        device_id = data.get("device_id")
        payload_hex = data.get("payload_hex")
        if not isinstance(device_id, str) or not isinstance(payload_hex, str):
            return Response(
                {"detail": "Both device_id and payload_hex must be strings."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        device = Device.objects.filter(device_id=device_id).select_related("profile").first()
        packet = PacketLog.objects.create(
            device=device,
            source_device_id=device_id,
            payload_hex=payload_hex,
        )
        process_packet(packet)
        return Response(
            {"status": packet.status, "packet_id": packet.pk},
            status=status.HTTP_200_OK,
        )
