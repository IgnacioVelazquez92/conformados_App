"""Importacion de una Hoja de Ruta consultando la API del ERP por numero de entrega reparto.

Produce el mismo dict `parsed` que `parse_hoja_ruta_pdf` / `parse_csv_file`, de modo que la
previsualizacion y la importacion (`_import_parsed_hoja`) son las mismas que las del PDF.
El tenant sale siempre de `Empresa.erp_identifier`: sin tenant configurado no se consulta nada.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from django.db import transaction

from tracking.models import Empresa, HojaRuta
from tracking.services.erp_client import (
    ErpApiAuthError,
    ErpApiConfigError,
    ErpApiError,
    ErpApiQueryError,
    ErpApiUnavailableError,
)
from tracking.services.erp_queries import buscar_hoja_por_numero, normalizar_numero_hoja
from tracking.services.import_pdf import RemitoData, _import_parsed_hoja, _normalize_value, _parse_date, _validate_parsed_hoja

logger = logging.getLogger(__name__)

ORIGEN_ERP = "el ERP (API)"


class ErpImportError(ValueError):
    """Error de importacion desde el ERP con un mensaje apto para mostrar al usuario."""


def _texto(value: Any) -> str:
    """None/NULL a cadena vacia y espacios normalizados."""
    if value is None:
        return ""
    return _normalize_value(value)


def _fecha_iso(value: Any) -> str:
    """Fecha del ERP a 'YYYY-MM-DD'; cadena vacia si falta o no se reconoce."""
    texto = _texto(value)
    if not texto:
        return ""
    try:
        return _parse_date(texto).isoformat()
    except ValueError:
        return ""


def build_parsed_from_erp_rows(filas: list[dict[str, Any]], *, nombre_empresa: str = "", numero: str = "") -> dict[str, Any]:
    """Convierte las filas de `buscar_hoja_por_numero` en el dict `parsed` (funcion pura, sin red).

    Descarta filas sin OidRemitoFiscal y deduplica por OidRemitoFiscal. No valida reglas de negocio
    de remitos (eso lo hace `_validate_parsed_hoja`).
    """
    donde = f" en {nombre_empresa}" if nombre_empresa else ""
    if not filas:
        raise ErpImportError(f"No se encontro la hoja {numero}{donde}.")

    primera = filas[0]
    try:
        oid = uuid.UUID(_texto(primera.get("OidEntregaReparto")))
    except ValueError as exc:
        raise ErpImportError("El ERP devolvio una hoja sin identificador (OID) valido.") from exc

    fecha_texto = _texto(primera.get("FechaEntregaReparto"))
    try:
        fecha = _parse_date(fecha_texto) if fecha_texto else None
    except ValueError as exc:
        raise ErpImportError(f"El ERP devolvio una fecha de hoja no reconocida: {fecha_texto}.") from exc

    remitos: list[RemitoData] = []
    vistos: set[str] = set()
    for fila in filas:
        remito_oid_texto = _texto(fila.get("OidRemitoFiscal"))
        if not remito_oid_texto:
            continue
        try:
            remito_uid = str(uuid.UUID(remito_oid_texto))
        except ValueError as exc:
            raise ErpImportError(f"Remito {_texto(fila.get('NumeroRemito')) or '?'}: OID de remito invalido en el ERP.") from exc
        if remito_uid in vistos:
            continue
        vistos.add(remito_uid)
        remitos.append(
            RemitoData(
                remito_uid=remito_uid,
                numero=_texto(fila.get("NumeroRemito")),
                cliente=_texto(fila.get("Cliente")),
                subcliente=_texto(fila.get("SubCliente")),
                direccion=_texto(fila.get("Direccion")),
                observacion=_texto(fila.get("ObservacionesRemito")),
                fecha=_fecha_iso(fila.get("FechaRemito")),
                nota_venta=_texto(fila.get("NotaVenta"))[:50],
                equipo_trabajo=_texto(fila.get("EquipoTrabajo"))[:100],
            )
        )

    if not remitos:
        raise ErpImportError(f"La hoja {_texto(primera.get('NumeroEntregaReparto')) or numero} existe en el ERP{donde} pero no tiene remitos.")

    return {
        "oid": oid,
        "estado_erp": primera.get("EstadoEntregaReparto"),
        "nro_entrega": _texto(primera.get("NumeroEntregaReparto")),
        "fecha": fecha,
        "transporte_tipo": _texto(primera.get("TipoTransporte")),
        "flete": _texto(primera.get("Flete")),
        "chofer": _texto(primera.get("Chofer")),
        "acompanante": _texto(primera.get("Acompaniante")),
        "transporte": _texto(primera.get("TransporteTercero")),
        "sucursal": _texto(primera.get("Sucursal")),
        "deposito": _texto(primera.get("Deposito")),
        "remitos": remitos,
    }


def resolver_tenant(empresa: Empresa) -> str:
    """Devuelve el tenant del ERP de la empresa (`Empresa.erp_identifier`) o falla; nunca adivina."""
    tenant = (empresa.erp_identifier or "").strip().lower()
    if not tenant:
        raise ErpImportError(
            f"La empresa {empresa.name} no tiene configurado el identificador del ERP (tenant). "
            "Pedile al administrador que lo cargue en Empresa > Identificador ERP."
        )
    return tenant


def consultar_erp(funcion, *args, contexto: str = "", **kwargs):
    """Ejecuta una consulta de `erp_queries` traduciendo todo error del ERP a `ErpImportError` legible.

    Nunca expone la API key ni el SQL. Debe llamarse FUERA de una transaccion de base de datos.
    """
    try:
        return funcion(*args, **kwargs)
    except ErpApiUnavailableError as exc:
        raise ErpImportError("El ERP no esta disponible, reintenta en unos minutos.") from exc
    except ErpApiAuthError as exc:
        raise ErpImportError(
            "La conexion con el ERP fue rechazada (credenciales o permisos de la API). Avisale al administrador."
        ) from exc
    except ErpApiConfigError as exc:
        raise ErpImportError(
            "La integracion con el ERP no esta configurada correctamente (API key o tenant). Avisale al administrador."
        ) from exc
    except ErpApiQueryError as exc:
        logger.warning("Consulta al ERP rechazada (%s): %s", contexto, exc)
        raise ErpImportError("El ERP rechazo la consulta. Reintenta o avisale al administrador.") from exc
    except ErpApiError as exc:
        logger.warning("Error del ERP (%s): %s", contexto, exc)
        raise ErpImportError("No se pudo consultar el ERP. Reintenta o avisale al administrador.") from exc


def obtener_hoja_desde_erp(empresa: Empresa, numero: str) -> dict[str, Any]:
    """Consulta el ERP segun el tenant de la empresa y devuelve el `parsed` validado.

    Todo error se traduce a `ErpImportError` con un mensaje legible (sin exponer la API key).
    """
    try:
        numero = normalizar_numero_hoja(numero)
    except ErpApiQueryError as exc:
        raise ErpImportError(str(exc)) from exc

    tenant = resolver_tenant(empresa)
    filas = consultar_erp(buscar_hoja_por_numero, tenant, numero, contexto=f"tenant={tenant}, numero={numero}")

    parsed = build_parsed_from_erp_rows(filas, nombre_empresa=empresa.name, numero=numero)
    try:
        _validate_parsed_hoja(parsed)
    except ValueError as exc:
        raise ErpImportError(str(exc)) from exc
    return parsed


@transaction.atomic
def import_hoja_desde_erp(empresa: Empresa, numero: str) -> HojaRuta:
    """Consulta el ERP e importa la hoja a `empresa` igual que el flujo PDF (sin PDF: conserva el existente)."""
    parsed = obtener_hoja_desde_erp(empresa, numero)
    return _import_parsed_hoja(parsed, None, empresa, origen=ORIGEN_ERP)
