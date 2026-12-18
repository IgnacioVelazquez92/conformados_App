"""Consultas SQL contra el ERP y su armado seguro.

`/api/<tenant>/sql/` no admite parametros `?`, por eso todo valor externo se valida con una
regex estricta antes de entrar al SQL. Las queries estan validadas contra la base real de pharma
(hojas ER0010017634 y ER0010017635).
"""

from __future__ import annotations

import re
from typing import Any

from tracking.services.erp_client import ErpApiQueryError, ejecutar_sql

NUMERO_HOJA_RE = re.compile(r"^ER\d{4,20}$")
# Remito fiscal: 'PPPPP-NNNNNNNN' (en datos reales 5 digitos, guion y 8 digitos; se admite algo mas de rango).
NUMERO_REMITO_RE = re.compile(r"^\d{4,6}-\d{4,10}$")
OID_RE = re.compile(r"^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$")
# EntregaReparto.Estado en el ERP: 3 = anulada (valores vistos: 0, 2, 3, 7).
ESTADO_HOJA_ANULADA = 3

# Una fila por remito fiscal de la hoja. El vinculo hoja <-> remito fiscal es la tabla intermedia
# (relacion muchos-a-muchos). Chofer = FletePropio, Flete = vehiculo (Producto).
# Sucursal = EntregaReparto.Sucursal -> Sucursal.Nombre (ej. TUCUMAN, CORDOBA). Deposito = deposito de origen
# mas frecuente en EntregaRepartoDetalle.Deposito -> Deposito.Nombre (None si la hoja no tiene detalle con deposito).
# En el ERP Deposito.Sucursal es FK: el deposito es hijo de una sucursal (no hay un "tipo" que los distinga).
HOJA_POR_NUMERO_SQL = """
SELECT
    er.Oid                  AS OidEntregaReparto,
    er.Numero               AS NumeroEntregaReparto,
    er.FechaHora            AS FechaEntregaReparto,
    er.Estado               AS EstadoEntregaReparto,
    CASE er.TransporteTipo
        WHEN 0 THEN 'Transporte Propio'
        WHEN 1 THEN 'Transporte de Terceros'
    END                     AS TipoTransporte,
    veh.Descripcion         AS Flete,
    chofer.ApellidosNombres AS Chofer,
    acomp.ApellidosNombres  AS Acompaniante,
    tercero.Nombre          AS TransporteTercero,
    suc.Nombre              AS Sucursal,
    (SELECT TOP 1 dep.Nombre
       FROM EntregaRepartoDetalle erd
       JOIN Deposito dep ON dep.Oid = erd.Deposito
      WHERE erd.EntregaReparto = er.Oid
        AND erd.GCRecord IS NULL
      GROUP BY dep.Nombre
      ORDER BY COUNT(*) DESC, dep.Nombre) AS Deposito,
    rff.Oid                 AS OidRemitoFiscal,
    rff.Numero              AS NumeroRemito,
    cli.Nombre              AS Cliente,
    pd.Referencia           AS SubCliente,
    rff.Observaciones       AS ObservacionesRemito,
    pd.Domicilio            AS Direccion,
    rff.FechaHora           AS FechaRemito,
    CAST(nv.Numero AS nvarchar(50)) AS NotaVenta,
    eq.Nombre               AS EquipoTrabajo
FROM EntregaReparto er
LEFT JOIN Personal chofer  ON chofer.Oid  = er.FletePropio
LEFT JOIN Personal acomp   ON acomp.Oid   = er.Acompaniante
LEFT JOIN Producto veh     ON veh.Oid     = er.Flete
LEFT JOIN Persona  tercero ON tercero.Oid = er.FleteTercero
LEFT JOIN Sucursal suc     ON suc.Oid     = er.Sucursal
LEFT JOIN RemitoFacturacionFiscalRemitoFacturacionFiscals_EntregaRepartoEntregaRepartoes x
       ON x.EntregaRepartoes = er.Oid
LEFT JOIN RemitoFacturacionFiscal rff
       ON rff.Oid = x.RemitoFacturacionFiscals
      AND rff.GCRecord IS NULL
LEFT JOIN Persona cli          ON cli.Oid = rff.Cliente
LEFT JOIN PersonaDomicilios pd ON pd.Oid  = rff.PersonaDomicilio
LEFT JOIN RemitoFacturacion rf ON rf.Oid  = rff.RemitoFacturacion
LEFT JOIN NotaVenta nv         ON nv.Oid  = rf.NotaVenta
LEFT JOIN EquipoTrabajo eq     ON eq.Oid  = nv.Equipo
WHERE er.GCRecord IS NULL
  AND er.Numero = '{numero}'
ORDER BY rff.Numero
"""

# Hojas de reparto a las que pertenece un remito fiscal (por numero u OID del remito). `{condicion}` solo
# recibe una igualdad ya validada con regex (ver `buscar_hojas_por_remito`). Un remito sin filas no esta
# asociado a ninguna hoja (ej. retiro por sucursal). EstadoEntregaReparto: 3 = anulada.
HOJAS_POR_REMITO_SQL = """
SELECT
    er.Oid      AS OidEntregaReparto,
    er.Numero   AS NumeroEntregaReparto,
    er.Estado   AS EstadoEntregaReparto,
    er.FechaHora AS FechaEntregaReparto,
    rff.Oid     AS OidRemitoFiscal,
    rff.Numero  AS NumeroRemito
FROM RemitoFacturacionFiscal rff
JOIN RemitoFacturacionFiscalRemitoFacturacionFiscals_EntregaRepartoEntregaRepartoes x
  ON x.RemitoFacturacionFiscals = rff.Oid
JOIN EntregaReparto er
  ON er.Oid = x.EntregaRepartoes
 AND er.GCRecord IS NULL
WHERE rff.GCRecord IS NULL
  AND {condicion}
ORDER BY er.FechaHora DESC
"""


def normalizar_numero_hoja(numero: str) -> str:
    """Devuelve el numero de hoja en mayusculas o levanta ErpApiQueryError si el formato no es valido."""
    limpio = (numero or "").strip().upper()
    if not NUMERO_HOJA_RE.match(limpio):
        raise ErpApiQueryError("Numero de hoja invalido: debe ser 'ER' seguido de digitos (ej: ER0010017635).")
    return limpio


def buscar_hoja_por_numero(tenant: str, numero: str) -> list[dict[str, Any]]:
    """Devuelve una fila por remito fiscal de la hoja (o una sola con remitos en None si no tiene).

    Lista vacia si la hoja no existe.
    """
    sql = HOJA_POR_NUMERO_SQL.format(numero=normalizar_numero_hoja(numero))
    return ejecutar_sql(tenant, sql).as_dicts()


def buscar_hoja_por_oid(tenant: str, oid: str) -> list[dict[str, Any]]:
    """Consulta una hoja por UUID validado, sin requerir importacion previa del QR."""
    import uuid
    try:
        valor = str(uuid.UUID(oid))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ErpApiQueryError("OID de hoja invalido.") from exc
    sql = HOJA_POR_NUMERO_SQL.replace("er.Numero = '{numero}'", f"er.Oid = '{valor}'")
    return ejecutar_sql(tenant, sql).as_dicts()


def normalizar_clave_remito(numero: str = "", oid: str = "") -> tuple[str, str]:
    """Valida el numero fiscal u OID de un remito y devuelve (campo SQL, valor) o levanta ErpApiQueryError.

    Es la unica puerta de entrada de valores externos a `HOJAS_POR_REMITO_SQL`: cualquier cosa que no
    sea un numero 'PPPPP-NNNNNNNN' o un UUID se rechaza antes de armar el SQL.
    """
    numero = (numero or "").strip()
    oid = (oid or "").strip()
    if oid:
        if not OID_RE.match(oid):
            raise ErpApiQueryError("OID de remito invalido.")
        return "rff.Oid", oid.upper()
    if not NUMERO_REMITO_RE.match(numero):
        raise ErpApiQueryError("Numero de remito invalido: debe ser como 00009-00028315.")
    return "rff.Numero", numero


def buscar_hojas_por_remito(tenant: str, *, numero: str = "", oid: str = "") -> list[dict[str, Any]]:
    """Devuelve una fila por cada hoja de reparto a la que pertenece el remito fiscal (vacia si ninguna)."""
    campo, valor = normalizar_clave_remito(numero=numero, oid=oid)
    sql = HOJAS_POR_REMITO_SQL.format(condicion=f"{campo} = '{valor}'")
    return ejecutar_sql(tenant, sql).as_dicts()
