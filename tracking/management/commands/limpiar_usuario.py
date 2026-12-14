"""Deja el sistema como si un usuario nunca hubiera operado (ver tracking/services/limpieza_usuario.py)."""

from django.core.management.base import BaseCommand, CommandError

from tracking.services.limpieza_usuario import UsuarioInexistenteError, limpiar_usuario


class Command(BaseCommand):
    help = (
        "Limpia la actividad de un usuario (marcas de salida/recepcion, fecha posible de entrega, eventos suyos y hojas "
        "importadas solo por sus escaneos). Por defecto es DRY-RUN: pasar --aplicar para modificar. No borra la cuenta."
    )

    def add_arguments(self, parser):
        parser.add_argument("--usuario", required=True, help="Username exacto.")
        parser.add_argument("--empresa", default="", help="Slug de empresa (opcional).")
        parser.add_argument("--aplicar", action="store_true", help="Ejecuta los cambios (sin esto solo informa).")

    def handle(self, *args, **opts):
        try:
            res = limpiar_usuario(opts["usuario"], aplicar=opts["aplicar"], empresa_slug=opts["empresa"])
        except UsuarioInexistenteError as exc:
            raise CommandError(str(exc)) from exc
        for linea in res.lineas():
            self.stdout.write(linea)
        if not opts["aplicar"]:
            self.stdout.write(self.style.WARNING("Dry-run: no se modifico nada. Repetir con --aplicar para ejecutar."))
