"""Exportacion a Excel de remitos del Control de conformados (bandeja y Torre de control).

Recibe un queryset ya filtrado (`remitos_de_control`) y lo vuelca con los mismos estilos que
`panel_exportar_excel`. Una sola consulta (select_related + anotaciones): sin N+1 y sin limite de filas.
"""

from __future__ import annotations

from datetime import date
from io import BytesIO

from django.db.models import QuerySet
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from tracking.models import Empresa, Remito
from tracking.services.control_conformados import ALERTA_CONSULTAR, ALERTA_SIN_CONFORMAR, armar_fila

HEADERS = [
    "HDR",
    "Remito",
    "Cliente",
    "Subcliente",
    "Sucursal",
    "Deposito",
    "Tipo de transporte",
    "Transporte (empresa)",
    "Chofer",
    "Vehiculo/flete",
    "Nota de venta",
    "Fecha de despacho",
    "Fecha limite (entrega estimada)",
    "Recepcion fisica (fecha)",
    "Recepcion fisica (usuario)",
    "Estado digital",
    "Alerta",
    "Dias transcurridos",
    "Observacion del remito",
    "Observacion de la recepcion",
    "Fecha real de entrega",
    "Equipo de trabajo",
]
WIDTHS = [16, 18, 32, 24, 16, 18, 22, 24, 20, 24, 16, 16, 18, 20, 20, 20, 16, 12, 36, 30, 18, 24]
HEADER_ROW = 5
XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

_HEADER_FILL = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
_HEADER_FONT = Font(bold=True, color="FFFFFF", size=11)
_CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
_LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)
_ALERTA_FILL = {
    ALERTA_SIN_CONFORMAR: PatternFill(start_color="F8D7DA", end_color="F8D7DA", fill_type="solid"),
    ALERTA_CONSULTAR: PatternFill(start_color="FFF3CD", end_color="FFF3CD", fill_type="solid"),
}


def _celda_segura(ws, row: int, col: int, value):
    """Escribe un valor; los textos que parecen formula (=, +, -, @) se guardan como texto (evita inyeccion de formulas)."""
    cell = ws.cell(row=row, column=col, value=value)
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        cell.data_type = "s"
    return cell


def _fila_excel(remito: Remito, empresa: Empresa, hoy: date) -> list:
    fila = armar_fila(remito, empresa, hoy)
    hoja = fila["hoja"]
    recepcion = remito.recepcion_fisica_at
    return [
        hoja.nro_entrega,
        remito.numero,
        remito.cliente,
        remito.subcliente,
        hoja.sucursal,
        hoja.deposito,
        fila["transporte"]["label"],
        fila["transporte"]["empresa"],
        fila["chofer"],  # solo transporte propio
        fila["flete"],
        remito.nota_venta,
        hoja.fecha,
        fila["fecha_limite"],
        timezone.localtime(recepcion).replace(tzinfo=None) if recepcion else None,
        remito.recepcion_fisica_por.get_username() if remito.recepcion_fisica_por_id else "",
        fila["digital_label"],
        fila["alerta_label"],
        fila["dias"],
        remito.observacion,
        remito.recepcion_fisica_obs,
        remito.fecha_entrega_real,
        remito.equipo_trabajo,
    ]


def exportar_remitos_excel(
    remitos: QuerySet[Remito], empresa: Empresa, *, hoy: date, titulo: str, filtros_texto: str
) -> bytes:
    """Genera el .xlsx con una fila por remito (el queryset debe traer select_related de hoja y usuario)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Control de conformados"
    ws["A1"] = titulo
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = f"Empresa: {empresa.name} | Generado: {timezone.localtime().strftime('%d/%m/%Y %H:%M')}"
    ws["A3"] = f"Filtros: {filtros_texto}"
    for fila in (1, 2, 3):
        ws.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=6)

    for col, header in enumerate(HEADERS, start=1):
        cell = ws.cell(row=HEADER_ROW, column=col, value=header)
        cell.fill, cell.font, cell.alignment = _HEADER_FILL, _HEADER_FONT, _CENTER

    row = HEADER_ROW
    # Columnas con texto largo alineadas a la izquierda; el resto centradas.
    izquierda = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 15, 16, 19, 20, 22}
    for remito in remitos.iterator(chunk_size=2000):
        row += 1
        valores = _fila_excel(remito, empresa, hoy)
        for col, value in enumerate(valores, start=1):
            cell = _celda_segura(ws, row, col, value)
            cell.alignment = _LEFT if col in izquierda else _CENTER
            if col in (12, 13, 21):
                cell.number_format = "DD/MM/YYYY"
            elif col == 14:
                cell.number_format = "DD/MM/YYYY HH:MM"
        fill = _ALERTA_FILL.get(_alerta_codigo(valores[16]))
        if fill:
            ws.cell(row=row, column=17).fill = fill

    if row == HEADER_ROW:
        ws.cell(row=row + 1, column=1, value="No hay remitos para los filtros seleccionados.")
        ws.merge_cells(start_row=row + 1, start_column=1, end_row=row + 1, end_column=len(HEADERS))
        row += 1

    for index, width in enumerate(WIDTHS, start=1):
        ws.column_dimensions[ws.cell(row=HEADER_ROW, column=index).column_letter].width = width
    ws.freeze_panes = f"A{HEADER_ROW + 1}"
    ws.auto_filter.ref = f"A{HEADER_ROW}:{ws.cell(row=max(row, HEADER_ROW), column=len(HEADERS)).coordinate}"

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _alerta_codigo(label: str) -> str:
    return {"SIN CONFORMAR": ALERTA_SIN_CONFORMAR, "CONSULTAR": ALERTA_CONSULTAR}.get(label, "")
