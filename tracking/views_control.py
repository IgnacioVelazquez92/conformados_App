"""Vistas HTTP delgadas del modulo Control de conformados (la logica vive en services/control_conformados.py)."""

from __future__ import annotations

import logging
from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_GET, require_POST

from .models import Empresa, HojaRuta, Remito
from .services.authz import (
    can_audit_remitos,
    can_completar_datos_erp,
    can_recepcion_fisica,
    can_revertir_recepcion,
    can_ver_todos_los_remitos_control,
    can_ver_conformado_digital,
    can_ver_control_conformados,
    can_ver_torre,
)
from .services.control_conformados import (
    ALERTA_FILTROS,
    DIGITAL_FILTROS,
    TRANSPORTE_FILTROS,
    BANDEJA_ESTADO_FILTROS,
    FISICO_FILTROS,
    FISICO_PENDIENTES,
    FISICO_TODOS,
    ControlConformadosError,
    FiltrosControl,
    armar_fila,
    buscar_remito_en_empresa,
    marcar_recepcion_fisica,
    marcar_salida,
    revertir_salida,
    registrar_fecha_posible_entrega,
    remitos_de_control,
    resumen_hoja_salida,
    revertir_recepcion_fisica,
    sucursales_de_empresa,
    transportistas_de_empresa,
    usuarios_que_marcaron,
)
from .services.completar_erp import hojas_a_completar
from .services.control_export import XLSX_CONTENT_TYPE, exportar_remitos_excel
from .services.tarea_completar_erp import (
    SinPendientesError,
    TareaActivaError,
    cancelar_tarea,
    estado_tarea,
    iniciar_tarea,
    reanudar_tarea,
    tarea_activa,
    ultima_tarea,
)
from .services.import_erp import ErpImportError
from .services.querystring import armar_querystring
from .services.recepcion_erp import importar_remito_desde_erp
from .services.torre_control import calcular_torre, filtros_torre_desde_querydict, remitos_torre
from .views import OID_PATTERN, _destino_seguro, _check_rate_limit, _empresas_context, _extract_remito_oid_from_qr, _format_manual_remito

logger = logging.getLogger(__name__)

PAGE_SIZE = 25
BANDEJA_URL = "/panel/control/"
SESSION_ESCANEADOS = "control_scan_ids"  # remitos escaneados/importados en la sesion (visibles aunque no sean del usuario)


def _empresa_activa_o_none(request: HttpRequest) -> Empresa | None:
    return _empresas_context(request)["empresa_activa"]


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


def _empresa_o_redireccion(request: HttpRequest):
    """(empresa, redireccion) para la bandeja: valida el permiso de ver el control y la empresa activa."""
    if not can_ver_control_conformados(request.user):
        messages.error(request, "No tenes permisos para ver el control de conformados.")
        return None, redirect("panel-home")
    empresa = _empresa_activa_o_none(request)
    if not empresa:
        messages.error(request, "No hay empresa activa. Seleccioná una empresa desde el menú.")
        return None, redirect("panel-home")
    return empresa, None


def _alcance_bandeja(request: HttpRequest) -> dict:
    """Parametros de `remitos_de_control` que acotan la bandeja segun el usuario (jefes ven todo)."""
    if can_ver_todos_los_remitos_control(request.user):
        return {}
    return {"solo_de_usuario": request.user, "ids_visibles": tuple(request.session.get(SESSION_ESCANEADOS, []))}


def _filtros_bandeja(request: HttpRequest) -> FiltrosControl:
    # Quien solo ve lo que escaneo entra viendo todo su historial (lo "sin salida" casi nunca es suyo).
    ve_todos = can_ver_todos_los_remitos_control(request.user)
    filtros = FiltrosControl.desde_querydict(request.GET, fisico_default=FISICO_PENDIENTES if ve_todos else FISICO_TODOS)
    if not ve_todos:
        filtros.usuario = None  # el filtro por usuario es solo para jefes
    return filtros


def _recordar_escaneo(request: HttpRequest, remito_id: int) -> None:
    ids = [i for i in request.session.get(SESSION_ESCANEADOS, []) if i != remito_id]
    ids.append(remito_id)
    request.session[SESSION_ESCANEADOS] = ids[-30:]


def _remito_visible(request: HttpRequest, empresa: Empresa, remito_id: int) -> Remito | None:
    """El remito de la bandeja del usuario (respeta el alcance: un usuario comun solo opera lo suyo o lo recien escaneado)."""
    qs = remitos_de_control(empresa, FiltrosControl(fisico=FISICO_TODOS), **_alcance_bandeja(request))
    return qs.filter(pk=remito_id).first()


def _aviso_hoja_incompleta(empresa: Empresa, user, nro_entrega: str) -> dict | None:
    """Aviso "escaneaste N de la hoja X pero hay M sin salida" (None si la hoja esta completa o no escaneaste nada)."""
    hoja = HojaRuta.objects.filter(empresa=empresa, nro_entrega=nro_entrega).first()
    if hoja is None:
        return None
    resumen = resumen_hoja_salida(hoja, user)
    if not resumen["faltantes"] or not resumen["escaneados"]:
        return None
    return resumen


@login_required
def control_conformados(request: HttpRequest) -> HttpResponse:
    """Bandeja de remitos de la empresa activa con salida fisica, conformado digital y alerta (+ barra de escaneo)."""
    empresa, redireccion = _empresa_o_redireccion(request)
    if redireccion:
        return redireccion

    hoy = timezone.localdate()
    filtros = _filtros_bandeja(request)
    alcance = _alcance_bandeja(request)
    paginator = Paginator(remitos_de_control(empresa, filtros, hoy=hoy, **alcance), PAGE_SIZE)
    page_obj = paginator.get_page(request.GET.get("page"))
    filas = [armar_fila(remito, empresa, hoy) for remito in page_obj.object_list]

    escaneo = None
    if filtros.remito_id is not None:
        if filas and filas[0]["remito"].pk == filtros.remito_id:
            escaneo = filas[0]
        else:
            messages.warning(request, "El remito escaneado no está disponible para vos en esta empresa.")
    aviso_hoja = _aviso_hoja_incompleta(empresa, request.user, request.GET.get("aviso_hoja", "").strip()) if request.GET.get("aviso_hoja") else None

    ve_todos = can_ver_todos_los_remitos_control(request.user)
    querystring = armar_querystring(request.GET, excluir=("page",))
    context = {
        "empresa": empresa,
        "filas": filas,
        "page_obj": page_obj,
        "total": paginator.count,
        "filtros": filtros,
        "fisico_choices": BANDEJA_ESTADO_FILTROS,
        "digital_choices": DIGITAL_FILTROS,
        "alerta_choices": ALERTA_FILTROS,
        "transporte_choices": TRANSPORTE_FILTROS,
        "sucursales": sucursales_de_empresa(empresa),
        "transportistas": transportistas_de_empresa(empresa),
        "usuarios_escaneo": usuarios_que_marcaron(empresa) if ve_todos else [],
        "ve_todos": ve_todos,
        "escaneo": escaneo,
        "aviso_hoja": aviso_hoja,
        "querystring": querystring,
        "querystring_exportar": armar_querystring(request.GET, excluir=("page", "remito", "aviso_hoja")),
        "next_url": request.get_full_path(),
    }
    context.update(_contexto_permisos(request.user))
    return render(request, "tracking/control_conformados.html", context)


def _texto_filtros_bandeja(filtros: FiltrosControl) -> str:
    fisico = dict(BANDEJA_ESTADO_FILTROS).get(filtros.fisico, filtros.fisico)
    digital = dict(DIGITAL_FILTROS).get(filtros.digital, "Todos") if filtros.digital else "Todos"
    alerta = dict(ALERTA_FILTROS).get(filtros.alerta, "Todas") if filtros.alerta else "Todas"
    tipo = dict(TRANSPORTE_FILTROS).get(filtros.transporte, "Todos")
    entrega = f"{filtros.entrega_desde or 'sin inicio'} a {filtros.entrega_hasta or 'sin fin'}"
    return (
        f"estado={fisico}; entrega proxima={'si' if filtros.entrega else 'no'}; digital={digital}; alerta={alerta}; sucursal={filtros.sucursal or 'Todas'}; tipo transporte={tipo}; "
        f"transporte={filtros.transportista or 'Todos'}; cliente={filtros.cliente or '-'}; fecha posible entrega={entrega}; "
        f"busqueda={filtros.q or '-'}"
    )


def _respuesta_excel(contenido: bytes, nombre: str) -> HttpResponse:
    response = HttpResponse(contenido, content_type=XLSX_CONTENT_TYPE)
    response["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return response


@login_required
def control_exportar_excel(request: HttpRequest) -> HttpResponse:
    """Exporta a Excel la bandeja con los mismos filtros activos (mismo permiso y empresa que la bandeja)."""
    empresa, redireccion = _empresa_o_redireccion(request)
    if redireccion:
        return redireccion
    hoy = timezone.localdate()
    filtros = _filtros_bandeja(request)
    contenido = exportar_remitos_excel(
        remitos_de_control(empresa, filtros, hoy=hoy, **_alcance_bandeja(request)),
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
    }
    if context["puede_completar_erp"]:
        context["pendientes_erp"] = hojas_a_completar(empresa).count()
        tarea = tarea_activa(empresa)
        if tarea is None:
            ultima = ultima_tarea(empresa)
            # Una tarea cortada (ERP caido) sigue visible para reanudarla; una terminada o cancelada, unos minutos como resultado.
            reciente = timezone.now() - timedelta(minutes=5)
            visible = ultima is not None and (
                ultima.estado == "cortada" or (ultima.terminada_at is not None and ultima.terminada_at >= reciente)
            )
            tarea = ultima if visible else None
        context["tarea_erp"] = estado_tarea(tarea) if tarea else None
    return render(request, "tracking/control_torre.html", context)


def _empresa_y_permiso_completar(request: HttpRequest):
    """(empresa, redireccion): valida permiso y empresa activa para las acciones de completar datos del ERP."""
    if not can_completar_datos_erp(request.user):
        messages.error(request, "No tenes permisos para completar datos desde el ERP.")
        return None, redirect("panel-home")
    empresa = _empresa_activa_o_none(request)
    if not empresa:
        messages.error(request, "No hay empresa activa. Seleccioná una empresa desde el menú.")
        return None, redirect("panel-home")
    return empresa, None


@login_required
@require_POST
def control_torre_completar_erp(request: HttpRequest) -> HttpResponse:
    """Inicia en segundo plano el completado de sucursal, deposito y nota de venta desde el ERP (una hoja por vez)."""
    destino = _destino_seguro(request, reverse("panel-control-torre"))
    empresa, redireccion = _empresa_y_permiso_completar(request)
    if redireccion:
        return redireccion
    try:
        tarea = iniciar_tarea(empresa, request.user)
    except SinPendientesError:
        messages.info(request, "No hay hojas con datos incompletos para completar.")
    except TareaActivaError:
        messages.info(request, "Ya hay un completado en curso para esta empresa.")
    else:
        messages.success(request, f"Completado iniciado en segundo plano para {tarea.total_inicial} hojas. Podés seguir trabajando; el avance se ve en esta pantalla.")
    return redirect(destino)


@login_required
@require_POST
def control_torre_completar_erp_cancelar(request: HttpRequest) -> HttpResponse:
    """Cancela el completado en curso; lo ya completado queda guardado."""
    destino = _destino_seguro(request, reverse("panel-control-torre"))
    empresa, redireccion = _empresa_y_permiso_completar(request)
    if redireccion:
        return redireccion
    tarea = tarea_activa(empresa)
    if tarea and cancelar_tarea(tarea):
        messages.info(request, "Completado cancelado. Lo ya completado quedó guardado.")
    else:
        messages.info(request, "No hay un completado en curso.")
    return redirect(destino)


@login_required
@require_POST
def control_torre_completar_erp_reanudar(request: HttpRequest) -> HttpResponse:
    """Reanuda una tarea cortada (ERP caido) o huerfana (reinicio del servidor) desde donde quedo."""
    destino = _destino_seguro(request, reverse("panel-control-torre"))
    empresa, redireccion = _empresa_y_permiso_completar(request)
    if redireccion:
        return redireccion
    tarea = tarea_activa(empresa) or ultima_tarea(empresa)
    try:
        reanudada = bool(tarea) and reanudar_tarea(tarea)
    except TareaActivaError:
        reanudada = False
    if reanudada:
        messages.success(request, "Completado reanudado en segundo plano.")
    else:
        messages.info(request, "No hay un completado para reanudar.")
    return redirect(destino)


@login_required
@require_GET
def control_torre_completar_erp_estado(request: HttpRequest) -> JsonResponse:
    """Progreso del completado de la empresa activa (lo consulta la Torre cada pocos segundos)."""
    if not can_completar_datos_erp(request.user):
        return JsonResponse({"detail": "Sin permisos."}, status=403)
    empresa = _empresa_activa_o_none(request)
    if not empresa:
        return JsonResponse({"existe": False})
    tarea = tarea_activa(empresa) or ultima_tarea(empresa)
    datos = estado_tarea(tarea)
    datos["pendientes"] = hojas_a_completar(empresa).count()
    return JsonResponse(datos)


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


def _importar_desde_erp(request: HttpRequest, empresa: Empresa, criterio: dict[str, str]) -> Remito | None:
    """El remito no esta en la empresa: lo busca en el ERP e importa su hoja completa (SIN marcar ninguna salida).

    Devuelve el remito o None (el motivo queda en `messages`). Respeta el rate limit de consultas al ERP por usuario.
    """
    if not (empresa.erp_identifier or "").strip():
        messages.error(
            request,
            f"El remito no está cargado en {empresa.name}. Importá primero su hoja de ruta "
            "(la búsqueda automática en el ERP no está configurada para esta empresa).",
        )
        return None
    try:
        _check_rate_limit(
            key=f"rate:erp_lookup:{request.user.pk}",
            limit=settings.ERP_LOOKUP_RATE_LIMIT_COUNT,
            window_seconds=settings.ERP_LOOKUP_RATE_LIMIT_WINDOW_SECONDS,
        )
    except ValueError as exc:
        messages.error(request, f"Demasiadas busquedas en el ERP seguidas. {exc}")
        return None
    try:
        res = importar_remito_desde_erp(empresa, request.user, **criterio)
    except ErpImportError as exc:
        messages.error(request, str(exc))
        return None
    if res.hoja_existia:
        messages.info(request, f"Se actualizó la hoja {res.hoja.nro_entrega} desde el ERP (ya estaba abierta) para traer este remito.")
    else:
        messages.info(request, f"Se importó la hoja {res.hoja.nro_entrega} completa desde el ERP. Ningún remito fue marcado: confirmá la salida de los que escanees.")
    for aviso in res.avisos:
        messages.warning(request, aviso)
    return res.remito


@login_required
@require_POST
def control_escanear(request: HttpRequest) -> HttpResponse:
    """Procesa lo leido por el lector: ubica el remito (importandolo del ERP si falta) y filtra la bandeja a el.

    No marca nada: la bandeja muestra la tarjeta de confirmacion (con la fecha posible de entrega obligatoria).
    """
    if not can_recepcion_fisica(request.user):
        messages.error(request, "No tenes permisos para registrar la salida fisica de remitos.")
        return redirect("panel-home")
    empresa = _empresa_activa_o_none(request)
    if not empresa:
        messages.error(request, "No hay empresa activa. Seleccioná una empresa desde el menú.")
        return redirect("panel-home")

    codigo = request.POST.get("codigo", "")
    try:
        criterio = _resolver_codigo(codigo)
    except ControlConformadosError as exc:
        messages.error(request, str(exc))
        return redirect(BANDEJA_URL)

    remito, coincidencias = buscar_remito_en_empresa(empresa, **criterio)
    if remito is None and "numero" in criterio:
        # Algunos codigos de barras no son el numero fiscal: ultimo intento por OID/uid exacto.
        remito, coincidencias = buscar_remito_en_empresa(empresa, remito_uid=codigo.strip()[:120])
    if remito is None:
        remito = _importar_desde_erp(request, empresa, criterio)
        if remito is None:
            return redirect(BANDEJA_URL)
    elif coincidencias > 1:
        messages.warning(request, f"Este número de remito figura en {coincidencias} hojas; se usó el pendiente de la hoja más reciente.")
    _recordar_escaneo(request, remito.pk)
    return redirect(f"{BANDEJA_URL}?{urlencode({'remito': remito.pk, 'fisico': FISICO_TODOS})}")


def _remito_para_marcar(request: HttpRequest, remito_id: int):
    """(remito, redireccion): valida permiso, empresa y visibilidad del remito para las dos etapas del escaneo."""
    if not can_recepcion_fisica(request.user):
        messages.error(request, "No tenes permisos para registrar salidas ni recepciones de remitos.")
        return None, redirect("panel-home")
    empresa = _empresa_activa_o_none(request)
    remito = _remito_visible(request, empresa, remito_id) if empresa else None
    if remito is None:
        messages.error(request, "El remito no existe en la empresa activa.")
        return None, redirect(BANDEJA_URL)
    return remito, None


def _url_remito(remito: Remito) -> str:
    return f"{BANDEJA_URL}?{urlencode({'remito': remito.pk, 'fisico': FISICO_TODOS})}"


@login_required
@require_POST
def control_salida_marcar(request: HttpRequest, remito_id: int) -> HttpResponse:
    """ETAPA 1: confirma la SALIDA (primer escaneo). Exige fecha posible de entrega; no re-marca si ya tiene salida."""
    remito, redireccion = _remito_para_marcar(request, remito_id)
    if redireccion:
        return redireccion
    if remito.salida_at is not None or remito.recepcion_fisica_at is not None:
        messages.warning(request, _texto_ya_marcado(remito))
        return redirect(_url_remito(remito))
    fecha = parse_date((request.POST.get("fecha_posible_entrega") or "").strip())
    if fecha is None:
        messages.error(request, "Indicá la fecha posible de entrega para confirmar la salida.")
        return redirect(_url_remito(remito))
    remito, creada = marcar_salida(remito=remito, user=request.user, fecha_posible_entrega=fecha, observacion=request.POST.get("observacion", ""))
    if not creada:  # otra persona lo marco en el medio
        messages.warning(request, _texto_ya_marcado(remito))
        return redirect(_url_remito(remito))
    messages.success(request, f"Salida del remito {remito.numero} registrada. Fecha posible de entrega: {fecha:%d/%m/%Y}.")
    return redirect(f"{BANDEJA_URL}?{urlencode({'aviso_hoja': remito.hoja_ruta.nro_entrega, 'fisico': FISICO_TODOS})}")


@login_required
@require_POST
def control_recepcion_marcar(request: HttpRequest, remito_id: int) -> HttpResponse:
    """ETAPA 2: confirma la RECEPCION del conformado (segundo escaneo, sin fecha). Idempotente: no re-marca."""
    remito, redireccion = _remito_para_marcar(request, remito_id)
    if redireccion:
        return redireccion
    remito, creada = marcar_recepcion_fisica(remito=remito, user=request.user, observacion=request.POST.get("observacion", ""))
    if creada:
        messages.success(request, f"Recepción del conformado del remito {remito.numero} registrada.")
        return redirect(_url_remito(remito))  # filtro "Todos": el renglon recien recibido sigue visible
    messages.warning(request, _texto_ya_marcado(remito))
    return redirect(_url_remito(remito))


def _texto_ya_marcado(remito: Remito) -> str:
    """Aviso de un remito ya marcado: recibido (con fecha y usuario) o, si solo salio, con su salida."""
    if remito.recepcion_fisica_at is not None:
        cuando = timezone.localtime(remito.recepcion_fisica_at).strftime("%d/%m/%Y %H:%M")
        quien = remito.recepcion_fisica_por.get_username() if remito.recepcion_fisica_por_id else "usuario eliminado"
        return f"El remito {remito.numero} ya fue marcado como recibido ({cuando}, {quien}). No se volvió a marcar."
    cuando = timezone.localtime(remito.salida_at).strftime("%d/%m/%Y %H:%M") if remito.salida_at else "?"
    quien = remito.salida_por.get_username() if remito.salida_por_id else "usuario eliminado"
    return f"El remito {remito.numero} ya tiene la salida marcada ({cuando}, {quien}). No se volvió a marcar."


@login_required
@require_POST
def control_fecha_entrega(request: HttpRequest, remito_id: int) -> HttpResponse:
    """Edita la fecha posible de entrega de un remito; cada cambio deja EventoTrazabilidad (usuario: anterior -> nueva)."""
    destino = _destino_seguro(request, BANDEJA_URL)
    if not can_recepcion_fisica(request.user):
        messages.error(request, "No tenes permisos para modificar la fecha posible de entrega.")
        return redirect("panel-home")
    empresa = _empresa_activa_o_none(request)
    remito = _remito_visible(request, empresa, remito_id) if empresa else None
    if remito is None:
        messages.error(request, "El remito no existe en la empresa activa.")
        return redirect(destino)
    fecha = parse_date((request.POST.get("fecha_posible_entrega") or "").strip())
    if fecha is None:
        messages.error(request, "Indicá una fecha válida.")
    elif registrar_fecha_posible_entrega(remito=remito, user=request.user, fecha=fecha):
        messages.success(request, f"Fecha posible de entrega del remito {remito.numero} actualizada a {fecha:%d/%m/%Y}.")
    else:
        messages.info(request, "La fecha posible de entrega no cambió.")
    return redirect(destino)


def _revertir(request: HttpRequest, remito_id: int, *, etapa: str) -> HttpResponse:
    destino = _destino_seguro(request, BANDEJA_URL)
    if not can_revertir_recepcion(request.user):
        messages.error(request, "Solo jefatura puede revertir salidas o recepciones.")
        return redirect("panel-home")
    empresa = _empresa_activa_o_none(request)
    remito = (
        Remito.objects.select_related("hoja_ruta", "recepcion_fisica_por", "salida_por").filter(pk=remito_id, empresa=empresa).first()
        if empresa
        else None
    )
    if remito is None:
        messages.error(request, "El remito no existe en la empresa activa.")
        return redirect(destino)
    funcion = revertir_salida if etapa == "salida" else revertir_recepcion_fisica
    try:
        funcion(remito=remito, user=request.user, motivo=request.POST.get("motivo", ""))
    except ControlConformadosError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"{'Salida' if etapa == 'salida' else 'Recepción del conformado'} del remito {remito.numero} revertida.")
    return redirect(destino)


@login_required
@require_POST
def control_recepcion_revertir(request: HttpRequest, remito_id: int) -> HttpResponse:
    """Revierte la RECEPCION del conformado (solo jefatura), con motivo obligatorio y evento de trazabilidad."""
    return _revertir(request, remito_id, etapa="recepcion")


@login_required
@require_POST
def control_salida_revertir(request: HttpRequest, remito_id: int) -> HttpResponse:
    """Revierte la SALIDA (solo jefatura), con motivo obligatorio y evento `reversion_salida`."""
    return _revertir(request, remito_id, etapa="salida")
