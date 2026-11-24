import os
import socket
import struct


HOST = os.getenv("UDP_HOST", "127.0.0.1")
PORT = int(os.getenv("UDP_PORT", "9999"))
VALUE = 25

with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp_socket:
    for label, payload in (
        ("uint8", struct.pack("B", VALUE)),
        ("uint16 Big Endian", struct.pack(">H", VALUE)),
    ):
        udp_socket.sendto(payload, (HOST, PORT))
        print(f"Odesláno {label}: {payload.hex(' ').upper()} -> {HOST}:{PORT}")
