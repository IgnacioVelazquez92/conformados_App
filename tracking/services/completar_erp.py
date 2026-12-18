"""Completa datos faltantes de hojas ya importadas consultando el ERP (comando `completar_datos_erp`).

Solo rellena campos VACIOS: `HojaRuta.sucursal`, `HojaRuta.deposito`, `Remito.nota_venta` y `Remito.equipo_trabajo`. Nunca pisa valores
cargados, no cambia el estado de la hoja, no crea ni borra remitos y no toca recepcion fisica ni evidencias.
Las consultas al ERP se hacen fuera de la transaccion; cada hoja se actualiza en su propia transaccion.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Exists, OuterRef, Q, QuerySet

from tracking.models import Empresa, EventoTrazabilidad, HojaRuta, Remito
from tracking.services.erp_client import ErpApiAuthError, ErpApiConfigError, ErpApiUnavailableError
from tracking.services.erp_queries import ErpApiQueryError, buscar_hoja_por_numero, normalizar_numero_hoja
from tracking.services.import_erp import ErpImportError, build_parsed_from_erp_rows, consultar_erp, resolver_tenant

logger = logging.getLogger(__name__)

# Fallas que cortan todo el proceso (no tiene sentido seguir consultando).
_ERRORES_FATALES = (ErpApiUnavailableError, ErpApiAuthError, ErpApiConfigError)


class ErpNoDisponibleError(Exception):
    """El ERP no responde o la configuracion/credenciales no sirven: se corta el proceso."""


@dataclass
class ResultadoCompletar:
    dry_run: bool = False
    procesadas: int = 0
    actualizadas: int = 0
    sin_cambios: int = 0
    no_encontradas: list[str] = field(default_factory=list)
    saltadas_formato: list[str] = field(default_factory=list)
    errores: list[str] = field(default_factory=list)  # "ER...: mensaje"
    cortado: str = ""  # mensaje si el ERP dejo de estar disponible
    ultimo_pk: int = 0  # pk de la ultima hoja procesada (cursor de la tarea en segundo plano)


def hojas_a_completar(empresa: Empresa, numero: str = "", desde_pk: int | None = None) -> QuerySet[HojaRuta]:
    """Hojas de la empresa con sucursal/deposito vacios o algun remito sin nota de venta (incluye anuladas).

    Con `desde_pk` (tarea en segundo plano) solo devuelve hojas con pk mayor, ordenadas por pk: asi la tarea no vuelve a
    procesar hojas que el ERP tampoco tiene completas.
    """
    remito_sin_nv = Remito.objects.filter(hoja_ruta=OuterRef("pk")).filter(Q(nota_venta="") | Q(equipo_trabajo=""))
    qs = HojaRuta.objects.filter(empresa=empresa).filter(Q(sucursal="") | Q(deposito="") | Exists(remito_sin_nv))
    if numero:
        qs = qs.filter(nro_entrega__iexact=numero)
    if desde_pk is not None:
        return qs.filter(pk__gt=desde_pk).order_by("pk")
    return qs.order_by("fecha", "pk")


def _calcular_cambios(hoja: HojaRuta, parsed: dict) -> tuple[dict, dict, dict]:
    """(campos de hoja, {remito.pk: nota_venta}, {remito.pk: equipo_trabajo}) solo para valores hoy vacios."""
    campos = {}
    for nombre in ("sucursal", "deposito"):
        nuevo = (parsed.get(nombre) or "").strip()
        if nuevo and not getattr(hoja, nombre):
            campos[nombre] = nuevo[:120]

    por_uid = {}
    por_numero = {}
    eq_uid = {}
    eq_numero = {}
    for r in parsed["remitos"]:
        if r.nota_venta:
            por_uid[r.remito_uid.lower()] = r.nota_venta
            por_numero.setdefault(r.numero, r.nota_venta)
        if r.equipo_trabajo:
            eq_uid[r.remito_uid.lower()] = r.equipo_trabajo
            eq_numero.setdefault(r.numero, r.equipo_trabajo)
    notas = {}
    equipos = {}
    for remito in hoja.remitos.filter(Q(nota_venta="") | Q(equipo_trabajo="")):
        uid = (remito.remito_uid or "").lower()
        if not remito.nota_venta:
            nv = por_uid.get(uid) or por_numero.get(remito.numero)
            if nv:
                notas[remito.pk] = nv[:50]
        if not remito.equipo_trabajo:
            eq = eq_uid.get(uid) or eq_numero.get(remito.numero)
            if eq:
                equipos[remito.pk] = eq[:100]
    return campos, notas, equipos


def _aplicar(hoja: HojaRuta, campos: dict, notas: dict, equipos: dict | None = None) -> bool:
    """Aplica los cambios en una transaccion; vuelve a validar que sigan vacios. True si modifico algo."""
    with transaction.atomic():
        actualizada = False
        detalle_partes = []
        for nombre, valor in campos.items():
            if HojaRuta.objects.filter(pk=hoja.pk, **{nombre: ""}).update(**{nombre: valor}):
                actualizada = True
                detalle_partes.append("sucursal" if nombre == "sucursal" else "depósito")
        cantidad_nv = 0
        for pk, nv in notas.items():
            cantidad_nv += Remito.objects.filter(pk=pk, hoja_ruta=hoja, nota_venta="").update(nota_venta=nv)
        if cantidad_nv:
            actualizada = True
            detalle_partes.append(f"{cantidad_nv} notas de venta")
        cantidad_eq = 0
        for pk, eq in (equipos or {}).items():
            cantidad_eq += Remito.objects.filter(pk=pk, hoja_ruta=hoja, equipo_trabajo="").update(equipo_trabajo=eq)
        if cantidad_eq:
            actualizada = True
            detalle_partes.append(f"{cantidad_eq} equipos de trabajo")
        if actualizada:
            EventoTrazabilidad.objects.create(
                hoja_ruta=hoja,
                empresa=hoja.empresa,
                tipo=EventoTrazabilidad.Tipo.IMPORTACION,
                canal="interno",
                detalle="Datos completados desde el ERP (comando): " + ", ".join(detalle_partes),
            )
        return actualizada


def completar_empresa(
    empresa: Empresa,
    *,
    dry_run: bool = False,
    limit: int | None = None,
    numero: str = "",
    pausa: float = 0.1,
    desde_pk: int | None = None,
    resultado: ResultadoCompletar | None = None,
) -> ResultadoCompletar:
    """Procesa las hojas de una empresa. Levanta ErpImportError si falta el tenant de la empresa.

    Si el ERP no esta disponible corta y deja el mensaje en `resultado.cortado`.
    """
    resultado = resultado or ResultadoCompletar(dry_run=dry_run)
    tenant = resolver_tenant(empresa)
    qs = hojas_a_completar(empresa, numero, desde_pk)
    if limit:
        qs = qs[:limit]

    for hoja in list(qs):
        resultado.procesadas += 1
        resultado.ultimo_pk = hoja.pk
        try:
            nro = normalizar_numero_hoja(hoja.nro_entrega)
        except ErpApiQueryError:
            resultado.saltadas_formato.append(hoja.nro_entrega)
            continue

        if pausa and resultado.procesadas > 1:
            time.sleep(pausa)
        try:
            filas = consultar_erp(buscar_hoja_por_numero, tenant, nro, contexto=f"completar tenant={tenant}, numero={nro}")
        except ErpImportError as exc:
            if isinstance(exc.__cause__, _ERRORES_FATALES):
                resultado.cortado = str(exc)
                return resultado
            resultado.errores.append(f"{nro}: {exc}")
            continue

        if not filas:
            resultado.no_encontradas.append(nro)
            continue
        try:
            parsed = build_parsed_from_erp_rows(filas, nombre_empresa=empresa.name, numero=nro)
            campos, notas, equipos = _calcular_cambios(hoja, parsed)
            if not campos and not notas and not equipos:
                resultado.sin_cambios += 1
            elif dry_run:
                resultado.actualizadas += 1
            elif _aplicar(hoja, campos, notas, equipos):
                resultado.actualizadas += 1
            else:
                resultado.sin_cambios += 1
        except Exception as exc:  # un error en una hoja no frena las demas
            logger.exception("Error completando la hoja %s", nro)
            resultado.errores.append(f"{nro}: {exc}")
    return resultado


def empresas_a_procesar(slug: str = "") -> QuerySet[Empresa]:
    """Empresa pedida por slug o todas las activas con `erp_identifier` cargado."""
    qs = Empresa.objects.all()
    if slug:
        return qs.filter(slug=slug)
    return qs.filter(active=True).exclude(erp_identifier="")
