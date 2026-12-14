"""Mueve recepcion_fisica_* -> salida_* de remitos marcados con el flujo de una sola etapa (que eran en realidad salidas)."""

from datetime import datetime

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date

from tracking.models import EventoTrazabilidad, Remito


class Command(BaseCommand):
    help = (
        "Reclasifica como SALIDA los remitos con recepcion_fisica_at >= --desde y fecha_posible_entrega no nula "
        "(marcados con el flujo de una sola etapa). Con --dry-run solo informa cuantos son."
    )

    def add_arguments(self, parser):
        parser.add_argument("--desde", required=True, help="Fecha YYYY-MM-DD (inclusive) desde la cual se marcaron con el flujo nuevo.")
        parser.add_argument("--dry-run", action="store_true", help="Solo lista cuantos remitos se reclasificarian; no modifica nada.")
        parser.add_argument("--empresa", default="", help="Slug de empresa (opcional).")

    def handle(self, *args, **opts):
        desde = parse_date(opts["desde"])
        if desde is None:
            raise CommandError("--desde debe tener formato YYYY-MM-DD.")
        inicio = timezone.make_aware(datetime.combine(desde, datetime.min.time()))
        qs = Remito.objects.filter(
            recepcion_fisica_at__gte=inicio, fecha_posible_entrega__isnull=False, salida_at__isnull=True
        ).select_related("hoja_ruta", "empresa", "recepcion_fisica_por")
        if opts["empresa"]:
            qs = qs.filter(empresa__slug=opts["empresa"])
        remitos = list(qs.order_by("pk"))
        self.stdout.write(f"{len(remitos)} remito(s) a reclasificar de recepcion fisica a salida (desde {desde}).")
        if opts["dry_run"]:
            for r in remitos[:50]:
                self.stdout.write(f"  {r.empresa.slug} {r.hoja_ruta.nro_entrega} {r.numero}")
            self.stdout.write("Dry-run: no se modifico nada.")
            return
        with transaction.atomic():
            for r in remitos:
                en = timezone.localtime(r.recepcion_fisica_at).strftime("%d/%m/%Y %H:%M")
                quien = r.recepcion_fisica_por.get_username() if r.recepcion_fisica_por_id else "usuario eliminado"
                Remito.objects.filter(pk=r.pk).update(
                    salida_at=r.recepcion_fisica_at,
                    salida_por=r.recepcion_fisica_por,
                    salida_obs=r.recepcion_fisica_obs,
                    recepcion_fisica_at=None,
                    recepcion_fisica_por=None,
                    recepcion_fisica_obs="",
                )
                EventoTrazabilidad.objects.create(
                    hoja_ruta=r.hoja_ruta,
                    empresa=r.empresa,
                    remito=r,
                    tipo=EventoTrazabilidad.Tipo.SALIDA,
                    canal="interno",
                    detalle=f"Reclasificado de recepcion fisica a salida (marcado por {quien} el {en}).",
                )
        self.stdout.write(self.style.SUCCESS(f"Listo: {len(remitos)} remito(s) reclasificado(s)."))
