import logging

from django.conf import settings
from django.core.management.base import BaseCommand

from engine.udp import serve_udp


class Command(BaseCommand):
    help = "Naslouchá na nakonfigurovaném UDP portu a zpracovává příchozí pakety."

    def handle(self, *args, **options):
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
        serve_udp("0.0.0.0", settings.UDP_PORT)
