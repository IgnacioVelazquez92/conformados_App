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


# --- Bandeja ---------------------------------------------------------------------------------
@dataclass
class FiltrosControl:
    fisico: str = FISICO_PENDIENTES
    digital: str = ""
    alerta: str = ""
    sucursal: str = ""
    q: str = ""
    # Solo los usa la Torre de control (la bandeja no los expone): rango de fecha de despacho y tipo de transporte.
    desde: date | None = None
    hasta: date | None = None
    transporte: str = ""  # "", TRANSPORTE_PROPIO o TRANSPORTE_TERCEROS

    @classmethod
    def desde_querydict(cls, data) -> "FiltrosControl":
        fisico = (data.get("fisico") or FISICO_PENDIENTES).strip()
        if fisico not in {codigo for codigo, _ in FISICO_FILTROS}:
            fisico = FISICO_PENDIENTES
        digital = (data.get("digital") or "").strip()
        if digital not in {codigo for codigo, _ in DIGITAL_FILTROS}:
            digital = ""
        alerta = (data.get("alerta") or "").strip()
        if alerta not in {codigo for codigo, _ in ALERTA_FILTROS}:
            alerta = ""
        return cls(
            fisico=fisico,
            digital=digital,
            alerta=alerta,
            sucursal=(data.get("sucursal") or "").strip()[:120],
            q=(data.get("q") or "").strip()[:120],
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


def q_transporte(grupo: str) -> Q:
    """Condicion SQL equivalente a `GRUPO_TRANSPORTE == grupo` (terceros tiene prioridad sobre propio)."""
    tercero = Q(hoja_ruta__transporte_tipo__icontains="tercero")
    propio = Q(hoja_ruta__transporte_tipo__icontains="propio")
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


def remitos_de_control(
    empresa: Empresa, filtros: FiltrosControl, *, hoy: date | None = None, para_agregar: bool = False
) -> QuerySet[Remito]:
    """Todos los remitos de la empresa (sin restringir a los conformados), salvo los de hojas ANULADAS.

    Anota `digital_estado` y `digital_evidencia_id` con la evidencia mas relevante del remito.
    Con `para_agregar=True` devuelve el queryset base liviano (sin select_related, anotaciones ni orden)
    para usarlo en agregaciones de la Torre.
    """
    hoy = hoy or timezone.localdate()
    qs = Remito.objects.filter(empresa=empresa).exclude(hoja_ruta__estado=HojaRuta.Estado.ANULADA)
    if not para_agregar:
        evidencias = (
            Evidencia.objects.filter(remito=OuterRef("pk")).annotate(_prioridad=_PRIORIDAD_DIGITAL).order_by("_prioridad", "-fecha_carga", "-pk")
        )
        qs = qs.select_related("hoja_ruta", "recepcion_fisica_por").annotate(
            digital_estado=Subquery(evidencias.values("estado_validacion")[:1]),
            digital_evidencia_id=Subquery(evidencias.values("pk")[:1]),
        )

    if filtros.fisico == FISICO_PENDIENTES:
        qs = qs.filter(recepcion_fisica_at__isnull=True)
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
    return {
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
        "hoja_ruta", "recepcion_fisica_por"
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


@transaction.atomic
def marcar_recepcion_fisica(*, remito: Remito, user: User, observacion: str = "") -> tuple[Remito, bool]:
    """Marca el remito como recibido fisicamente. Idempotente: devuelve (remito, creada).

    Si ya estaba recibido no se modifica nada ni se duplica el evento (creada=False). No toca la
    Evidencia ni el estado del remito: el conformado digital es independiente.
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
