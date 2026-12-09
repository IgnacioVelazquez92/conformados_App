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


def _clave_remito(codigo):
    """Devuelve (uid, numero) normalizados y validados para buscar un remito."""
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
    return uid, numero


def resolver_remito(*, empresa, codigo, hoja_oid=None):
    uid, numero = _clave_remito(codigo)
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


def _opcion(empresa, hoja_oid, hoja_numero):
    return {"oid": str(hoja_oid), "numero": hoja_numero, "empresa": empresa.slug, "empresa_nombre": empresa.name}


def _unica_o_conflicto(opciones, hoja_oid, mensaje):
    """Una sola coincidencia resuelve; varias piden elegir; ninguna es 404."""
    if hoja_oid:
        opciones = [o for o in opciones if o["oid"].lower() == str(hoja_oid).lower()]
    if not opciones:
        return None
    if len(opciones) > 1:
        raise Conflicto({"detail": mensaje, "hojas": opciones})
    return opciones[0]


def resolver_remito_global(*, codigo, hoja_oid=None):
    """Busca el remito en todas las empresas activas; la empresa sale del documento hallado."""
    uid, numero = _clave_remito(codigo)
    empresas = list(Empresa.objects.filter(active=True).order_by("name"))
    locales = Remito.objects.select_related("hoja_ruta", "empresa").filter(empresa__in=empresas)
    locales = locales.filter(remito_uid__iexact=uid) if uid else locales.filter(numero=numero)
    opciones = {(r.empresa_id, str(r.hoja_ruta.oid)): _opcion(r.empresa, r.hoja_ruta.oid, r.hoja_ruta.nro_entrega) for r in locales}
    mensaje = "El remito figura en mas de una hoja o empresa. Elegi la que corresponde."
    elegida = _unica_o_conflicto(list(opciones.values()), hoja_oid, mensaje)
    if elegida is None and opciones:
        raise NotFound("No se encontro una hoja vigente para este remito.")
    if elegida is None:
        # Sin datos locales: consulta el ERP de cada empresa sin importar nada hasta saber cual es.
        remotas, caidas = [], 0
        for empresa in empresas:
            try:
                filas = buscar_hojas_por_remito(resolver_tenant(empresa), oid=uid, numero=numero)
            except ErpApiUnavailableError:
                caidas += 1
                continue
            except (ErpApiError, ErpImportError):
                continue
            remotas += [_opcion(empresa, h["oid"], h["numero"]) for h in _hojas_candidatas(filas) if str(h["estado"]) != "3"]
        elegida = _unica_o_conflicto(remotas, hoja_oid, mensaje)
        if elegida is None:
            if caidas:
                raise ErpNoDisponible()
            raise NotFound("No se encontro una hoja vigente para este remito. Los retiros sin hoja quedan fuera del prototipo.")
    empresa = next(e for e in empresas if e.slug == elegida["empresa"])
    return resolver_remito(empresa=empresa, codigo=codigo, hoja_oid=elegida["oid"])


def resolver_hoja_global(*, codigo, hoja_oid=None):
    """Abre una hoja por OID o numero de entrega en cualquier empresa activa."""
    codigo = codigo.strip()
    try:
        oid = uuid.UUID(codigo)
    except ValueError:
        oid = None
    empresas = list(Empresa.objects.filter(active=True).order_by("name"))
    qs = HojaRuta.objects.select_related("empresa").filter(empresa__in=empresas)
    locales = list(qs.filter(oid=oid) if oid else qs.filter(nro_entrega__iexact=codigo))
    mensaje = "El numero figura en mas de una empresa. Elegi la que corresponde."
    elegida = _unica_o_conflicto([_opcion(h.empresa, h.oid, h.nro_entrega) for h in locales], hoja_oid, mensaje)
    if elegida is None and locales:
        raise NotFound("No se encontro la hoja.")
    if elegida is None:
        from tracking.services.erp_queries import buscar_hoja_por_oid
        from tracking.services.import_erp import build_parsed_from_erp_rows
        remotas, caidas = [], 0
        for empresa in empresas:
            try:
                if oid:
                    filas = buscar_hoja_por_oid(resolver_tenant(empresa), str(oid))
                    parsed = build_parsed_from_erp_rows(filas) if filas else None
                else:
                    parsed = _consultar_hoja(empresa, codigo)
            except (ErpApiUnavailableError, ErpNoDisponible):
                caidas += 1
                continue
            except (ErpApiError, ErpImportError, ValidationError):
                continue
            if parsed:
                remotas.append((empresa, parsed))
        opciones = [_opcion(e, p["oid"], p.get("nro_entrega") or codigo) for e, p in remotas]
        elegida = _unica_o_conflicto(opciones, hoja_oid, mensaje)
        if elegida is None:
            if caidas:
                raise ErpNoDisponible()
            raise NotFound("La hoja no existe en el ERP.")
        empresa, parsed = next((e, p) for e, p in remotas if e.slug == elegida["empresa"] and str(p["oid"]).lower() == elegida["oid"].lower())
        hoja = _importar(empresa, parsed)
    else:
        hoja = next(h for h in locales if h.empresa.slug == elegida["empresa"] and str(h.oid).lower() == elegida["oid"].lower())
    validar_abierta(hoja)
    return hoja
