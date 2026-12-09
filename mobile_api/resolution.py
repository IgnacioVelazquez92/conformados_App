"""Resolucion de documentos, sin registrar recepcion fisica ni hacer llamadas bajo locks."""
import uuid

from django.db import transaction
from rest_framework.exceptions import APIException, NotFound, ValidationError

from tracking.models import Empresa, EventoTrazabilidad, HojaRuta, Remito
from tracking.services.erp_client import ErpApiError, ErpApiUnavailableError, ErpApiQueryError
from tracking.services.erp_queries import buscar_hojas_por_remito, normalizar_clave_remito
from tracking.services.import_erp import ErpImportError, obtener_hoja_desde_erp, resolver_tenant
from tracking.services.import_pdf import _import_parsed_hoja, _validate_parsed_hoja
from tracking.services.recepcion_erp import _hojas_candidatas


class Conflicto(APIException):
    status_code = 409
    default_detail = "La operacion requiere confirmacion."


class ErpNoDisponible(APIException):
    status_code = 503
    default_detail = "No pudimos consultar el ERP. Reintenta; no significa que el remito no exista."


def empresa_activa(slug):
    try:
        return Empresa.objects.get(slug=slug, active=True)
    except Empresa.DoesNotExist:
        raise NotFound("Empresa no disponible.")


def validar_abierta(hoja):
    if hoja.estado != HojaRuta.Estado.ABIERTA:
        raise Conflicto(f"La hoja esta {hoja.get_estado_display().lower()} y no acepta cargas.")


def elegir_candidata(candidatas, oid=None):
    if oid:
        candidatas = [h for h in candidatas if str(h["oid"]).lower() == str(oid).lower()]
    if not candidatas:
        raise NotFound("No se encontro una hoja vigente para este remito. Los retiros sin hoja quedan fuera del prototipo.")
    if len(candidatas) > 1:
        raise Conflicto({"detail": "El remito figura en varias hojas. Elegi la que corresponde.", "hojas": candidatas})
    return candidatas[0]


def _importar(empresa, parsed):
    if str(parsed.get("estado_erp")) == "3":
        raise Conflicto("La hoja esta anulada en el ERP.")
    try:
        _validate_parsed_hoja(parsed)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    with transaction.atomic():
        # Serializa importaciones de la misma empresa; el cierre no puede ser pisado.
        Empresa.objects.select_for_update().get(pk=empresa.pk)
        local = HojaRuta.objects.select_for_update().filter(empresa=empresa, oid=parsed["oid"]).first()
        if local:
            validar_abierta(local)
        return _import_parsed_hoja(parsed, None, empresa, origen="ERP desde app Android")


def _consultar_hoja(empresa, numero):
    try:
        return obtener_hoja_desde_erp(empresa, numero)
    except ErpImportError as exc:
        if isinstance(exc.__cause__, ErpApiUnavailableError):
            raise ErpNoDisponible() from exc
        raise ValidationError(str(exc)) from exc


def resolver_remito(*, empresa, codigo, hoja_oid=None):
    codigo = codigo.strip()
    try:
        uid = str(uuid.UUID(codigo))
    except ValueError:
        uid = ""
    numero = codigo
    if not uid:
        digits = codigo.replace("-", "")
        if digits.isascii() and digits.isdigit() and len(digits) == 13:
            numero = digits[:5] + "-" + digits[5:]
    try:
        normalizar_clave_remito(oid=uid, numero=numero)
    except ErpApiQueryError as exc:
        raise ValidationError(str(exc)) from exc
    locales = Remito.objects.select_related("hoja_ruta", "empresa").filter(empresa=empresa)
    locales = locales.filter(remito_uid__iexact=uid) if uid else locales.filter(numero=numero)
    if hoja_oid:
        locales = locales.filter(hoja_ruta__oid=hoja_oid)
    encontrados = list(locales)
    if encontrados:
        elegida = elegir_candidata([
            {"oid": str(r.hoja_ruta.oid), "numero": r.hoja_ruta.nro_entrega} for r in encontrados
        ], hoja_oid)
        remito = next(r for r in encontrados if str(r.hoja_ruta.oid) == str(elegida["oid"]))
        validar_abierta(remito.hoja_ruta)
        return remito, "local"
    try:
        tenant = resolver_tenant(empresa)
        filas = buscar_hojas_por_remito(tenant, oid=uid, numero=numero)
    except ErpApiUnavailableError as exc:
        raise ErpNoDisponible() from exc
    except (ErpApiError, ErpImportError) as exc:
        raise ValidationError("No pudimos verificar el remito en el ERP. Reintenta o avisa al administrador.") from exc
    candidatas = [h for h in _hojas_candidatas(filas) if str(h["estado"]) != "3"]
    elegida = elegir_candidata(candidatas, hoja_oid)
    parsed = _consultar_hoja(empresa, elegida["numero"])
    if str(parsed["oid"]).lower() != elegida["oid"].lower():
        raise ValidationError("El ERP devolvio una hoja distinta. Reintenta.")
    matches = [r for r in parsed["remitos"] if (uid and r.remito_uid.lower() == uid.lower()) or (not uid and r.numero == numero)]
    if len(matches) != 1:
        raise ValidationError("No pudimos verificar el remito dentro de su hoja.")
    hoja = _importar(empresa, parsed)
    return hoja.remitos.select_related("hoja_ruta", "empresa").get(remito_uid=matches[0].remito_uid), "erp"


def resolver_hoja(*, empresa, codigo):
    codigo = codigo.strip()
    try:
        oid = uuid.UUID(codigo)
    except ValueError:
        oid = None
    qs = HojaRuta.objects.filter(empresa=empresa)
    hoja = qs.filter(oid=oid).first() if oid else qs.filter(nro_entrega__iexact=codigo).first()
    if hoja is None:
        if oid:
            from tracking.services.erp_queries import buscar_hoja_por_oid
            from tracking.services.import_erp import build_parsed_from_erp_rows
            try:
                filas = buscar_hoja_por_oid(resolver_tenant(empresa), str(oid))
                if not filas:
                    raise NotFound("La hoja no existe en el ERP.")
                parsed = build_parsed_from_erp_rows(filas)
            except ErpApiUnavailableError as exc:
                raise ErpNoDisponible() from exc
            except (ErpApiError, ErpImportError) as exc:
                raise ValidationError("No pudimos verificar la hoja en el ERP.") from exc
        else:
            parsed = _consultar_hoja(empresa, codigo)
        hoja = _importar(empresa, parsed)
    validar_abierta(hoja)
    return hoja


def registrar_apertura(hoja, dispositivo, remito=None):
    EventoTrazabilidad.objects.create(
        empresa=hoja.empresa, hoja_ruta=hoja, remito=remito,
        tipo=EventoTrazabilidad.Tipo.APERTURA_LINK, canal="logistica",
        detalle=f"Consulta desde app Android; dispositivo {dispositivo.install_id}.",
    )
