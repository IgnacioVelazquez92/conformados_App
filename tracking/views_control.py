"""Vistas HTTP delgadas del modulo Control de conformados (la logica vive en services/control_conformados.py)."""

from __future__ import annotations

import logging
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .models import Empresa, Remito
from .services.authz import (
    can_audit_remitos,
    can_completar_datos_erp,
    can_recepcion_fisica,
    can_revertir_recepcion,
    can_ver_conformado_digital,
    can_ver_control_conformados,
    can_ver_torre,
)
from .services.control_conformados import (
    ALERTA_FILTROS,
    DIGITAL_FILTROS,
    TRANSPORTE_FILTROS,
    FISICO_FILTROS,
    FISICO_TODOS,
    ControlConformadosError,
    FiltrosControl,
    armar_fila,
    buscar_remito_en_empresa,
    marcar_recepcion_fisica,
    remitos_de_control,
    revertir_recepcion_fisica,
    sucursales_de_empresa,
)
from .services.completar_erp import completar_empresa, hojas_a_completar
from .services.control_export import XLSX_CONTENT_TYPE, exportar_remitos_excel
from .services.import_erp import ErpImportError
from .services.recepcion_erp import recibir_remito_desde_erp
from .services.torre_control import calcular_torre, filtros_torre_desde_querydict, remitos_torre
from .views import OID_PATTERN, _check_rate_limit, _empresas_context, _extract_remito_oid_from_qr, _format_manual_remito

logger = logging.getLogger(__name__)

PAGE_SIZE = 25
LOTE_COMPLETAR_ERP = 40  # hojas por click: evita pasar el timeout del servidor web


def _empresa_activa_o_none(request: HttpRequest) -> Empresa | None:
    return _empresas_context(request)["empresa_activa"]


def _destino_seguro(request: HttpRequest, default: str) -> str:
    destino = request.POST.get("next", "")
    if destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return destino
    return default


def _resolver_codigo(raw: str) -> dict[str, str]:
    """Interpreta lo escaneado/escrito: QR con OID del remito o numero 00009-00022221 (reusa views.py)."""
    texto = (raw or "").strip()
    if not texto:
        raise ControlConformadosError("Escanea el remito o escribi su numero (formato 00009-00022221).")
    oid = _extract_remito_oid_from_qr(texto)
    if OID_PATTERN.fullmatch(oid):
        return {"remito_uid": oid}
    try:
        return {"numero": _format_manual_remito(texto)}
    except ValueError as exc:
        raise ControlConformadosError(str(exc)) from exc


def _contexto_permisos(user) -> dict[str, bool]:
    return {
        "puede_marcar": can_recepcion_fisica(user),
        "puede_revertir": can_revertir_recepcion(user),
        "puede_ver_digital": can_ver_conformado_digital(user),
        "puede_auditar": can_audit_remitos(user),
        "puede_ver_torre": can_ver_torre(user),
    }


@login_required
def control_conformados(request: HttpRequest) -> HttpResponse:
    """Bandeja de todos los remitos de la empresa activa con conformado fisico, digital y alerta."""
    if not can_ver_control_conformados(request.user):
        messages.error(request, "No tenes permisos para ver el control de conformados.")
        return redirect("panel-home")
    empresa = _empresa_activa_o_none(request)
    if not empresa:
        messages.error(request, "No hay empresa activa. Seleccioná una empresa desde el menú.")
        return redirect("panel-home")

    hoy = timezone.localdate()
    filtros = FiltrosControl.desde_querydict(request.GET)
    paginator = Paginator(remitos_de_control(empresa, filtros, hoy=hoy), PAGE_SIZE)
    page_obj = paginator.get_page(request.GET.get("page"))
    filas = [armar_fila(remito, empresa, hoy) for remito in page_obj.object_list]

    params = request.GET.copy()
    params.pop("page", None)
    context = {
        "empresa": empresa,
        "filas": filas,
        "page_obj": page_obj,
        "total": paginator.count,
        "filtros": filtros,
        "fisico_choices": FISICO_FILTROS,
        "digital_choices": DIGITAL_FILTROS,
        "alerta_choices": ALERTA_FILTROS,
        "sucursales": sucursales_de_empresa(empresa),
        "querystring": params.urlencode(),
        "next_url": request.get_full_path(),
    }
    context.update(_contexto_permisos(request.user))
    return render(request, "tracking/control_conformados.html", context)


def _texto_filtros_bandeja(filtros: FiltrosControl) -> str:
    fisico = dict(FISICO_FILTROS).get(filtros.fisico, filtros.fisico)
    digital = dict(DIGITAL_FILTROS).get(filtros.digital, "Todos") if filtros.digital else "Todos"
    alerta = dict(ALERTA_FILTROS).get(filtros.alerta, "Todas") if filtros.alerta else "Todas"
    return f"fisico={fisico}; digital={digital}; alerta={alerta}; sucursal={filtros.sucursal or 'Todas'}; busqueda={filtros.q or '-'}"


def _respuesta_excel(contenido: bytes, nombre: str) -> HttpResponse:
    response = HttpResponse(contenido, content_type=XLSX_CONTENT_TYPE)
    response["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return response


@login_required
def control_exportar_excel(request: HttpRequest) -> HttpResponse:
    """Exporta a Excel la bandeja con los mismos filtros activos (mismo permiso y empresa que la bandeja)."""
    if not can_ver_control_conformados(request.user):
        messages.error(request, "No tenes permisos para ver el control de conformados.")
        return redirect("panel-home")
    empresa = _empresa_activa_o_none(request)
    if not empresa:
        messages.error(request, "No hay empresa activa. Seleccioná una empresa desde el menú.")
        return redirect("panel-home")
    hoy = timezone.localdate()
    filtros = FiltrosControl.desde_querydict(request.GET)
    contenido = exportar_remitos_excel(
        remitos_de_control(empresa, filtros, hoy=hoy),
        empresa,
        hoy=hoy,
        titulo="Control de conformados",
        filtros_texto=_texto_filtros_bandeja(filtros),
    )
    return _respuesta_excel(contenido, f"control-conformados-{empresa.slug}-{hoy:%Y%m%d}.xlsx")


def _empresa_para_torre(request: HttpRequest):
    """Devuelve (empresa, redireccion): valida el permiso `can_ver_torre` y la empresa activa."""
    if not can_ver_torre(request.user):
        messages.error(request, "No tenes permisos para ver la torre de control.")
        return None, redirect("panel-home")
    empresa = _empresa_activa_o_none(request)
    if not empresa:
        messages.error(request, "No hay empresa activa. Seleccioná una empresa desde el menú.")
        return None, redirect("panel-home")
    return empresa, None


@login_required
def control_torre(request: HttpRequest) -> HttpResponse:
    """Torre de control (jefatura): KPIs, volumen por mes, sucursales y desempeno por transporte."""
    empresa, redireccion = _empresa_para_torre(request)
    if redireccion:
        return redireccion
    hoy = timezone.localdate()
    filtros = filtros_torre_desde_querydict(request.GET, hoy)
    params = {k: v for k, v in (("desde", filtros.desde), ("hasta", filtros.hasta)) if v}
    params.update({k: v for k, v in (("sucursal", filtros.sucursal), ("transporte", filtros.transporte), ("fisico", filtros.fisico)) if v})
    context = {
        "empresa": empresa,
        "filtros": filtros,
        "torre": calcular_torre(empresa, filtros, hoy),
        "fisico_choices": FISICO_FILTROS,
        "transporte_choices": TRANSPORTE_FILTROS,
        "sucursales": sucursales_de_empresa(empresa),
        "querystring": urlencode(params),
        "hoy": hoy,
        "puede_completar_erp": can_completar_datos_erp(request.user),
        "lote_completar_erp": LOTE_COMPLETAR_ERP,
    }
    if context["puede_completar_erp"]:
        context["pendientes_erp"] = hojas_a_completar(empresa).count()
    return render(request, "tracking/control_torre.html", context)


@login_required
@require_POST
def control_torre_completar_erp(request: HttpRequest) -> HttpResponse:
    """Completa sucursal, deposito y nota de venta vacios desde el ERP, por lotes (se vuelve a presionar hasta terminar)."""
    destino = _destino_seguro(request, reverse("panel-control-torre"))
    if not can_completar_datos_erp(request.user):
        messages.error(request, "No tenes permisos para completar datos desde el ERP.")
        return redirect("panel-home")
    empresa = _empresa_activa_o_none(request)
    if not empresa:
        messages.error(request, "No hay empresa activa. Seleccioná una empresa desde el menú.")
        return redirect("panel-home")

    clave = f"completar_erp_cursor_{empresa.pk}"
    cursor = int(request.session.get(clave, 0) or 0)
    try:
        resultado = completar_empresa(empresa, limit=LOTE_COMPLETAR_ERP, pausa=0.05, desde_pk=cursor)
    except ErpImportError as exc:
        messages.error(request, f"No se pudo consultar el ERP: {exc}")
        return redirect(destino)
    except Exception:  # el ERP o su configuracion nunca deben terminar en un 500
        logger.exception("Error completando datos desde el ERP (empresa=%s)", empresa.slug)
        messages.error(request, "Ocurrió un error inesperado al consultar el ERP. Reintentá en unos minutos.")
        return redirect(destino)

    if resultado.cortado:
        messages.error(request, f"El ERP no está disponible o falta su configuración: {resultado.cortado}. Lo ya procesado quedó guardado.")
        if resultado.ultimo_pk:
            request.session[clave] = max(cursor, resultado.ultimo_pk - 1)
        return redirect(destino)

    faltan = hojas_a_completar(empresa, desde_pk=resultado.ultimo_pk).count() if resultado.ultimo_pk else 0
    if faltan:
        request.session[clave] = resultado.ultimo_pk
    else:
        request.session.pop(clave, None)
    omitidas = len(resultado.no_encontradas) + len(resultado.saltadas_formato)
    messages.success(
        request,
        f"Se revisaron {resultado.procesadas} hojas: {resultado.actualizadas} completadas, {resultado.sin_cambios} sin cambios"
        f", {omitidas} salteadas, {len(resultado.errores)} con error.",
    )
    if resultado.errores:
        messages.warning(request, "Con error: " + "; ".join(resultado.errores[:3]) + ("…" if len(resultado.errores) > 3 else ""))
    if faltan:
        messages.info(request, f"Faltan revisar {faltan} hojas: volvé a presionar «Completar datos del ERP».")
    else:
        messages.info(request, "Recorrido terminado. Las hojas que sigan sin dato no lo tienen cargado en el ERP.")
    return redirect(destino)


@login_required
def control_torre_exportar(request: HttpRequest) -> HttpResponse:
    """Exporta a Excel el detalle de remitos de la Torre con los mismos filtros (reutiliza la exportacion de la bandeja)."""
    empresa, redireccion = _empresa_para_torre(request)
    if redireccion:
        return redireccion
    hoy = timezone.localdate()
    filtros = filtros_torre_desde_querydict(request.GET, hoy)
    texto = (
        f"despacho {filtros.desde or 'sin inicio'} a {filtros.hasta or 'sin fin'}; sucursal={filtros.sucursal or 'Todas'}; "
        f"transporte={dict(TRANSPORTE_FILTROS).get(filtros.transporte, 'Todos')}; fisico={dict(FISICO_FILTROS).get(filtros.fisico)}"
    )
    contenido = exportar_remitos_excel(
        remitos_torre(empresa, filtros, hoy), empresa, hoy=hoy, titulo="Torre de control de conformados", filtros_texto=texto
    )
    return _respuesta_excel(contenido, f"torre-control-{empresa.slug}-{hoy:%Y%m%d}.xlsx")


@login_required
def control_recepcion(request: HttpRequest) -> HttpResponse:
    """Pantalla del operador: escanear/escribir el remito que volvio y marcarlo como recibido."""
    if not can_recepcion_fisica(request.user):
        messages.error(request, "No tenes permisos para registrar la recepcion fisica de remitos.")
        return redirect("panel-home")
    empresa = _empresa_activa_o_none(request)
    if not empresa:
        messages.error(request, "No hay empresa activa. Seleccioná una empresa desde el menú.")
        return redirect("panel-home")

    hoy = timezone.localdate()
    resultado = None
    codigo = ""
    if request.method == "POST":
        codigo = request.POST.get("codigo", "")
        observacion = request.POST.get("observacion", "")
        try:
            criterio = _resolver_codigo(codigo)
            remito, coincidencias = buscar_remito_en_empresa(empresa, **criterio)
            if remito is None:
                if "numero" in criterio:
                    # Algunos codigos de barras no son el numero fiscal: ultimo intento por OID/uid exacto.
                    remito, coincidencias = buscar_remito_en_empresa(empresa, remito_uid=codigo.strip()[:120])
            if remito is None:
                resultado = _recibir_desde_erp(request, empresa, criterio, observacion, hoy)
                if resultado["tipo"] in ("recibido", "ya_recibido"):
                    codigo = ""
            else:
                remito, creada = marcar_recepcion_fisica(remito=remito, user=request.user, observacion=observacion)
                resultado = {
                    "tipo": "recibido" if creada else "ya_recibido",
                    "fila": armar_fila(_con_digital(empresa, remito), empresa, hoy),
                    "coincidencias": coincidencias,
                }
                codigo = ""
        except ControlConformadosError as exc:
            resultado = {"tipo": "error", "mensaje": str(exc)}

    ultimos = list(
        Remito.objects.filter(empresa=empresa, recepcion_fisica_por=request.user, recepcion_fisica_at__isnull=False)
        .select_related("hoja_ruta")
        .order_by("-recepcion_fisica_at")[:10]
    )
    context = {"empresa": empresa, "resultado": resultado, "codigo": codigo, "ultimos": ultimos, "next_url": request.path}
    context.update(_contexto_permisos(request.user))
    return render(request, "tracking/control_recepcion.html", context)


def _recibir_desde_erp(request: HttpRequest, empresa: Empresa, criterio: dict[str, str], observacion: str, hoy) -> dict:
    """El remito no esta en la empresa: lo busca en el ERP, importa su hoja y lo marca recibido (un solo paso)."""
    if not (empresa.erp_identifier or "").strip():
        return {
            "tipo": "no_encontrado",
            "mensaje": (
                f"El remito no está cargado en {empresa.name}. Importá primero su hoja de ruta "
                "(la búsqueda automática en el ERP no está configurada para esta empresa)."
            ),
        }
    try:
        _check_rate_limit(
            key=f"rate:erp_lookup:{request.user.pk}",
            limit=settings.ERP_LOOKUP_RATE_LIMIT_COUNT,
            window_seconds=settings.ERP_LOOKUP_RATE_LIMIT_WINDOW_SECONDS,
        )
    except ValueError as exc:
        return {"tipo": "error", "mensaje": f"Demasiadas busquedas en el ERP seguidas. {exc}"}
    try:
        res = recibir_remito_desde_erp(empresa, request.user, observacion=observacion, **criterio)
    except ErpImportError as exc:
        return {"tipo": "no_encontrado", "mensaje": str(exc)}
    hoja_msg = (
        f"Se actualizó la hoja {res.hoja.nro_entrega} desde el ERP (ya estaba abierta) para traer este remito."
        if res.hoja_existia
        else f"Se importó la hoja {res.hoja.nro_entrega} automáticamente desde el ERP."
    )
    return {
        "tipo": "recibido" if res.creada else "ya_recibido",
        "fila": armar_fila(_con_digital(empresa, res.remito), empresa, hoy),
        "coincidencias": 1,
        "aviso_importacion": hoja_msg,
        "avisos": res.avisos,
    }


def _con_digital(empresa: Empresa, remito: Remito) -> Remito:
    """Recarga el remito con las anotaciones del estado digital (mismas reglas que la bandeja)."""
    recargado = remitos_de_control(empresa, FiltrosControl(fisico=FISICO_TODOS)).filter(pk=remito.pk).first()
    return recargado or remito


@login_required
@require_POST
def control_recepcion_marcar(request: HttpRequest, remito_id: int) -> HttpResponse:
    """Marca como recibido un remito desde la bandeja (idempotente)."""
    destino = _destino_seguro(request, "/panel/control/")
    if not can_recepcion_fisica(request.user):
        messages.error(request, "No tenes permisos para registrar la recepcion fisica de remitos.")
        return redirect("panel-home")
    empresa = _empresa_activa_o_none(request)
    remito = Remito.objects.select_related("hoja_ruta").filter(pk=remito_id, empresa=empresa).first() if empresa else None
    if remito is None:
        messages.error(request, "El remito no existe en la empresa activa.")
        return redirect(destino)
    remito, creada = marcar_recepcion_fisica(remito=remito, user=request.user, observacion=request.POST.get("observacion", ""))
    if creada:
        messages.success(request, f"Remito {remito.numero} marcado como recibido.")
    else:
        messages.info(request, f"El remito {remito.numero} ya estaba recibido.")
    return redirect(destino)


@login_required
@require_POST
def control_recepcion_revertir(request: HttpRequest, remito_id: int) -> HttpResponse:
    """Revierte una recepcion fisica (solo jefatura), con motivo obligatorio y evento de trazabilidad."""
    destino = _destino_seguro(request, "/panel/control/")
    if not can_revertir_recepcion(request.user):
        messages.error(request, "Solo jefatura puede revertir una recepcion fisica.")
        return redirect("panel-home")
    empresa = _empresa_activa_o_none(request)
    remito = (
        Remito.objects.select_related("hoja_ruta", "recepcion_fisica_por").filter(pk=remito_id, empresa=empresa).first() if empresa else None
    )
    if remito is None:
        messages.error(request, "El remito no existe en la empresa activa.")
        return redirect(destino)
    try:
        revertir_recepcion_fisica(remito=remito, user=request.user, motivo=request.POST.get("motivo", ""))
    except ControlConformadosError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Recepcion fisica del remito {remito.numero} revertida.")
    return redirect(destino)
