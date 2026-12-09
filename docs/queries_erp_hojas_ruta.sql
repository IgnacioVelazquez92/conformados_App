/*
  NOTA 2026-12-07: la query 1 de este archivo quedo REEMPLAZADA por la query validada en
  tracking/services/erp_queries.py (HOJA_POR_NUMERO_SQL), que usa la tabla intermedia
  RemitoFacturacionFiscalRemitoFacturacionFiscals_EntregaRepartoEntregaRepartoes y chofer = FletePropio.
  Se conserva solo como referencia de otras columnas (sucursal, estado, nota de venta). Las queries 2 y 3 siguen sin validar.
*/
/*
  Queries para /api/pharma/sql/ (solo SELECT, max 1000 filas, 15 s).
  Armadas por un agente a partir de EstudioQuerys (DDL docs/create_schema_completo_original.sql
  y queries de Ejemplos/ y salidas/). NO se ejecutaron todavia contra la base real.
  Valores a cambiar marcados con <<< CAMBIAR. Ver dudas abiertas en docs/integracion_api_griba.md.
*/

------------------------------------------------------------------------
-- 1. HOJAS DE RUTA: una fila por (hoja, remito, remito fiscal)
------------------------------------------------------------------------
WITH remitos_hoja AS (
    SELECT
        er.Oid  AS hoja_oid,
        rf.Oid  AS remito_oid,
        rff.Oid AS remito_fiscal_oid,
        MAX(erd.EstadoEnvio) AS remito_estado_envio
    FROM dbo.EntregaReparto er WITH (NOLOCK)
    JOIN dbo.EntregaRepartoDetalle erd WITH (NOLOCK)
         ON erd.EntregaReparto = er.Oid AND erd.GCRecord IS NULL
    JOIN dbo.RemitoFacturacionDetalle rfd WITH (NOLOCK)
         ON rfd.Oid = erd.RemitoFacturacionDetalle AND rfd.GCRecord IS NULL
    JOIN dbo.RemitoFacturacion rf WITH (NOLOCK)
         ON rf.Oid = rfd.RemitoFacturacion AND rf.GCRecord IS NULL
    LEFT JOIN dbo.RemitoFacturacionFiscalDetalle rffd WITH (NOLOCK)
         ON rffd.Oid = erd.RemitoFacturacionFiscalDetalle AND rffd.GCRecord IS NULL
    LEFT JOIN dbo.RemitoFacturacionFiscal rff WITH (NOLOCK)
         ON rff.Oid = rffd.RemitoFacturacionFiscal AND rff.GCRecord IS NULL
        AND (rff.Estado IS NULL OR rff.Estado <> 2)
    WHERE er.GCRecord IS NULL
      AND er.FechaHora >= '20261201'                          -- <<< CAMBIAR desde (incluido)
      AND er.FechaHora <  '20261208'                          -- <<< CAMBIAR hasta + 1 dia (excluido)
      AND (er.Estado IS NULL OR er.Estado <> 3)               -- <<< quitar para incluir anuladas
      -- AND er.Sucursal = '18A2966F-0C96-4C62-9A8E-CC134715B5A9'  -- <<< sucursal (GUID de "Entregas Suc. Cordoba.sql")
      -- AND er.Estado IN (0, 7)                              -- <<< ej: solo En proceso / En transito
    GROUP BY er.Oid, rf.Oid, rff.Oid
)
SELECT
    er.Oid          AS hoja_oid,
    er.Numero       AS nro_entrega,
    er.FechaHora    AS fecha,
    er.FechaEnvio   AS fecha_envio,
    er.Estado       AS estado_hoja,
    CASE er.Estado WHEN 0 THEN 'En proceso' WHEN 2 THEN 'Cerrado'
                   WHEN 3 THEN 'Anulado'    WHEN 7 THEN 'En transito' END AS estado_hoja_texto,
    er.TransporteTipo AS transporte_tipo,
    CASE er.TransporteTipo WHEN 0 THEN 'Transporte propio'
                           WHEN 1 THEN 'Transporte de terceros' END AS transporte_tipo_texto,
    COALESCE(pter.Nombre, ppro.ApellidosNombres, prod.Descripcion) AS flete,   -- SUPOSICION (duda 4)
    prod.Descripcion AS flete_vehiculo,
    LTRIM(RTRIM(CONCAT(ch.Nombre, ' ', ch.Apellido))) AS chofer,               -- SUPOSICION (duda 5)
    ppro.ApellidosNombres AS chofer_alt_personal,                              -- alternativa: FletePropio
    ac.ApellidosNombres AS acompanante,
    tr.Nombre       AS transporte,
    suc.Nombre      AS sucursal,
    rh.remito_oid,
    rh.remito_fiscal_oid,
    rff.Numero      AS remito_numero,
    cli.Nombre      AS cliente,
    COALESCE(pdf.Referencia, pdr.Referencia, '') AS subcliente,
    LTRIM(RTRIM(CONCAT(
        COALESCE(NULLIF(rf.Domicilio, ''), pde.Domicilio, pdr.Domicilio, ''),  -- SUPOSICION (duda 6)
        CASE WHEN COALESCE(NULLIF(rf.LocalidadEnvio, ''), loc.Nombre) IS NOT NULL
             THEN ', ' + COALESCE(NULLIF(rf.LocalidadEnvio, ''), loc.Nombre) ELSE '' END
    ))) AS direccion,
    rf.ObservacionEnvio AS observacion,
    rf.FechaHora    AS fecha_remito,
    nv.Numero       AS nota_venta,
    rh.remito_estado_envio
FROM remitos_hoja rh
JOIN dbo.EntregaReparto er WITH (NOLOCK) ON er.Oid = rh.hoja_oid
JOIN dbo.RemitoFacturacion rf WITH (NOLOCK) ON rf.Oid = rh.remito_oid
LEFT JOIN dbo.RemitoFacturacionFiscal rff WITH (NOLOCK) ON rff.Oid = rh.remito_fiscal_oid
LEFT JOIN dbo.Sucursal suc WITH (NOLOCK) ON suc.Oid = er.Sucursal
LEFT JOIN dbo.Empleado ch WITH (NOLOCK) ON ch.Oid = er.Empleado
LEFT JOIN dbo.Personal ac WITH (NOLOCK) ON ac.Oid = er.Acompaniante
LEFT JOIN dbo.Personal ppro WITH (NOLOCK) ON ppro.Oid = er.FletePropio
LEFT JOIN dbo.Persona  pter WITH (NOLOCK) ON pter.Oid = er.FleteTercero
LEFT JOIN dbo.Producto prod WITH (NOLOCK) ON prod.Oid = er.Flete
LEFT JOIN dbo.Persona  tr   WITH (NOLOCK) ON tr.Oid  = rf.Transporte
LEFT JOIN dbo.Persona  cli  WITH (NOLOCK) ON cli.Oid = COALESCE(rff.Cliente, rf.Cliente)
LEFT JOIN dbo.PersonaDomicilios pdf WITH (NOLOCK) ON pdf.Oid = rff.PersonaDomicilio AND pdf.GCRecord IS NULL
LEFT JOIN dbo.PersonaDomicilios pdr WITH (NOLOCK) ON pdr.Oid = rf.PersonaDomicilio  AND pdr.GCRecord IS NULL
LEFT JOIN dbo.PersonaDomicilios pde WITH (NOLOCK) ON pde.Oid = rf.DomicilioEnvio    AND pde.GCRecord IS NULL
LEFT JOIN dbo.Localidad loc WITH (NOLOCK) ON loc.Oid = COALESCE(pde.Localidad, pdr.Localidad)
LEFT JOIN dbo.NotaVenta nv WITH (NOLOCK) ON nv.Oid = rf.NotaVenta AND nv.GCRecord IS NULL
ORDER BY er.FechaHora, er.Numero, rff.Numero;


------------------------------------------------------------------------
-- 2. RETIROS POR SUCURSAL: remitos sin hoja de ruta con FechaRetirado
--    (criterio "sin hoja + FechaRetirado" = suposicion, el repo no usa FechaRetirado)
------------------------------------------------------------------------
SELECT
    rf.Oid  AS remito_oid,
    rff.Oid AS remito_fiscal_oid,
    rff.Numero AS remito_numero,
    cli.Nombre AS cliente,
    COALESCE(pdf.Referencia, pdr.Referencia, '') AS subcliente,
    LTRIM(RTRIM(CONCAT(
        COALESCE(NULLIF(rf.Domicilio, ''), pde.Domicilio, pdr.Domicilio, ''),
        CASE WHEN COALESCE(NULLIF(rf.LocalidadEnvio, ''), loc.Nombre) IS NOT NULL
             THEN ', ' + COALESCE(NULLIF(rf.LocalidadEnvio, ''), loc.Nombre) ELSE '' END
    ))) AS direccion,
    rf.ObservacionEnvio AS observacion,
    rf.FechaHora        AS fecha_remito,
    nv.Numero           AS nota_venta,
    rf.FechaRetirado    AS fecha_retirado,
    rf.FechaEntregado   AS fecha_entregado,
    COALESCE(rff.AutorizadoRecibir, rf.AutorizadoRecibir) AS autorizado_recibir,
    suc.Nombre          AS sucursal
FROM dbo.RemitoFacturacion rf WITH (NOLOCK)
LEFT JOIN dbo.RemitoFacturacionFiscal rff WITH (NOLOCK)
       ON rff.RemitoFacturacion = rf.Oid AND rff.GCRecord IS NULL
      AND (rff.Estado IS NULL OR rff.Estado <> 2)
LEFT JOIN dbo.Sucursal suc WITH (NOLOCK) ON suc.Oid = rf.Sucursal
LEFT JOIN dbo.Persona  cli WITH (NOLOCK) ON cli.Oid = COALESCE(rff.Cliente, rf.Cliente)
LEFT JOIN dbo.PersonaDomicilios pdf WITH (NOLOCK) ON pdf.Oid = rff.PersonaDomicilio AND pdf.GCRecord IS NULL
LEFT JOIN dbo.PersonaDomicilios pdr WITH (NOLOCK) ON pdr.Oid = rf.PersonaDomicilio  AND pdr.GCRecord IS NULL
LEFT JOIN dbo.PersonaDomicilios pde WITH (NOLOCK) ON pde.Oid = rf.DomicilioEnvio    AND pde.GCRecord IS NULL
LEFT JOIN dbo.Localidad loc WITH (NOLOCK) ON loc.Oid = COALESCE(pde.Localidad, pdr.Localidad)
LEFT JOIN dbo.NotaVenta nv WITH (NOLOCK) ON nv.Oid = rf.NotaVenta AND nv.GCRecord IS NULL
WHERE rf.GCRecord IS NULL
  AND rf.FechaRetirado IS NOT NULL
  AND rf.FechaRetirado >= '20261201'                          -- <<< CAMBIAR desde
  AND rf.FechaRetirado <  '20261208'                          -- <<< CAMBIAR hasta + 1 dia
  -- AND rf.Sucursal = '18A2966F-0C96-4C62-9A8E-CC134715B5A9' -- <<< sucursal
  AND NOT EXISTS (
        SELECT 1
        FROM dbo.RemitoFacturacionDetalle rfd WITH (NOLOCK)
        JOIN dbo.EntregaRepartoDetalle erd WITH (NOLOCK)
             ON erd.RemitoFacturacionDetalle = rfd.Oid AND erd.GCRecord IS NULL
        JOIN dbo.EntregaReparto er2 WITH (NOLOCK)
             ON er2.Oid = erd.EntregaReparto AND er2.GCRecord IS NULL
        WHERE rfd.RemitoFacturacion = rf.Oid AND rfd.GCRecord IS NULL)
  AND NOT EXISTS (
        SELECT 1 FROM dbo.EntregaReparto er3 WITH (NOLOCK)
        WHERE er3.RemitoFacturacion = rf.Oid AND er3.GCRecord IS NULL)
ORDER BY rf.FechaRetirado;


------------------------------------------------------------------------
-- 3. DIAGNOSTICO: valores de TransporteTipo
------------------------------------------------------------------------
SELECT er.TransporteTipo,
       CASE er.TransporteTipo WHEN 0 THEN 'Transporte propio'
                              WHEN 1 THEN 'Transporte de terceros' ELSE 'Otro / sin informar' END AS texto,
       COUNT(*) AS cantidad
FROM dbo.EntregaReparto er WITH (NOLOCK)
WHERE er.GCRecord IS NULL
GROUP BY er.TransporteTipo
ORDER BY er.TransporteTipo;
