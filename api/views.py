import json
import logging
import re
from collections.abc import Mapping
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.contrib import messages
from django.http import HttpResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.html import format_html
from django.views.decorators.http import require_http_methods
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from engine.processing import process_packet

from .forms import (
    DeviceForm,
    DeviceProfileForm,
    LayoutSegmentFormSet,
    MQTTOutputForm,
    ProfileProtocolForm,
)
from .models import (
    Device,
    DeviceProfile,
    MQTTOutput,
    PacketEvent,
    PacketLog,
)


logger = logging.getLogger(__name__)


def _packet_log_queryset(limit):
    packets = (
        PacketLog.objects.select_related("device", "device__profile")
        .prefetch_related("events")
        .order_by("-received_at", "-pk")[:limit]
    )
    for packet in packets:
        events = list(packet.events.all())
        stage_labels = {
            "input": "Příjem",
            "device": "Identifikace zařízení",
            "parsing": "Parsování",
            "output": "MQTT výstup",
            "processing": "Zpracování",
        }
        for event in events:
            event.stage_label = stage_labels.get(event.stage, event.stage)
        packet.status_reason = packet.error_message or (
            events[-1].message if events else {
                PacketLog.Status.RECEIVED: "Paket byl přijat. Další průběh zpracování není zaznamenán.",
                PacketLog.Status.PARSED: "Payload byl dekódován. Odeslání na výstup není potvrzeno.",
                PacketLog.Status.PROCESSED: "Zpracování paketu bylo dokončeno.",
                PacketLog.Status.ERROR: "Zpracování selhalo. Podrobný důvod není zaznamenán.",
            }.get(packet.status, "Pro tento stav není k dispozici vysvětlení.")
        )
        packet.status_severity = (
            "error" if packet.status == PacketLog.Status.ERROR
            or any(event.level == PacketEvent.Level.ERROR for event in events)
            else "warning" if packet.error_message
            or any(event.level == PacketEvent.Level.WARNING for event in events)
            else "info"
        )
        try:
            packet.payload_hex_display = bytes.fromhex(packet.payload_hex).hex(" ").upper()
        except ValueError:
            packet.payload_hex_display = packet.payload_hex.upper()
        packet.parsed_payload_pretty = json.dumps(
            packet.parsed_payload,
            ensure_ascii=False,
            indent=2,
        )
        packet.decoded_text = f"ID zařízení: {packet.source_device_id or 'nezjištěno'}"
        if packet.parsed_payload:
            values = "; ".join(
                f"{name}: {value}"
                for name, value in packet.parsed_payload.items()
            )
            packet.decoded_text += f"\nMěřené hodnoty: {values}"
        else:
            packet.decoded_text += "\nMěřené hodnoty: zatím nejsou k dispozici"
    return packets


def dashboard_view(request):
    context = {
        "device_count": Device.objects.count(),
        "profile_count": DeviceProfile.objects.count(),
        "packet_count": PacketLog.objects.count(),
        "packet_logs": list(_packet_log_queryset(10)),
    }
    return render(request, "dashboard.html", context)


def logs_view(request):
    return render(
        request,
        "logs.html",
        {"packet_logs": list(_packet_log_queryset(50))},
    )


def input_view(request):
    return render(
        request,
        "input.html",
        {"webhook_url": request.build_absolute_uri(reverse("webhook"))},
    )


def devices_view(request):
    if request.method == "POST":
        form = DeviceForm(request.POST)
        if form.is_valid():
            device = form.save()
            messages.success(request, f"Zařízení {device.name} bylo přidáno.")
            return redirect("devices")
    else:
        form = DeviceForm()
    context = {
        "form": form,
        "devices": Device.objects.select_related("profile").all(),
    }
    return render(request, "devices.html", context)


def device_edit_view(request, pk):
    device = get_object_or_404(Device, pk=pk)
    if request.method == "POST":
        form = DeviceForm(request.POST, instance=device)
        if form.is_valid():
            form.save()
            messages.success(request, "Nastavení zařízení bylo uloženo.")
            return redirect("devices")
    else:
        form = DeviceForm(instance=device)
    return render(request, "device_form.html", {"form": form, "device": device})


@require_http_methods(["GET", "POST"])
def device_delete_view(request, pk):
    device = get_object_or_404(Device, pk=pk)
    if request.method == "POST":
        name = device.name
        device.delete()
        messages.success(request, f"Zařízení {name} bylo smazáno.")
        return redirect("devices")
    return render(
        request,
        "confirm_delete.html",
        {"object": device, "cancel_url": "devices"},
    )


def parsing_view(request):
    if request.method == "POST":
        form = DeviceProfileForm(request.POST)
        if form.is_valid():
            profile = form.save()
            messages.success(request, f"Profil {profile.name} byl vytvořen.")
            return redirect("parsing-profile", pk=profile.pk)
    else:
        form = DeviceProfileForm()
    return render(
        request,
        "parsing.html",
        {
            "form": form,
            "profiles": DeviceProfile.objects.all(),
        },
    )


def _profile_context(request, profile, *, post_error=None):
    protocol_form = ProfileProtocolForm(
        request.POST if request.method == "POST" and post_error == "protocols" else None,
        instance=profile,
        prefix=f"protocol-{profile.pk}",
    )
    output = MQTTOutput.objects.filter(profile=profile).first()
    if output is None:
        output = MQTTOutput(profile=profile)
    output_form = MQTTOutputForm(
        request.POST if request.method == "POST" and post_error == "output" else None,
        instance=output,
        prefix=f"mqtt-{profile.pk}",
    )
    formset = LayoutSegmentFormSet(
        request.POST if request.method == "POST" and post_error == "layout" else None,
        instance=profile,
        prefix=f"profile-{profile.pk}",
    )
    return {
        "profile": profile,
        "protocol_form": protocol_form,
        "output_form": output_form,
        "formset": formset,
        "udp_port": getattr(settings, "UDP_PORT", 9999),
    }


@require_http_methods(["GET", "POST"])
def parsing_profile_view(request, pk):
    profile = get_object_or_404(DeviceProfile, pk=pk)
    if request.method == "POST":
        section = request.POST.get("section")
        if section == "protocols":
            form = ProfileProtocolForm(
                request.POST,
                instance=profile,
                prefix=f"protocol-{profile.pk}",
            )
            if form.is_valid():
                form.save()
                messages.success(request, "Vstupní a výstupní protokol byl uložen.")
                return redirect("parsing-profile", pk=profile.pk)
            return render(
                request,
                "parsing_profile.html",
                _profile_context(request, profile, post_error="protocols"),
            )
        if section == "output":
            output, _created = MQTTOutput.objects.get_or_create(profile=profile)
            form = MQTTOutputForm(
                request.POST,
                instance=output,
                prefix=f"mqtt-{profile.pk}",
            )
            if form.is_valid():
                form.save()
                messages.success(request, "MQTT výstup profilu byl uložen.")
                return redirect("parsing-profile", pk=profile.pk)
            return render(
                request,
                "parsing_profile.html",
                _profile_context(request, profile, post_error="output"),
            )
        if section == "layout":
            formset = LayoutSegmentFormSet(
                request.POST,
                instance=profile,
                prefix=f"profile-{profile.pk}",
            )
            if formset.is_valid():
                formset.save_layout()
                messages.success(request, "Rozložení segmentů bylo uloženo.")
                return redirect("parsing-profile", pk=profile.pk)
            return render(
                request,
                "parsing_profile.html",
                _profile_context(request, profile, post_error="layout"),
            )
    return render(
        request,
        "parsing_profile.html",
        _profile_context(request, profile),
    )


def old_flow_view(request):
    return redirect("parsing")


def old_outputs_view(request):
    return redirect("parsing")


@require_http_methods(["GET", "POST"])
def simulator_proxy_view(request):
    upstream_url = getattr(settings, "SIMULATOR_URL", "http://simulator:8080").rstrip("/")
    if request.method == "GET":
        query = request.META.get("QUERY_STRING", "")
        target_url = upstream_url
        if query:
            target_url = f"{target_url}/?{query}"
        body = None
    else:
        target_url = upstream_url
        body = urlencode(
            [
                (name, values)
                for name, values in request.POST.lists()
                if name != "csrfmiddlewaretoken"
            ],
            doseq=True,
        ).encode("utf-8")

    forwarded = Request(
        target_url,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method=request.method,
    )
    try:
        with urlopen(forwarded, timeout=5) as response:
            content = response.read()
            content_type = response.headers.get("Content-Type", "text/html; charset=utf-8")
            response_status = response.status
    except URLError:
        logger.exception("LPWAN simulátor není dostupný na %s", target_url)
        return HttpResponse("LPWAN simulátor není dostupný.", status=502)

    if content_type.startswith("text/html"):
        html = content.decode("utf-8", errors="replace")
        html = re.sub(
            r'(<form\b[^>]*\baction=["\'])/(["\'])',
            r'\1/simulator/\2',
            html,
        )
        csrf_input = format_html(
            '<input type="hidden" name="csrfmiddlewaretoken" value="{}">',
            get_token(request),
        )
        html = re.sub(
            r'<form\b[^>]*\bmethod=["\']post["\'][^>]*>',
            lambda match: match.group(0) + csrf_input,
            html,
            flags=re.IGNORECASE,
        )
        content = html.encode("utf-8")
    return HttpResponse(content, status=response_status, content_type=content_type)


class WebhookView(APIView):
    def post(self, request):
        if not isinstance(request.data, Mapping):
            return Response(
                {"error": "JSON tělo požadavku musí být objekt."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        device_id = request.data.get("device_id")
        payload_hex = request.data.get("payload_hex")
        if not isinstance(device_id, str) or not device_id.strip():
            return Response(
                {"error": "Pole device_id musí být neprázdný řetězec."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not isinstance(payload_hex, str):
            return Response(
                {"error": "Pole payload_hex musí být řetězec."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        device = (
            Device.objects.select_related("profile")
            .filter(device_id=device_id.strip())
            .first()
        )
        packet = PacketLog.objects.create(
            device=device,
            source_device_id=device_id.strip(),
            input_protocol=PacketLog.InputProtocol.WEBHOOK,
            payload_hex=payload_hex.strip(),
        )
        PacketEvent.objects.create(
            packet=packet,
            stage="input",
            message=f"HTTP webhook přijal payload o délce {len(payload_hex.strip())} znaků.",
        )
        process_packet(packet)
        packet.refresh_from_db()
        return Response(
            {
                "packet_id": packet.pk,
                "status": packet.status,
                "error": packet.error_message,
                "parsed_payload": packet.parsed_payload,
            },
            status=status.HTTP_200_OK,
        )
