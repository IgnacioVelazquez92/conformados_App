from django.core.management.base import BaseCommand, CommandError

from mobile_api.releases import publicar_apk


class Command(BaseCommand):
    help = "Sube un APK al storage configurado y lo publica en /app/."

    def add_arguments(self, parser):
        parser.add_argument("ruta")
        parser.add_argument("--app-version", dest="version", required=True)
        parser.add_argument("--notas", default="")

    def handle(self, *args, ruta, version, notas, **options):
        try:
            release = publicar_apk(ruta, version, notas)
        except OSError as error:
            raise CommandError(f"No se pudo leer el APK: {error}")
        self.stdout.write(self.style.SUCCESS(f"Publicada {release} ({release.tamano} bytes) en {release.archivo.name}"))
