"""Control de conformados: conformado FISICO (remito original vuelto al deposito) vs DIGITAL (Evidencia).

Son dos conformados independientes: marcar uno nunca cambia el otro. Este modulo contiene
- reglas puras (sin base de datos) de fecha limite, alerta y dias transcurridos,
- la consulta de la bandeja (siempre acotada a UNA empresa),
- las operaciones de recepcion fisica y su reversion (idempotentes y auditadas con EventoTrazabilidad).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Case, CharField, IntegerField, OuterRef, Q, QuerySet, Subquery, Value, When
from django.utils import timezone
from django.utils.dateparse import parse_date

from tracking.models import Empresa, Evidencia, EventoTrazabilidad, HojaRuta, Remito

# --- Alertas ---------------------------------------------------------------------------------
ALERTA_SIN_CONFORMAR = "sin_conformar"  # fecha limite vencida y sin recepcion fisica
ALERTA_CONSULTAR = "consultar"  # sin recepcion fisica y vence dentro del plazo de aviso
ALERTA_EN_PLAZO = "en_plazo"  # sin recepcion fisica y todavia lejos del vencimiento
ALERTA_NINGUNA = ""  # con recepcion fisica

ALERTA_LABELS = {
    ALERTA_SIN_CONFORMAR: "SIN CONFORMAR",
    ALERTA_CONSULTAR: "CONSULTAR",
    ALERTA_EN_PLAZO: "En plazo",
    ALERTA_NINGUNA: "",
}
ALERTA_FILTROS = (
    ("", "Todas"),
    ("vencido", "Vencido (SIN CONFORMAR)"),
    ("por_vencer", "Por vencer (CONSULTAR)"),
    ("en_plazo", "En plazo"),
)

# --- Estado digital --------------------------------------------------------------------------
DIGITAL_SIN_EVIDENCIA = "sin_evidencia"
DIGITAL_LABELS = {
    DIGITAL_SIN_EVIDENCIA: "Sin evidencia",
    Evidencia.EstadoValidacion.PENDIENTE: "Pendiente de revision",
    Evidencia.EstadoValidacion.VALIDADA: "Validada",
    Evidencia.EstadoValidacion.OBSERVADA: "Observada",
    Evidencia.EstadoValidacion.RECHAZADA: "Rechazada",
}
DIGITAL_FILTROS = (("", "Todos"),) + tuple((codigo, label) for codigo, label in DIGITAL_LABELS.items())

# La evidencia "mas relevante" de un remito: una validada alcanza; luego la que espera revision;
# luego observada y por ultimo rechazada. A igual prioridad, la mas reciente.
_PRIORIDAD_DIGITAL = Case(
    When(estado_validacion=Evidencia.EstadoValidacion.VALIDADA, then=Value(0)),
    When(estado_validacion=Evidencia.EstadoValidacion.PENDIENTE, then=Value(1)),
    When(estado_validacion=Evidencia.EstadoValidacion.OBSERVADA, then=Value(2)),
    default=Value(3),
    output_field=IntegerField(),
)

FISICO_PENDIENTES = "pendientes"
FISICO_RECIBIDOS = "recibidos"
FISICO_TODOS = "todos"
FISICO_FILTROS = (
    (FISICO_PENDIENTES, "Pendientes de recepcion"),
    (FISICO_RECIBIDOS, "Recibidos"),
    (FISICO_TODOS, "Todos"),
)

# Estado de la bandeja (dos etapas): 1) SALIDA (primer escaneo, `salida_*`), 2) RECEPCION del conformado (segundo
# escaneo, `recepcion_fisica_*`). Las alertas dependen SOLO de la recepcion. La Torre usa FISICO_FILTROS (sin estos).
FISICO_SIN_SALIDA = "sin_salida"
FISICO_EN_CALLE = "en_calle"
BANDEJA_ESTADO_FILTROS = (
    (FISICO_PENDIENTES, "Pendientes de conformado (sin salida + en calle)"),
    (FISICO_SIN_SALIDA, "Sin salida"),
    (FISICO_EN_CALLE, "En calle (salio, sin conformado)"),
    (FISICO_RECIBIDOS, "Recibido"),
    (FISICO_TODOS, "Todos"),
)

ETAPA_SALIDA = "salida"
ETAPA_RECEPCION = "recepcion"
ETAPA_COMPLETO = "completo"

ENTREGA_PROXIMA = "proxima"
ENTREGA_VENCIDA = "vencida"
DIAS_ENTREGA_PROXIMA = 1


class ControlConformadosError(ValueError):
    """Error de negocio con mensaje apto para mostrar al usuario."""


# --- Reglas puras ----------------------------------------------------------------------------
def fecha_limite(fecha_despacho: date | None, dias_vencimiento: int) -> date | None:
    """Fecha de despacho + dias de vencimiento de la empresa (None si la hoja no tiene fecha)."""
    if fecha_despacho is None:
        return None
    return fecha_despacho + timedelta(days=dias_vencimiento)


def calcular_alerta(
    *,
    fecha_despacho: date | None,
    recibido: bool,
    hoy: date,
    dias_vencimiento: int,
    dias_aviso: int,
) -> str:
    """Alerta de un remito segun su recepcion fisica.

    - Con recepcion fisica: sin alerta.
    - Sin recepcion y fecha limite < hoy: SIN CONFORMAR.
    - Sin recepcion y faltan <= dias_aviso dias para el limite: CONSULTAR.
    - En otro caso (o sin fecha de despacho): en plazo.
    """
    if recibido:
        return ALERTA_NINGUNA
    limite = fecha_limite(fecha_despacho, dias_vencimiento)
    if limite is None:
        return ALERTA_EN_PLAZO
    if limite < hoy:
        return ALERTA_SIN_CONFORMAR
    if (limite - hoy).days <= dias_aviso:
        return ALERTA_CONSULTAR
    return ALERTA_EN_PLAZO


def dias_transcurridos(fecha_despacho: date | None, recepcion_at: datetime | None, hoy: date) -> int | None:
    """Dias entre el despacho y la recepcion fisica (o hoy si todavia no se recibio)."""
    if fecha_despacho is None:
        return None
    if recepcion_at is not None:
        fin = timezone.localtime(recepcion_at).date() if timezone.is_aware(recepcion_at) else recepcion_at.date()
    else:
        fin = hoy
    return (fin - fecha_despacho).days


def calcular_entrega(*, fecha_posible: date | None, recibido: bool, hoy: date) -> dict:
    """Resaltado por fecha posible de entrega (unica fuente; `q_entrega_proxima` es su version SQL).

    Solo aplica si el remito NO tiene recepcion del conformado y tiene fecha posible. Con (fecha - hoy) <= 1 dia:
    amarillo ("proxima": hoy o manana) o rojo ("vencida": la fecha ya paso). Devuelve {nivel, label, clase}.
    """
    vacio = {"nivel": "", "label": "", "clase": ""}
    if recibido or fecha_posible is None:
        return vacio
    dias = (fecha_posible - hoy).days
    if dias < 0:
        return {"nivel": ENTREGA_VENCIDA, "label": f"Entrega vencida hace {-dias} d", "clase": "table-danger"}
    if dias <= DIAS_ENTREGA_PROXIMA:
        return {"nivel": ENTREGA_PROXIMA, "label": "Entrega hoy" if dias == 0 else "Entrega mañana", "clase": "table-warning"}
    return vacio


# --- Bandeja ---------------------------------------------------------------------------------
def _entero_o_none(valor) -> int | None:
    try:
        return int(str(valor).strip())
    except (TypeError, ValueError):
        return None


@dataclass
class FiltrosControl:
    fisico: str = FISICO_PENDIENTES
    digital: str = ""
    alerta: str = ""
    sucursal: str = ""
    q: str = ""
    # Solo los usa la Torre de control: rango de fecha de despacho.
    desde: date | None = None
    hasta: date | None = None
    transporte: str = ""  # grupo: "", TRANSPORTE_PROPIO o TRANSPORTE_TERCEROS (la Torre y la bandeja)
    # Solo bandeja:
    transportista: str = ""  # nombre del transporte de terceros (HojaRuta.transporte)
    cliente: str = ""  # texto contenido en el cliente del remito
    equipo: str = ""  # equipo de trabajo (Remito.equipo_trabajo, igualdad exacta)
    usuario: int | None = None  # id del usuario que marco la salida (select para jefes)
    entrega_desde: date | None = None  # rango de fecha posible de entrega
    entrega_hasta: date | None = None
    entrega: str = ""  # "proxima": sin recepcion y fecha posible de entrega <= hoy + 1 dia (incluye vencidas)
    hoja: str = ""  # nro_entrega exacto (link "ver los que faltan de esta hoja")
    remito_id: int | None = None  # remito recien escaneado (tarjeta de confirmacion)

    @classmethod
    def desde_querydict(cls, data, *, fisico_default: str = FISICO_PENDIENTES) -> "FiltrosControl":
        remito_id = _entero_o_none(data.get("remito"))
        if remito_id is not None:
            fisico_default = FISICO_TODOS  # al escanear hay que ver el remito aunque ya tenga salida
        fisico = (data.get("fisico") or fisico_default).strip()
        if fisico not in {codigo for codigo, _ in BANDEJA_ESTADO_FILTROS}:
            fisico = fisico_default
        digital = (data.get("digital") or "").strip()
        if digital not in {codigo for codigo, _ in DIGITAL_FILTROS}:
            digital = ""
        alerta = (data.get("alerta") or "").strip()
        if alerta not in {codigo for codigo, _ in ALERTA_FILTROS}:
            alerta = ""
        transporte = (data.get("transporte") or "").strip()
        if transporte not in {codigo for codigo, _ in TRANSPORTE_FILTROS}:
            transporte = ""
        return cls(
            fisico=fisico,
            digital=digital,
            alerta=alerta,
            sucursal=(data.get("sucursal") or "").strip()[:120],
            q=(data.get("q") or "").strip()[:120],
            transporte=transporte,
            transportista=(data.get("transportista") or "").strip()[:120],
            cliente=(data.get("cliente") or "").strip()[:120],
            equipo=(data.get("equipo") or "").strip()[:100],
            usuario=_entero_o_none(data.get("usuario")),
            entrega_desde=parse_date((data.get("entrega_desde") or "").strip()),
            entrega_hasta=parse_date((data.get("entrega_hasta") or "").strip()),
            entrega=ENTREGA_PROXIMA if (data.get("entrega") or "").strip() == ENTREGA_PROXIMA else "",
            hoja=(data.get("hoja") or "").strip()[:60],
            remito_id=remito_id,
        )


# --- Reglas en SQL (las usan la bandeja y la Torre; coinciden con `calcular_alerta`) ----------------------
TRANSPORTE_PROPIO = "propio"
TRANSPORTE_TERCEROS = "terceros"
TRANSPORTE_SIN_DATO = "sin_dato"
TRANSPORTE_LABELS = {
    TRANSPORTE_PROPIO: "Propio",
    TRANSPORTE_TERCEROS: "Terceros",
    TRANSPORTE_SIN_DATO: "Sin dato",
}
TRANSPORTE_FILTROS = (("", "Todos"), (TRANSPORTE_PROPIO, "Propio"), (TRANSPORTE_TERCEROS, "Terceros"))

# Categoria de transporte de la hoja segun el texto de `transporte_tipo` ('Transporte Propio' / 'Transporte de Terceros').
GRUPO_TRANSPORTE = Case(
    When(hoja_ruta__transporte_tipo__icontains="tercero", then=Value(TRANSPORTE_TERCEROS)),
    When(hoja_ruta__transporte_tipo__icontains="propio", then=Value(TRANSPORTE_PROPIO)),
    default=Value(TRANSPORTE_SIN_DATO),
    output_field=CharField(),
)


def categoria_transporte(transporte_tipo: str | None) -> str:
    """Categoria de transporte en Python; equivale a `GRUPO_TRANSPORTE` (terceros tiene prioridad sobre propio).

    El ERP escribe "Transporte de Terceros" / "Transporte Propio" y el PDF "Tercero" / "Propio".
    """
    texto = (transporte_tipo or "").lower()
    if "tercero" in texto:
        return TRANSPORTE_TERCEROS
    if "propio" in texto:
        return TRANSPORTE_PROPIO
    return TRANSPORTE_SIN_DATO


def transporte_para_mostrar(transporte_tipo: str | None, transporte: str | None) -> dict:
    """Texto de transporte para bandeja y Excel: {categoria, label, empresa}.

    - Terceros: label "Tercero" y empresa = nombre del transportista.
    - Propio: label "Propio" y sin empresa.
    - Sin dato: label = texto original de `transporte_tipo` (o "") y sin empresa.
    """
    categoria = categoria_transporte(transporte_tipo)
    if categoria == TRANSPORTE_TERCEROS:
        return {"categoria": categoria, "label": "Tercero", "empresa": (transporte or "").strip()}
    if categoria == TRANSPORTE_PROPIO:
        return {"categoria": categoria, "label": "Propio", "empresa": ""}
    return {"categoria": categoria, "label": (transporte_tipo or "").strip(), "empresa": ""}


def chofer_vehiculo_para_mostrar(transporte_tipo: str | None, chofer: str | None, flete: str | None) -> dict:
    """Chofer y vehiculo (flete) a mostrar/exportar: SOLO si el transporte es propio.

    Con terceros o tipo indeterminado devuelve vacios: no se muestran personas ni vehiculos de empresas ajenas
    (no se pueden mantener). Es solo regla de presentacion: los datos guardados en la hoja no se tocan.
    """
    if categoria_transporte(transporte_tipo) != TRANSPORTE_PROPIO:
        return {"chofer": "", "flete": ""}
    return {"chofer": (chofer or "").strip(), "flete": (flete or "").strip()}


def q_transporte(grupo: str, prefijo: str = "hoja_ruta__") -> Q:
    """Condicion SQL equivalente a `GRUPO_TRANSPORTE == grupo` (terceros tiene prioridad sobre propio).

    `prefijo` permite usarla sobre HojaRuta directamente (prefijo="") o sobre Remito (por defecto).
    """
    tercero = Q(**{f"{prefijo}transporte_tipo__icontains": "tercero"})
    propio = Q(**{f"{prefijo}transporte_tipo__icontains": "propio"})
    if grupo == TRANSPORTE_TERCEROS:
        return tercero
    if grupo == TRANSPORTE_PROPIO:
        return propio & ~tercero
    return ~tercero & ~propio


def cortes_alerta(empresa: Empresa, hoy: date) -> tuple[date, date]:
    """Fechas de despacho de corte: (corte_vencido, corte_aviso).

    fecha_limite = despacho + dias_vencimiento
    - vencido:    despacho < corte_vencido (= hoy - dv)
    - por vencer: corte_vencido <= despacho <= corte_aviso (= hoy - dv + aviso)
    - en plazo:   despacho > corte_aviso
    """
    corte_vencido = hoy - timedelta(days=empresa.dias_vencimiento_conformado)
    return corte_vencido, corte_vencido + timedelta(days=empresa.dias_aviso_consulta)


def q_alerta(alerta: str, empresa: Empresa, hoy: date) -> Q:
    """Condicion SQL de una alerta ("vencido", "por_vencer", "en_plazo"); incluye 'sin recepcion fisica'.

    Es la unica traduccion a SQL de las reglas de `calcular_alerta`: la bandeja filtra con ella y la Torre
    la usa dentro de Count(filter=...), asi no se duplican las reglas.
    """
    corte_vencido, corte_aviso = cortes_alerta(empresa, hoy)
    base = Q(recepcion_fisica_at__isnull=True)
    if alerta == "vencido":
        return base & Q(hoja_ruta__fecha__lt=corte_vencido)
    if alerta == "por_vencer":
        return base & Q(hoja_ruta__fecha__gte=corte_vencido, hoja_ruta__fecha__lte=corte_aviso)
    if alerta == "en_plazo":
        return base & Q(hoja_ruta__fecha__gt=corte_aviso)
    raise ValueError(f"Alerta desconocida: {alerta}")


def q_entrega_proxima(hoy: date) -> Q:
    """SQL de `calcular_entrega` (nivel proxima o vencida): sin recepcion y fecha posible <= hoy + 1 dia."""
    return Q(recepcion_fisica_at__isnull=True, fecha_posible_entrega__isnull=False, fecha_posible_entrega__lte=hoy + timedelta(days=DIAS_ENTREGA_PROXIMA))


def remitos_de_control(
    empresa: Empresa,
    filtros: FiltrosControl,
    *,
    hoy: date | None = None,
    para_agregar: bool = False,
    solo_de_usuario: User | None = None,
    ids_visibles: tuple[int, ...] | list[int] = (),
) -> QuerySet[Remito]:
    """Todos los remitos de la empresa (sin restringir a los conformados), salvo los de hojas ANULADAS.

    Anota `digital_estado` y `digital_evidencia_id` con la evidencia mas relevante del remito.
    Con `para_agregar=True` devuelve el queryset base liviano (sin select_related, anotaciones ni orden)
    para usarlo en agregaciones de la Torre.

    Con `solo_de_usuario` la bandeja se acota a lo que ese usuario escaneo (`salida_por` o `recepcion_fisica_por`) mas los
    `ids_visibles` (remito recien escaneado/importado en su sesion, para poder confirmarlo). Excepcion: si se filtra
    por una hoja (`filtros.hoja`) donde el usuario ya marco alguna salida, ve todos los remitos de esa hoja
    (para poder completar los que faltan).
    """
    hoy = hoy or timezone.localdate()
    qs = Remito.objects.filter(empresa=empresa).exclude(hoja_ruta__estado=HojaRuta.Estado.ANULADA)
    if solo_de_usuario is not None:
        propios = Q(recepcion_fisica_por=solo_de_usuario) | Q(salida_por=solo_de_usuario)
        visibles = propios | Q(pk__in=list(ids_visibles))
        if filtros.hoja and Remito.objects.filter(empresa=empresa, hoja_ruta__nro_entrega=filtros.hoja).filter(propios).exists():
            visibles = Q(hoja_ruta__nro_entrega=filtros.hoja)
        qs = qs.filter(visibles)
    if not para_agregar:
        evidencias = (
            Evidencia.objects.filter(remito=OuterRef("pk")).annotate(_prioridad=_PRIORIDAD_DIGITAL).order_by("_prioridad", "-fecha_carga", "-pk")
        )
        qs = qs.select_related("hoja_ruta", "recepcion_fisica_por", "salida_por").annotate(
            digital_estado=Subquery(evidencias.values("estado_validacion")[:1]),
            digital_evidencia_id=Subquery(evidencias.values("pk")[:1]),
        )

    if filtros.fisico == FISICO_PENDIENTES:
        qs = qs.filter(recepcion_fisica_at__isnull=True)
    elif filtros.fisico == FISICO_SIN_SALIDA:
        qs = qs.filter(recepcion_fisica_at__isnull=True, salida_at__isnull=True)
    elif filtros.fisico == FISICO_EN_CALLE:
        qs = qs.filter(recepcion_fisica_at__isnull=True, salida_at__isnull=False)
    elif filtros.fisico == FISICO_RECIBIDOS:
        qs = qs.filter(recepcion_fisica_at__isnull=False)

    if filtros.digital == DIGITAL_SIN_EVIDENCIA:
        qs = qs.filter(digital_estado__isnull=True)
    elif filtros.digital:
        qs = qs.filter(digital_estado=filtros.digital)

    if filtros.alerta:
        qs = qs.filter(q_alerta(filtros.alerta, empresa, hoy))

    if filtros.desde:
        qs = qs.filter(hoja_ruta__fecha__gte=filtros.desde)
    if filtros.hasta:
        qs = qs.filter(hoja_ruta__fecha__lte=filtros.hasta)
    if filtros.transporte:
        qs = qs.filter(q_transporte(filtros.transporte))

    if filtros.sucursal:
        qs = qs.filter(hoja_ruta__sucursal=filtros.sucursal)
    if filtros.transportista:
        qs = qs.filter(hoja_ruta__transporte__iexact=filtros.transportista)
    if filtros.cliente:
        qs = qs.filter(cliente__icontains=filtros.cliente)
    if filtros.equipo:
        qs = qs.filter(equipo_trabajo=filtros.equipo)
    if filtros.usuario is not None:
        qs = qs.filter(Q(recepcion_fisica_por_id=filtros.usuario) | Q(salida_por_id=filtros.usuario))
    if filtros.entrega == ENTREGA_PROXIMA:
        qs = qs.filter(q_entrega_proxima(hoy))
    if filtros.entrega_desde:
        qs = qs.filter(fecha_posible_entrega__gte=filtros.entrega_desde)
    if filtros.entrega_hasta:
        qs = qs.filter(fecha_posible_entrega__lte=filtros.entrega_hasta)
    if filtros.hoja:
        qs = qs.filter(hoja_ruta__nro_entrega=filtros.hoja)
    if filtros.remito_id is not None:
        qs = qs.filter(pk=filtros.remito_id)

    if filtros.q:
        qs = qs.filter(
            Q(numero__icontains=filtros.q)
            | Q(cliente__icontains=filtros.q)
            | Q(nota_venta__icontains=filtros.q)
            | Q(hoja_ruta__nro_entrega__icontains=filtros.q)
            # El chofer solo es buscable si la hoja es de transporte propio (igual que lo que muestra la bandeja).
            | (Q(hoja_ruta__chofer__icontains=filtros.q) & q_transporte(TRANSPORTE_PROPIO))
        )

    if para_agregar:
        return qs
    if filtros.fisico == FISICO_RECIBIDOS:
        return qs.order_by("-recepcion_fisica_at", "-pk")
    if filtros.fisico == FISICO_EN_CALLE:
        return qs.order_by("fecha_posible_entrega", "hoja_ruta__fecha", "numero", "pk")
    return qs.order_by("hoja_ruta__fecha", "hoja_ruta__nro_entrega", "numero", "pk")


def sucursales_de_empresa(empresa: Empresa) -> list[str]:
    """Sucursales distintas cargadas en las hojas de la empresa (para el filtro)."""
    return list(
        HojaRuta.objects.filter(empresa=empresa)
        .exclude(sucursal="")
        .values_list("sucursal", flat=True)
        .distinct()
        .order_by("sucursal")
    )


def equipos_de_empresa(empresa: Empresa) -> list[str]:
    """Equipos de trabajo distintos cargados en los remitos de la empresa (para el filtro)."""
    return list(
        Remito.objects.filter(empresa=empresa)
        .exclude(equipo_trabajo="")
        .values_list("equipo_trabajo", flat=True)
        .distinct()
        .order_by("equipo_trabajo")
    )


def transportistas_de_empresa(empresa: Empresa) -> list[str]:
    """Nombres de transporte de terceros cargados en las hojas de la empresa (para el filtro)."""
    return list(
        HojaRuta.objects.filter(empresa=empresa)
        .filter(q_transporte(TRANSPORTE_TERCEROS, prefijo=""))
        .exclude(transporte="")
        .values_list("transporte", flat=True)
        .distinct()
        .order_by("transporte")
    )


def usuarios_que_marcaron(empresa: Empresa) -> list[User]:
    """Usuarios que marcaron al menos una salida o recepcion en la empresa (select de usuario para jefes)."""
    return list(
        User.objects.filter(Q(remitos_recibidos__empresa=empresa) | Q(remitos_salida__empresa=empresa)).distinct().order_by("username")
    )


def resumen_hoja_salida(hoja: HojaRuta, user: User) -> dict:
    """Avance de SALIDA de una hoja (`salida_at`): remitos con salida marcada por `user` y numeros que siguen sin salida."""
    remitos = Remito.objects.filter(hoja_ruta=hoja).order_by("numero")
    faltantes = list(remitos.filter(salida_at__isnull=True, recepcion_fisica_at__isnull=True).values_list("numero", flat=True))
    escaneados = remitos.filter(salida_por=user).count()
    return {"hoja": hoja, "total": remitos.count(), "escaneados": escaneados, "faltantes": faltantes}


def armar_fila(remito: Remito, empresa: Empresa, hoy: date) -> dict:
    """Datos de presentacion de un remito de la bandeja (alerta, limite, dias, digital)."""
    hoja = remito.hoja_ruta
    recibido = remito.recepcion_fisica_at is not None
    alerta = calcular_alerta(
        fecha_despacho=hoja.fecha,
        recibido=recibido,
        hoy=hoy,
        dias_vencimiento=empresa.dias_vencimiento_conformado,
        dias_aviso=empresa.dias_aviso_consulta,
    )
    digital = getattr(remito, "digital_estado", None) or DIGITAL_SIN_EVIDENCIA
    salio = remito.salida_at is not None
    entrega = calcular_entrega(fecha_posible=remito.fecha_posible_entrega, recibido=recibido, hoy=hoy)
    return {
        "salio": salio,
        # Proxima accion del escaneo: sin salida -> salida; con salida y sin recepcion -> recepcion; con recepcion -> nada.
        "etapa": ETAPA_COMPLETO if recibido else (ETAPA_RECEPCION if salio else ETAPA_SALIDA),
        "entrega": entrega,
        "transporte": transporte_para_mostrar(hoja.transporte_tipo, hoja.transporte),
        **chofer_vehiculo_para_mostrar(hoja.transporte_tipo, hoja.chofer, hoja.flete),
        "remito": remito,
        "hoja": hoja,
        "recibido": recibido,
        "fecha_limite": fecha_limite(hoja.fecha, empresa.dias_vencimiento_conformado),
        "alerta": alerta,
        "alerta_label": ALERTA_LABELS[alerta],
        "dias": dias_transcurridos(hoja.fecha, remito.recepcion_fisica_at, hoy),
        "digital": digital,
        "digital_label": DIGITAL_LABELS.get(digital, digital),
        "digital_evidencia_id": getattr(remito, "digital_evidencia_id", None),
    }


# --- Busqueda para la pantalla de recepcion --------------------------------------------------
def buscar_remito_en_empresa(empresa: Empresa, *, numero: str = "", remito_uid: str = "") -> tuple[Remito | None, int]:
    """Busca un remito SOLO dentro de `empresa` (por numero formateado o por remito_uid/OID).

    Ignora hojas anuladas. Si el remito figura en mas de una hoja (reenvio), prefiere uno pendiente
    de recepcion y, entre iguales, el de la hoja mas reciente. Devuelve (remito, cantidad_de_coincidencias).
    """
    qs = Remito.objects.filter(empresa=empresa).exclude(hoja_ruta__estado=HojaRuta.Estado.ANULADA).select_related(
        "hoja_ruta", "recepcion_fisica_por", "salida_por"
    )
    if remito_uid:
        qs = qs.filter(remito_uid__iexact=remito_uid)
    elif numero:
        qs = qs.filter(numero=numero)
    else:
        return None, 0
    candidatos = list(qs.order_by("-hoja_ruta__fecha", "-pk"))
    if not candidatos:
        return None, 0
    pendientes = [r for r in candidatos if r.recepcion_fisica_at is None]
    return (pendientes or candidatos)[0], len(candidatos)


# --- Operaciones -----------------------------------------------------------------------------
def _quien(user: User) -> str:
    return user.get_username()


def _texto_fecha(fecha: date | None) -> str:
    return fecha.strftime("%d/%m/%Y") if fecha else "sin fecha"


@transaction.atomic
def registrar_fecha_posible_entrega(*, remito: Remito, user: User, fecha: date | None) -> bool:
    """Guarda la fecha posible de entrega y deja EventoTrazabilidad "usuario: anterior -> nueva". False si no cambio."""
    anterior = remito.fecha_posible_entrega
    if anterior == fecha:
        return False
    Remito.objects.filter(pk=remito.pk, empresa_id=remito.empresa_id).update(fecha_posible_entrega=fecha)
    remito.fecha_posible_entrega = fecha
    EventoTrazabilidad.objects.create(
        hoja_ruta=remito.hoja_ruta,
        empresa=remito.empresa,
        remito=remito,
        tipo=EventoTrazabilidad.Tipo.FECHA_ENTREGA,
        canal="interno",
        detalle=f"{_quien(user)}: {_texto_fecha(anterior)} \u2192 {_texto_fecha(fecha)}",
    )
    return True


@transaction.atomic
def registrar_fecha_entrega_real(*, remito: Remito, user: User, fecha: date | None) -> bool:
    """Guarda la fecha real de entrega (puede vaciarse) y deja EventoTrazabilidad "usuario: anterior -> nueva". False si no cambio.

    No toca `recepcion_fisica_*` ni las alertas.
    """
    anterior = remito.fecha_entrega_real
    if anterior == fecha:
        return False
    Remito.objects.filter(pk=remito.pk, empresa_id=remito.empresa_id).update(fecha_entrega_real=fecha)
    remito.fecha_entrega_real = fecha
    EventoTrazabilidad.objects.create(
        hoja_ruta=remito.hoja_ruta,
        empresa=remito.empresa,
        remito=remito,
        tipo=EventoTrazabilidad.Tipo.FECHA_ENTREGA_REAL,
        canal="interno",
        detalle=f"{_quien(user)}: {_texto_fecha(anterior)} \u2192 {_texto_fecha(fecha)}",
    )
    return True


@transaction.atomic
def marcar_salida(*, remito: Remito, user: User, fecha_posible_entrega: date, observacion: str = "") -> tuple[Remito, bool]:
    """ETAPA 1: marca la SALIDA del remito (`salida_*`) con su fecha posible de entrega. Idempotente: (remito, creada).

    Si ya tiene salida no se modifica nada ni se duplica el evento (creada=False). No toca la recepcion del conformado
    (por eso no altera las alertas) ni la Evidencia.
    """
    ahora = timezone.now()
    actualizados = Remito.objects.filter(pk=remito.pk, empresa_id=remito.empresa_id, salida_at__isnull=True).update(
        salida_at=ahora, salida_por=user, salida_obs=(observacion or "").strip()[:500]
    )
    remito.refresh_from_db()
    if not actualizados:
        return remito, False
    detalle = f"Salida marcada por {_quien(user)}."
    if remito.salida_obs:
        detalle += f" Observacion: {remito.salida_obs}"
    EventoTrazabilidad.objects.create(
        hoja_ruta=remito.hoja_ruta,
        empresa=remito.empresa,
        remito=remito,
        tipo=EventoTrazabilidad.Tipo.SALIDA,
        canal="interno",
        detalle=detalle,
    )
    registrar_fecha_posible_entrega(remito=remito, user=user, fecha=fecha_posible_entrega)
    return remito, True


@transaction.atomic
def revertir_salida(*, remito: Remito, user: User, motivo: str) -> Remito:
    """Quita la salida (solo jefatura; lo valida la vista). Exige motivo, no admite remitos ya recibidos y deja evento."""
    motivo = (motivo or "").strip()
    if not motivo:
        raise ControlConformadosError("Indica el motivo de la reversion.")
    if remito.recepcion_fisica_at is not None:
        raise ControlConformadosError("El remito ya tiene recepcion del conformado: revertila primero.")
    anterior_at, anterior_por = remito.salida_at, remito.salida_por
    actualizados = Remito.objects.filter(pk=remito.pk, empresa_id=remito.empresa_id, salida_at__isnull=False).update(
        salida_at=None, salida_por=None, salida_obs=""
    )
    if not actualizados:
        raise ControlConformadosError("El remito no tiene salida para revertir.")
    remito.refresh_from_db()
    cuando = timezone.localtime(anterior_at).strftime("%d/%m/%Y %H:%M") if anterior_at else "?"
    quien_marco = _quien(anterior_por) if anterior_por else "usuario eliminado"
    EventoTrazabilidad.objects.create(
        hoja_ruta=remito.hoja_ruta,
        empresa=remito.empresa,
        remito=remito,
        tipo=EventoTrazabilidad.Tipo.REVERSION_SALIDA,
        canal="interno",
        detalle=f"Salida revertida por {_quien(user)} (marcada por {quien_marco} el {cuando}). Motivo: {motivo[:500]}",
    )
    return remito


@transaction.atomic
def marcar_recepcion_fisica(*, remito: Remito, user: User, observacion: str = "") -> tuple[Remito, bool]:
    """ETAPA 2: marca la RECEPCION del conformado (el remito firmado volvio). Idempotente: devuelve (remito, creada).

    Si ya estaba recibido no se modifica nada ni se duplica el evento (creada=False). Es lo unico que apaga las
    alertas SIN CONFORMAR/CONSULTAR. No toca la Evidencia ni el estado del remito: el conformado digital es independiente.
    """
    ahora = timezone.now()
    actualizados = Remito.objects.filter(pk=remito.pk, empresa_id=remito.empresa_id, recepcion_fisica_at__isnull=True).update(
        recepcion_fisica_at=ahora,
        recepcion_fisica_por=user,
        recepcion_fisica_obs=(observacion or "").strip()[:500],
    )
    remito.refresh_from_db()
    if not actualizados:
        return remito, False

    detalle = f"Recepcion fisica marcada por {_quien(user)}."
    if remito.recepcion_fisica_obs:
        detalle += f" Observacion: {remito.recepcion_fisica_obs}"
    EventoTrazabilidad.objects.create(
        hoja_ruta=remito.hoja_ruta,
        empresa=remito.empresa,
        remito=remito,
        tipo=EventoTrazabilidad.Tipo.RECEPCION_FISICA,
        canal="interno",
        detalle=detalle,
    )
    return remito, True


@transaction.atomic
def revertir_recepcion_fisica(*, remito: Remito, user: User, motivo: str) -> Remito:
    """Quita la recepcion fisica (solo jefatura; el permiso lo valida la vista). Exige motivo y deja evento."""
    motivo = (motivo or "").strip()
    if not motivo:
        raise ControlConformadosError("Indica el motivo de la reversion.")
    anterior_at = remito.recepcion_fisica_at
    anterior_por = remito.recepcion_fisica_por
    actualizados = Remito.objects.filter(pk=remito.pk, empresa_id=remito.empresa_id, recepcion_fisica_at__isnull=False).update(
        recepcion_fisica_at=None,
        recepcion_fisica_por=None,
        recepcion_fisica_obs="",
    )
    if not actualizados:
        raise ControlConformadosError("El remito no tiene recepcion fisica para revertir.")
    remito.refresh_from_db()

    cuando = timezone.localtime(anterior_at).strftime("%d/%m/%Y %H:%M") if anterior_at else "?"
    quien_marco = _quien(anterior_por) if anterior_por else "usuario eliminado"
    EventoTrazabilidad.objects.create(
        hoja_ruta=remito.hoja_ruta,
        empresa=remito.empresa,
        remito=remito,
        tipo=EventoTrazabilidad.Tipo.REVERSION_RECEPCION,
        canal="interno",
        detalle=f"Recepcion fisica revertida por {_quien(user)} (marcada por {quien_marco} el {cuando}). Motivo: {motivo[:500]}",
    )
    return remito
