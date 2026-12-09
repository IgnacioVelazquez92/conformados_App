"""Torre de control: indicadores del conformado fisico y digital de una empresa.

Todo se calcula con agregaciones en base de datos (Count/Avg con filter) sobre el queryset base de
`remitos_de_control(..., para_agregar=True)`; no se recorren remitos en Python. Las reglas de alerta
vienen de `control_conformados.q_alerta` (una sola definicion). Fisico y digital son independientes:
se informan como dos porcentajes separados y nunca se combinan.
"""

from __future__ import annotations

from datetime import date, timedelta

from django.db.models import (
    Avg,
    Case,
    CharField,
    Count,
    DateField,
    DurationField,
    Exists,
    ExpressionWrapper,
    F,
    OuterRef,
    Q,
    QuerySet,
    Value,
    When,
)
from django.db.models.functions import TruncDate, TruncMonth

from tracking.models import Empresa, Evidencia, Remito
from tracking.services.control_conformados import (
    FISICO_FILTROS,
    FISICO_TODOS,
    GRUPO_TRANSPORTE,
    TRANSPORTE_FILTROS,
    TRANSPORTE_LABELS,
    TRANSPORTE_PROPIO,
    TRANSPORTE_TERCEROS,
    FiltrosControl,
    q_alerta,
    remitos_de_control,
)

DIAS_POR_DEFECTO = 60
MAX_FILAS_TRANSPORTE = 50


def filtros_torre_desde_querydict(data, hoy: date) -> FiltrosControl:
    """Filtros de la Torre: despacho desde/hasta (por defecto ultimos 60 dias), sucursal, transporte y fisico."""

    def _fecha(nombre: str, defecto: date | None) -> date | None:
        if nombre not in data:
            return defecto
        texto = (data.get(nombre) or "").strip()
        if not texto:
            return None  # campo vaciado a proposito: sin limite
        try:
            return date.fromisoformat(texto)
        except ValueError:
            return defecto

    desde = _fecha("desde", hoy - timedelta(days=DIAS_POR_DEFECTO))
    hasta = _fecha("hasta", hoy)
    if desde and hasta and desde > hasta:
        desde, hasta = hasta, desde
    fisico = (data.get("fisico") or FISICO_TODOS).strip()
    if fisico not in {codigo for codigo, _ in FISICO_FILTROS}:
        fisico = FISICO_TODOS
    transporte = (data.get("transporte") or "").strip()
    if transporte not in {codigo for codigo, _ in TRANSPORTE_FILTROS}:
        transporte = ""
    return FiltrosControl(
        fisico=fisico,
        sucursal=(data.get("sucursal") or "").strip()[:120],
        desde=desde,
        hasta=hasta,
        transporte=transporte,
    )


def _pct(parte: int, total: int) -> float:
    return round(parte * 100 / total, 1) if total else 0.0


def _dias(promedio) -> float | None:
    """Convierte el promedio de la BD (timedelta) a dias con un decimal."""
    if promedio is None:
        return None
    return round(promedio.total_seconds() / 86400, 1)


def _base(empresa: Empresa, filtros: FiltrosControl, hoy: date) -> QuerySet[Remito]:
    """Queryset liviano con las anotaciones que usan las agregaciones: digital validado y dias transcurridos."""
    fin = Case(
        When(recepcion_fisica_at__isnull=False, then=TruncDate("recepcion_fisica_at")),
        default=Value(hoy, output_field=DateField()),
        output_field=DateField(),
    )
    return remitos_de_control(empresa, filtros, hoy=hoy, para_agregar=True).annotate(
        digital_validado=Exists(Evidencia.objects.filter(remito=OuterRef("pk"), estado_validacion=Evidencia.EstadoValidacion.VALIDADA)),
        dias=ExpressionWrapper(fin - F("hoja_ruta__fecha"), output_field=DurationField()),
    )


def _metricas(empresa: Empresa, hoy: date) -> dict:
    """Agregados comunes a todos los grupos (mismas definiciones para KPIs, meses, sucursales y transportes)."""
    return {
        "total": Count("pk"),
        "recibidos": Count("pk", filter=Q(recepcion_fisica_at__isnull=False)),
        "validados": Count("pk", filter=Q(digital_validado=True)),
        "alertas": Count("pk", filter=q_alerta("vencido", empresa, hoy) | q_alerta("por_vencer", empresa, hoy)),
        "demora": Avg("dias"),
    }


def _completar(fila: dict) -> dict:
    """Agrega pendientes, porcentajes (fisico y digital por separado) y demora en dias a una fila agregada."""
    total = fila["total"]
    fila["pendientes"] = total - fila["recibidos"]
    fila["pct_fisico"] = _pct(fila["recibidos"], total)
    fila["pct_digital"] = _pct(fila["validados"], total)
    fila["demora"] = _dias(fila["demora"])
    return fila


def calcular_torre(empresa: Empresa, filtros: FiltrosControl, hoy: date) -> dict:
    """Todos los paneles de la Torre para `empresa` y `filtros` (consultas agregadas, sin loops sobre remitos)."""
    qs = _base(empresa, filtros, hoy)
    metricas = _metricas(empresa, hoy)

    kpis = qs.aggregate(
        hojas=Count("hoja_ruta", distinct=True),
        sin_conformar=Count("pk", filter=q_alerta("vencido", empresa, hoy)),
        consultar=Count("pk", filter=q_alerta("por_vencer", empresa, hoy)),
        **metricas,
    )
    kpis["hojas"] = kpis["hojas"] or 0
    _completar(kpis)

    meses = [
        {**_completar(fila), "mes": fila["mes"]}
        for fila in qs.annotate(mes=TruncMonth("hoja_ruta__fecha")).values("mes").annotate(**metricas).order_by("mes")
    ]
    maximo = max((m["total"] for m in meses), default=0)
    for m in meses:
        m["ancho_recibidos"] = _pct(m["recibidos"], maximo)
        m["ancho_pendientes"] = _pct(m["pendientes"], maximo)

    sucursales = []
    for fila in (
        qs.values("hoja_ruta__sucursal", "hoja_ruta__deposito")
        .annotate(**metricas)
        .order_by("hoja_ruta__sucursal", "hoja_ruta__deposito")
    ):
        fila["sucursal"] = fila.pop("hoja_ruta__sucursal") or "Sin dato"
        fila["deposito"] = fila.pop("hoja_ruta__deposito") or "Sin dato"
        sucursales.append(_completar(fila))

    por_tipo = []
    for fila in qs.annotate(grupo=GRUPO_TRANSPORTE).values("grupo").annotate(**metricas).order_by("grupo"):
        fila["etiqueta"] = TRANSPORTE_LABELS.get(fila["grupo"], fila["grupo"])
        por_tipo.append(_completar(fila))

    # Detalle por transporte: terceros se agrupan solo por empresa; propio por chofer y vehiculo; sin dato solo por tipo.
    # (No se listan choferes ni vehiculos de terceros: es imposible mantenerlos.)
    por_transporte = []
    for fila in (
        qs.annotate(
            grupo=GRUPO_TRANSPORTE,
            empresa_vis=Case(When(grupo=TRANSPORTE_TERCEROS, then=F("hoja_ruta__transporte")), default=Value(""), output_field=CharField()),
            chofer_vis=Case(When(grupo=TRANSPORTE_PROPIO, then=F("hoja_ruta__chofer")), default=Value(""), output_field=CharField()),
            flete_vis=Case(When(grupo=TRANSPORTE_PROPIO, then=F("hoja_ruta__flete")), default=Value(""), output_field=CharField()),
        )
        .values("grupo", "empresa_vis", "flete_vis", "chofer_vis")
        .annotate(**metricas)
        .order_by("-total", "grupo", "empresa_vis", "flete_vis", "chofer_vis")[:MAX_FILAS_TRANSPORTE]
    ):
        fila["etiqueta"] = TRANSPORTE_LABELS.get(fila["grupo"], fila["grupo"])
        fila["transporte"] = fila.pop("empresa_vis") or "-"
        fila["flete"] = fila.pop("flete_vis") or "-"
        fila["chofer"] = fila.pop("chofer_vis") or "-"
        por_transporte.append(_completar(fila))

    return {"kpis": kpis, "meses": meses, "sucursales": sucursales, "por_tipo": por_tipo, "por_transporte": por_transporte}


def remitos_torre(empresa: Empresa, filtros: FiltrosControl, hoy: date) -> QuerySet[Remito]:
    """Remitos del detalle (para exportar a Excel): mismos filtros que los paneles, con la anotacion digital."""
    return remitos_de_control(empresa, filtros, hoy=hoy)
