import json
from threading import Event

import paho.mqtt.client as mqtt

from api.models import MQTTOutput, PacketLog


class MQTTDeliveryError(Exception):
    pass


def publish_packet(packet: PacketLog, output: MQTTOutput) -> None:
    if not output.broker_host:
        raise MQTTDeliveryError("U MQTT výstupu chybí adresa brokeru.")

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    if output.username:
        client.username_pw_set(output.username, output.password)
    if output.use_tls:
        client.tls_set()

    connection_ready = Event()
    connection_failure = []

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            connection_failure.append(str(reason_code))
        connection_ready.set()

    client.on_connect = on_connect
    try:
        client.connect(output.broker_host, output.broker_port, keepalive=10)
        client.loop_start()
        if not connection_ready.wait(timeout=10):
            raise MQTTDeliveryError("MQTT broker včas neodpověděl.")
        if connection_failure:
            raise MQTTDeliveryError(
                f"MQTT broker odmítl připojení: {connection_failure[0]}"
            )
        message = json.dumps(
            {
                "packet_id": packet.pk,
                "device_id": packet.source_device_id,
                "received_at": packet.received_at.isoformat(),
                "data": packet.parsed_payload,
            },
            ensure_ascii=False,
        )
        result = client.publish(topic=output.topic, payload=message, qos=output.qos)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            raise MQTTDeliveryError(mqtt.error_string(result.rc))
        result.wait_for_publish(timeout=10)
        if not result.is_published():
            raise MQTTDeliveryError("MQTT broker nepotvrdil doručení zprávy.")
    except (OSError, mqtt.MQTTException, TimeoutError) as exc:
        raise MQTTDeliveryError(f"MQTT doručení selhalo: {exc}") from exc
    finally:
        if client.is_connected():
            client.disconnect()
        client.loop_stop()
