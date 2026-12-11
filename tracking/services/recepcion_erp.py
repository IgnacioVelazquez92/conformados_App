"""Escaneo de un remito cuya hoja todavia no esta importada: lo resuelve contra el ERP.

Flujo:
1. Consulta al ERP la hoja de reparto del remito (numero u OID del remito fiscal). FUERA de la transaccion.
2. Elige la hoja (la mas reciente no anulada), valida el estado local y trae la hoja completa del ERP.
3. En UNA transaccion: importa la hoja con `_import_parsed_hoja` (origen = importacion automatica).
   `importar_remito_desde_erp` SOLO importa (no marca la salida de ningun remito); `recibir_remito_desde_erp`
   ademas marca la salida del remito escaneado en la misma transaccion. Si algo falla no queda nada a medias.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction

from tracking.models import Empresa, HojaRuta, Remito
from tracking.services.control_conformados import marcar_recepcion_fisica
from tracking.services.erp_queries import ESTADO_HOJA_ANULADA, buscar_hojas_por_remito
from tracking.services.import_erp import ErpImportError, consultar_erp, obtener_hoja_desde_erp, resolver_tenant
from tracking.services.import_pdf import _import_parsed_hoja


@dataclass
class ResultadoRecepcionErp:
    remito: Remito
    hoja: HojaRuta
    creada: bool  # True si la salida fisica se marco ahora (siempre False si solo se importo)
    hoja_existia: bool  # True si la hoja ya estaba en el sistema (abierta) y solo se actualizo
    avisos: list[str] = field(default_factory=list)


def _hojas_candidatas(filas: list[dict]) -> list[dict]:
    """Una entrada por hoja (OID en mayuscula) con numero, estado y fecha, de la mas reciente a la mas antigua."""
    hojas: dict[str, dict] = {}
    for fila in filas:
        oid = str(fila.get("OidEntregaReparto") or "").strip().upper()
        if not oid or oid in hojas:
            continue
        hojas[oid] = {
            "oid": oid,
            "numero": str(fila.get("NumeroEntregaReparto") or "").strip(),
            "estado": fila.get("EstadoEntregaReparto"),
            "fecha": str(fila.get("FechaEntregaReparto") or ""),
        }
    return sorted(hojas.values(), key=lambda h: h["fecha"], reverse=True)


def elegir_hoja(filas: list[dict]) -> tuple[dict, list[str]]:
    """Elige la hoja del remito: la mas reciente NO anulada en el ERP. Devuelve (hoja, avisos)."""
    candidatas = _hojas_candidatas(filas)
    if not candidatas:
        raise ErpImportError(
            "Este remito no está asociado a ninguna hoja de ruta en el ERP (por ejemplo, un retiro por sucursal). "
            "Por ahora los retiros no se registran desde esta pantalla."
        )
    vigentes = [h for h in candidatas if h["estado"] != ESTADO_HOJA_ANULADA]
    if not vigentes:
        numeros = ", ".join(h["numero"] or "?" for h in candidatas)
        raise ErpImportError(f"La hoja de este remito ({numeros}) está anulada en el ERP. No se importó nada: consultá con un jefe.")
    avisos = []
    if len(vigentes) > 1:
        otras = ", ".join(h["numero"] or "?" for h in vigentes[1:])
        avisos.append(
            f"El remito figura en {len(vigentes)} hojas del ERP; se usó la más reciente ({vigentes[0]['numero']}). También figura en: {otras}."
        )
    return vigentes[0], avisos


def _validar_estado_local(empresa: Empresa, hoja_erp: dict) -> HojaRuta | None:
    """Devuelve la hoja local (si existe) o None; rechaza hojas anuladas o cerradas (no se reabren)."""
    try:
        oid = uuid.UUID(hoja_erp["oid"])
    except ValueError as exc:
        raise ErpImportError("El ERP devolvió una hoja con identificador inválido.") from exc
    local = HojaRuta.objects.filter(empresa=empresa, oid=oid).first()
    if local is None:
        return None
    if local.estado == HojaRuta.Estado.ANULADA:
        raise ErpImportError(f"La hoja {local.nro_entrega} está anulada en el sistema; no se reimporta. Consultá con un jefe.")
    if local.estado == HojaRuta.Estado.CERRADA:
        raise ErpImportError(
            f"La hoja {local.nro_entrega} ya está cerrada en el sistema; no se reimporta ni se reabre. Consultá con un jefe."
        )
    return local


def importar_remito_desde_erp(
    empresa: Empresa, user: User, *, numero: str = "", remito_uid: str = "", observacion: str = "", marcar: bool = False
) -> ResultadoRecepcionErp:
    """Busca el remito en el ERP e importa su hoja completa. Con `marcar=True` tambien marca la salida del remito.

    Por defecto NO marca la salida de ningun remito (el operador la confirma despues). Levanta `ErpImportError`.
    """
    tenant = resolver_tenant(empresa)
    filas = consultar_erp(
        buscar_hojas_por_remito,
        tenant,
        numero=numero,
        oid=remito_uid,
        contexto=f"tenant={tenant}, remito={numero or remito_uid}",
    )
    hoja_erp, avisos = elegir_hoja(filas)
    hoja_local = _validar_estado_local(empresa, hoja_erp)

    # Segunda consulta (hoja completa), tambien fuera de la transaccion de base.
    parsed = obtener_hoja_desde_erp(empresa, hoja_erp["numero"])
    if parsed["oid"] != uuid.UUID(hoja_erp["oid"]):
        raise ErpImportError("El ERP devolvió una hoja distinta a la esperada. Reintentá o avisale al administrador.")
    clave_uid = (remito_uid or "").strip().lower()
    coincide = [r for r in parsed["remitos"] if (clave_uid and r.remito_uid.lower() == clave_uid) or (not clave_uid and r.numero == numero)]
    if not coincide:
        raise ErpImportError(f"El remito no figura en la hoja {parsed['nro_entrega']} según el ERP. Avisale al administrador.")
    remito_uid_real = coincide[0].remito_uid

    quien = user.get_username()
    origen = f"el ERP (importacion automatica al escanear el remito {coincide[0].numero}, usuario {quien})"
    creada = False
    try:
        with transaction.atomic():
            hoja = _import_parsed_hoja(parsed, None, empresa, origen=origen)
            remito = Remito.objects.select_related("hoja_ruta", "recepcion_fisica_por").get(
                hoja_ruta=hoja, empresa=empresa, remito_uid=remito_uid_real
            )
            if marcar:
                remito, creada = marcar_recepcion_fisica(remito=remito, user=user, observacion=observacion)
    except IntegrityError as exc:
        raise ErpImportError("Otra persona está importando la misma hoja. Volvé a escanear el remito.") from exc
    except ValueError as exc:  # p. ej. hoja anulada en el medio
        raise ErpImportError(str(exc)) from exc
    return ResultadoRecepcionErp(remito=remito, hoja=hoja, creada=creada, hoja_existia=hoja_local is not None, avisos=avisos)


def recibir_remito_desde_erp(
    empresa: Empresa, user: User, *, numero: str = "", remito_uid: str = "", observacion: str = ""
) -> ResultadoRecepcionErp:
    """Importa la hoja del remito desde el ERP y marca su salida en el mismo paso (todo o nada)."""
    return importar_remito_desde_erp(empresa, user, numero=numero, remito_uid=remito_uid, observacion=observacion, marcar=True)
