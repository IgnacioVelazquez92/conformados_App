from django.core.management.base import BaseCommand, CommandError

from tracking.services.completar_erp import ResultadoCompletar, completar_empresa, empresas_a_procesar
from tracking.services.import_erp import ErpImportError


class Command(BaseCommand):
    help = (
        "Completa sucursal, deposito y notas de venta vacias de hojas ya importadas, consultando el ERP. "
        "Solo rellena campos vacios; no cambia estados ni crea/borra remitos."
    )

    def add_arguments(self, parser):
        parser.add_argument("--empresa", default="", help="Slug de la empresa (por defecto, todas las activas con identificador ERP).")
        parser.add_argument("--dry-run", action="store_true", help="No escribe nada; solo informa que se completaria.")
        parser.add_argument("--limit", type=int, default=0, help="Maximo de hojas a procesar por empresa.")
        parser.add_argument("--numero", default="", help="Procesar una sola hoja (ej: ER0010017635).")
        parser.add_argument("--pausa", type=float, default=0.1, help="Segundos de espera entre consultas al ERP (default 0.1).")

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        slug = (options["empresa"] or "").strip()
        empresas = list(empresas_a_procesar(slug))
        if not empresas:
            raise CommandError(
                f"No existe la empresa '{slug}'." if slug else "No hay empresas activas con identificador ERP cargado."
            )

        total = ResultadoCompletar(dry_run=dry_run)
        for empresa in empresas:
            self.stdout.write(f"Empresa: {empresa.name}")
            try:
                completar_empresa(
                    empresa,
                    dry_run=dry_run,
                    limit=options["limit"] or None,
                    numero=(options["numero"] or "").strip().upper(),
                    pausa=max(options["pausa"], 0),
                    resultado=total,
                )
            except ErpImportError as exc:
                if slug:
                    raise CommandError(str(exc))
                total.errores.append(f"{empresa.name}: {exc}")
            if total.cortado:
                break

        self._informar(total)
        if total.cortado:
            raise CommandError(f"Proceso cortado: {total.cortado} Lo ya procesado queda guardado; volve a correrlo luego.")

    def _informar(self, r: ResultadoCompletar):
        w = self.stdout.write
        w("")
        if r.dry_run:
            w(self.style.WARNING("DRY-RUN: no se escribio nada en la base de datos."))
        w(f"Hojas procesadas: {r.procesadas}")
        w(f"{'Hojas que se actualizarian' if r.dry_run else 'Hojas actualizadas'}: {r.actualizadas}")
        w(f"Sin cambios: {r.sin_cambios}")
        w(f"No encontradas en el ERP: {len(r.no_encontradas)}")
        w(f"Saltadas por formato de numero: {len(r.saltadas_formato)}")
        w(f"Con error: {len(r.errores)}")
        if r.no_encontradas:
            w("No encontradas en el ERP: " + ", ".join(r.no_encontradas))
        if r.saltadas_formato:
            w("Saltadas por formato: " + ", ".join(r.saltadas_formato))
        for linea in r.errores:
            w(self.style.ERROR(f"Error en {linea}"))
