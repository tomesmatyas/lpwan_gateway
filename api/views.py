import json

from django.shortcuts import render
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Device, PacketLog


def dashboard_view(request):
    packet_logs = PacketLog.objects.select_related("device").order_by("-received_at")[:50]
    for packet_log in packet_logs:
        packet_log.parsed_payload_pretty = json.dumps(
            packet_log.parsed_payload,
            ensure_ascii=False,
            indent=2,
        )

    return render(request, "dashboard.html", {"packet_logs": packet_logs})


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

        device = Device.objects.filter(device_id=device_id).first()
        PacketLog.objects.create(
            device=device,
            source_device_id=device_id,
            payload_hex=payload_hex,
        )
        print(f"Webhook received: device_id={device_id}, payload_hex={payload_hex}")
        return Response({"status": "received"}, status=status.HTTP_200_OK)