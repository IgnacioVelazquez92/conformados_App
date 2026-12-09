# Integración con la API del ERP (api_griba)

Documento de referencia para conectar este proyecto (Django, `tracking/`) al ERP de Griba a través de la API interna de estadística. Es un resumen de lo relevante para conformados; la fuente completa es el repo `api_griba` (`api/INTEGRACION.md`, Swagger en `/api/docs/`).

> Estado (2026-12-07): el cliente de la API, la query de hoja de ruta y el importador por número de entrega (`tracking/services/import_erp.py`, pantalla `/panel/importar/erp/`) ya existen. Mapeo verificado contra pharma con `ER0010017635` (7 remitos). Ver "Plan de adopción" y "Cómo usarlo".

## 1. Qué es la API

- Repo: `https://github.com/ivelazquez-pha/Api-Estadistica` (rama `main`). Verificado el 2026-12-07 que la copia local coincide con `origin/main` (último commit `b252066`).
- Django REST Framework, **solo lectura** sobre las bases SQL Server del ERP. Nunca escribe.
- Host de producción: `https://api.pharmacenter.com.ar`
- **Accesible desde Railway** (no requiere VPN). La conexión directa a SQL Server sí requiere VPN, por eso **no se usa**.
- Multi-tenant: la empresa va en la URL: `/api/<tenant>/<entidad>/`

| Slug (`<tenant>`) | Empresa |
|---|---|
| `pharma` | Pharma Center |
| `fenix` | Fenix |
| `dynamic` | Dynamic |
| `saludrenal` | Salud Renal |

Esto mapea directo a `Empresa` de este proyecto. Propuesta: guardar el slug del tenant en `Empresa.erp_identifier` (campo existente, hoy sin uso).

## 2. Autenticación

- Header en cada llamada: `Authorization: Api-Key <key>` (con el prefijo y un espacio).
- La key la genera un usuario de la API en `https://api.pharmacenter.com.ar/mis-api-keys/`. Se muestra **una sola vez**.
- Permisos por grupos del usuario: `tenant:<slug>` (qué empresas), `entidad:<nombre>` (qué datos) y `sql:libre` (solo para `/sql/`).
- **La key va en variable de entorno** (Railway), nunca en el código ni en el repo. No reutilizar las credenciales hardcodeadas de `main.py` (conexión directa a SQL Server): ese camino queda descartado.

Variables de entorno que lee el cliente:

- `API_KEY_GRIBA`: key de la API (obligatoria; también se acepta `ERP_API_KEY` como alias). Está en `.env` local (ignorado por git) y debe cargarse en Railway.
- `ERP_API_BASE_URL`: opcional, default `https://api.pharmacenter.com.ar`.
- `ERP_API_TIMEOUT_SECONDS`: opcional, default 30.

El cliente no carga `.env` por sí mismo: lee `os.environ`. En local hay que exportar las variables o cargar `.env` antes de usarlo.

## 3. Formato de las respuestas

- JSON paginado: `{"count": N, "next": "...", "previous": "...", "results": [...]}`.
- 50 filas por página por defecto; máximo 500 con `?page_size=500`.
- `?search=texto` busca "contiene" en los campos de texto más usados de la entidad.
- Cada entidad puede tener filtros propios; ver Swagger (`/api/docs/`, requiere login por sesión en `/accounts/login/`).
- El nombre de la entidad en la URL es el nombre real de la tabla del ERP, en minúsculas y con guiones.

## 4. Endpoints útiles para conformados

Endpoints dedicados (verificados en el código de `api_griba/api/`):

| Endpoint | Tabla ERP | Para qué nos sirve |
|---|---|---|
| `/api/<tenant>/entrega-reparto/` | `EntregaReparto` | La hoja de ruta (HDR): número, fechas, sucursal, vínculo a remito. Equivale a `HojaRuta`. |
| `/api/<tenant>/entrega-reparto-detalle/` | `EntregaRepartoDetalle` | Líneas de la HDR, con `FechaEnvio` y vínculo al detalle de remito. |
| `/api/<tenant>/remito-facturacion/` | `RemitoFacturacion` | Remito con cliente, sucursal, domicilio, `FechaEntregado`, `FechaRetirado`, transporte, nota de venta. |
| `/api/<tenant>/remito-facturacion-fiscal/` | `RemitoFacturacionFiscal` | Remito fiscal (el número que figura en el papel). |
| `/api/<tenant>/personal/` | `Personal` | Conductores y acompañantes. |
| `/api/<tenant>/notas-venta/` | `NotaVenta` | NV asociada al remito. |

### Query validada de hoja de ruta

Validada el 2026-12-07 contra pharma con las hojas `ER0010017634` (5 remitos) y `ER0010017635` (7 remitos). Está en `tracking/services/erp_queries.py` (`HOJA_POR_NUMERO_SQL`). Devuelve **una fila por remito fiscal**.

| Dato en la app | Origen en el ERP |
|---|---|
| `HojaRuta.oid` | `EntregaReparto.Oid` |
| `HojaRuta.nro_entrega` | `EntregaReparto.Numero` (ej: `ER0010017635`) |
| `HojaRuta.fecha` | `EntregaReparto.FechaHora` |
| `HojaRuta.transporte_tipo` | `EntregaReparto.TransporteTipo`: 0 = Transporte Propio, 1 = Transporte de Terceros |
| `HojaRuta.flete` | `EntregaReparto.Flete` -> `Producto.Descripcion` (el vehículo se carga como producto) |
| `HojaRuta.chofer` | `EntregaReparto.FletePropio` -> `Personal.ApellidosNombres` |
| `HojaRuta.acompanante` | `EntregaReparto.Acompaniante` -> `Personal.ApellidosNombres` |
| `HojaRuta.transporte` | `EntregaReparto.FleteTercero` -> `Persona.Nombre` (vacío si el transporte es propio; rama sin probar con una hoja de terceros) |
| `Remito.remito_uid` | `RemitoFacturacionFiscal.Oid` (es el que lleva el QR físico, confirmado) |
| `Remito.numero` | `RemitoFacturacionFiscal.Numero` (ej: `00009-00028315`) |
| `Remito.cliente` | `Persona.Nombre` por `RemitoFacturacionFiscal.Cliente` |
| `Remito.subcliente` | `PersonaDomicilios.Referencia` (vacío si el cliente no tiene subcliente) |
| `Remito.direccion` | `PersonaDomicilios.Domicilio` |
| `Remito.observacion` | `RemitoFacturacionFiscal.Observaciones` |
| `Remito.fecha` | `RemitoFacturacionFiscal.FechaHora` |

Vínculo hoja a remito fiscal: tabla intermedia `RemitoFacturacionFiscalRemitoFacturacionFiscals_EntregaRepartoEntregaRepartoes` (`EntregaRepartoes` = hoja, `RemitoFacturacionFiscals` = remito). El camino por `EntregaRepartoDetalle.RemitoFacturacionFiscalDetalle` da los mismos remitos pero repite uno por línea de detalle, y `rff.EntregaRepartoDetalle = erd.Oid` no devuelve nada.

La query actual tambien trae sucursal, deposito, nota de venta y `EstadoEntregaReparto` (0 En proceso, 2 Cerrado, 3 Anulado, 7 En transito). El parser conserva este ultimo como `estado_erp` para impedir importar hojas anuladas desde la app; no reemplaza el estado operativo local. Sigue pendiente `fecha_envio` por remito. `buscar_hoja_por_oid(...)` reutiliza la query con UUID validado para abrir el QR de una hoja aun no importada.

### Codificación de caracteres

Las tildes y la Ñ (`RIÑON`, `NUÑES`, `N°`) llegan correctas. La base guarda `nvarchar` (Unicode) y la API devuelve UTF-8 válido: Python recibe `\xd1` y `\xba`. El `�` que se veía al probar era del terminal de la consola, que no decodificaba bien la salida; no es un problema de la API ni de SQL Server. No hace falta normalizar nada al importar.

### Errores de la API

La API responde HTTP 400 aunque falle la conexión a SQL Server (`Login timeout expired`, `HYT00`). El cliente lo distingue y lo convierte en `ErpApiUnavailableError`; un SQL rechazado es `ErpApiQueryError`; 401/403 es `ErpApiAuthError`.

Pistas relevantes ya visibles en `RemitoFacturacion`:

- `FechaRetirado` y `FechaEntregado`: probablemente distinguen retiro por sucursal de entrega por reparto.
- `Sucursal`, `DomicilioEnvio`, `ObservacionEnvio`, `Transporte`, `Fletero`, `Personal`: datos logísticos del remito.
- Un `Oid` es UUID: coincide con el `remito_oid` / `oid` que este proyecto usa como identificador.

## 5. Endpoint `/sql/` (escape hatch)

Cuando falta un endpoint dedicado, `/api/<tenant>/sql/` ejecuta un `SELECT` propio contra la base de esa empresa.

```bash
curl -X POST 'https://api.pharmacenter.com.ar/api/pharma/sql/' \
  -H 'Authorization: Api-Key <key>' \
  -H 'Content-Type: text/plain' \
  --data-binary 'SELECT TOP 10 Oid, Numero FROM EntregaReparto WHERE GCRecord IS NULL'
```

Reglas:

- Requiere además el grupo `sql:libre` en el usuario dueño de la key.
- Solo `SELECT` / `WITH ... SELECT`, una única sentencia. El login de base tiene solo lectura a nivel motor.
- Máximo 1000 filas y 15 segundos por consulta.
- `GET /sql/?query=...` para consultas cortas de una línea; `POST` con el SQL en el body (`text/plain`) para cualquier otra.
- Filtrar siempre `GCRecord IS NULL` (convención XAF/Griba: registros no borrados).
- Pensado para consultas puntuales. Si una consulta se repite, pedir que se agregue como endpoint dedicado en `api_griba`.

Decisión para este proyecto: usar endpoints dedicados cuando existan y `/sql/` para las consultas de armado de HDR que cruzan varias tablas (una sola llamada en lugar de varias). Las consultas con valores externos (por ejemplo un número escaneado) deben validarse y escaparse antes de armar el SQL, porque `/sql/` recibe texto, no parámetros `?`. Validar el formato (UUID o patrón numérico) con una regex estricta y rechazar todo lo demás.

## 6. Plan de adopción

Cambios previstos, en orden:

1. **Cliente de la API** — HECHO. `tracking/services/erp_client.py` (transporte con biblioteca estándar, sin dependencias nuevas) y `tracking/services/erp_queries.py` (SQL y validación del número). Tests en `tracking/tests/test_erp_client.py` (se corren con `python -m unittest tracking.tests.test_erp_client`).
2. **Importación de HDR por consulta** — HECHO (`tracking/services/import_erp.py`, vista `panel_importar_erp`, migración `0013`). Servicio que arma el mismo dict que producen `parse_hoja_ruta_pdf` / `parse_csv_file` y lo entrega a `_import_parsed_hoja` (`tracking/services/import_pdf.py`). Se reutilizan eventos de trazabilidad, estado `ANULADA` y unicidad `(empresa, oid)`. El PDF y el CSV quedan como respaldo.
3. **Retiro por sucursal** — PENDIENTE (los retiros sin hoja se informan en la recepcion fisica pero no se registran). Hoy todo `Remito` cuelga de una `HojaRuta` obligatoria. Camino recomendado: `HojaRuta` sintética de tipo "retiro" por sucursal/día, generada desde remitos con `FechaRetirado` y sin HDR. Alternativa más limpia pero más invasiva: hacer la hoja opcional en `Remito`.
4. **App Android para conductores** - prototipo Kotlin/Compose en `android-app/`, con API propia DRF en `mobile_api/`. Resuelve remito directo usando las consultas existentes, importa su hoja automaticamente si falta, sin registrar recepcion fisica. Alternativa por hoja, captura documental y cola local. Contrato en `docs/api_app_android.md`. Retiros sin hoja siguen pendientes.

Antes del punto 2 conviene agregar tests mínimos al importador, porque hoy el repo no tiene.

### Cómo usarlo (importación por número)

Configuración por empresa: el tenant sale **solo** de `Empresa.erp_identifier` (admin de Django > Empresas). La migración `0013` lo completa si está vacío: Pharmacenter=`pharma`, Salud Renal=`saludrenal`, Dynamic=`dynamic`. Fenix no existe como Empresa en el sistema: al crearla desde el admin cargar `fenix`. Empresa sin tenant: la pantalla muestra un aviso y no consulta nada (no se adivina otro tenant). Además hay que definir `API_KEY_GRIBA` en el entorno (Railway) y que la key tenga el grupo `tenant:<slug>` de cada empresa.

Flujo del usuario:

1. En el panel, elegir la empresa activa y tocar "Importar desde ERP".
2. Escribir solo el número de entrega reparto (ej. `ER0010017635`) y tocar Previsualizar.
3. Se muestra la misma previsualización que el PDF (cabecera + tabla de remitos). Nada se escribe todavía.
4. Tocar "Confirmar importación": se vuelve a consultar el ERP y se importa a la empresa activa con eventos de trazabilidad ("Hoja importada desde el ERP (API)").

Notas: una hoja importada por API no tiene PDF; si ya tenía `archivo_pdf_original` se conserva. Las hojas anuladas no se reimportan. Errores (ERP caído, key/permisos, hoja inexistente o sin remitos, datos faltantes como dirección o cliente) se muestran en pantalla con mensajes legibles.

### Sucursal y deposito de despacho (Control de conformados)

`HOJA_POR_NUMERO_SQL` trae dos campos nuevos por hoja, guardados en `HojaRuta.sucursal` y `HojaRuta.deposito` y mostrados en la previsualizacion:

- `Sucursal` = `EntregaReparto.Sucursal` -> `Sucursal.Nombre`.
- `Deposito` = deposito de origen mas frecuente de la hoja: `EntregaRepartoDetalle.Deposito` -> `Deposito.Nombre` (subconsulta `TOP 1 ... GROUP BY ... ORDER BY COUNT(*) DESC`; `NULL` si la hoja no tiene detalle). `RemitoFacturacionDetalle.Deposito` dio el mismo valor en las hojas probadas.

Hallazgos reales (pharma, solo lectura):

- Sucursal y deposito SON entidades distintas con relacion: `Deposito.Sucursal` es FK a `Sucursal` (el deposito es hijo de una sucursal). No existe un "tipo" que los diferencie; `Deposito` solo tiene flags (`EsDepositoVenta`, `EsService`, `EsSala`, `ConsumoInterno`, `Predeterminado`, `Estado`).
- Sucursales (`Sucursal.Nombre`): TUCUMAN, CORDOBA, BUENOS AIRES, CATAMARCA, FABRICA, OBRA.
- ER0010017635 y ER0010017634: sucursal TUCUMAN, deposito "Centro de Distribucion" (que pertenece a TUCUMAN).
- ER0020017765 (Cordoba): sucursal CORDOBA, deposito "Deposito Nutricion CBA"; tambien existe "Deposito Drogueria CBA". Mezcla vista desde 2026-09: TUCUMAN/Centro de Distribucion (976 hojas), CORDOBA/Nutricion CBA (566), CORDOBA/Drogueria CBA (231), TUCUMAN/Deposito Tucuman (70), ademas de casos sueltos.
- Casos a tener en cuenta: hojas sin detalle (deposito NULL, ~42 por sucursal en el periodo), hojas con mas de un deposito (raro; se guarda el mas frecuente) y hojas despachadas desde un deposito de OTRA sucursal (ej. ER0020017771: sucursal CORDOBA, deposito "Centro de Distribucion" de TUCUMAN).

El import por PDF/CSV no trae estos datos y nunca pisa con vacio los ya cargados.

### Remito -> hoja de ruta y nota de venta (escaneo de recepcion fisica)

Cuando el operador escanea un remito cuya hoja no esta importada, `tracking/services/recepcion_erp.py` consulta `HOJAS_POR_REMITO_SQL` (`erp_queries.buscar_hojas_por_remito`) con el numero fiscal (`RemitoFacturacionFiscal.Numero`, ej. `00009-00028315`) o el OID del remito fiscal (el QR). Devuelve una fila por hoja: `OidEntregaReparto`, `NumeroEntregaReparto`, `EstadoEntregaReparto`, `FechaEntregaReparto`, `OidRemitoFiscal`, `NumeroRemito`. Vinculo: `RemitoFacturacionFiscalRemitoFacturacionFiscals_EntregaRepartoEntregaRepartoes` (`RemitoFacturacionFiscals` = remito, `EntregaRepartoes` = hoja), con `GCRecord IS NULL` en remito y hoja.

Validacion previa (el endpoint `/sql/` no admite parametros): numero `^\d{4,6}-\d{4,10}$` o UUID; todo lo demas se rechaza con `ErpApiQueryError` antes de armar el SQL y sin llamar a la API (tests en `tracking/tests/test_recepcion_erp.py`).

Hallazgos reales (pharma, solo lectura):

- `00009-00028315` y `00019-00003481` -> ER0010017635; `00019-00003832` -> ER0010017634; el OID `212899D7-2601-4297-9C84-220FBC5E0942` resuelve al mismo remito `00009-00028315`. Las tres hojas con `EntregaReparto.Estado = 2`.
- `EntregaReparto.Estado` toma los valores 0 (48 hojas), 2 (16621), 3 (578) y 7 (517). Se trata `3` como ANULADA (criterio pedido); el significado de 0 y 7 no esta documentado en el ERP y NO se bloquean.
- Formato de `RemitoFacturacionFiscal.Numero`: 99,9 % `PPPPP-NNNNNNNN` (5 + 8 digitos, longitud 14); solo 4 registros no cumplen (ej. `RFF001...`, `0002-0...`) y quedan fuera de la busqueda automatica.
- En remitos desde 2026-06 no se encontro ninguno asociado a mas de una hoja (el caso "varias hojas" es raro; el codigo elige la mas reciente no anulada y avisa).
- Remitos recientes sin fila en la tabla intermedia (ej. `00007-00048486`, del dia): no pertenecen a ninguna hoja (retiros por sucursal u otros). Se informa al operador y quedan fuera de esta etapa.

Nota de venta: `RemitoFacturacionFiscal.RemitoFacturacion` -> `RemitoFacturacion.NotaVenta` -> `NotaVenta.Numero`. En `HOJA_POR_NUMERO_SQL` se trae como `NotaVenta` con `CAST(nv.Numero AS nvarchar(50))` (en el DDL `NotaVenta.Numero` es `nvarchar(MAX)`; en datos reales mide 12, ej. `NV0010051671`, y el CAST acota el tamaño al `Remito.nota_venta` max_length=50). Los dos JOIN son por clave primaria (no duplican filas). En remitos desde 2026-11-01, ~48 % no tiene nota de venta (queda vacia). ER0010017635: `00009-00028315` -> NV0010051671, `00019-00003481` -> NV0010051089; ER0010017634: `00019-00003832` -> NV0010051788.

## 7. Reglas de seguridad

- Ninguna credencial en código ni en el repo; solo variables de entorno.
- No loguear la API key ni incluirla en mensajes de error.
- La key es solo lectura, pero da acceso a datos de clientes: usar la mínima combinación de grupos `tenant:` / `entidad:` necesaria.
- `sql:libre` amplía el alcance a cualquier tabla de la empresa; asignarlo solo si el flujo lo necesita.
- Si una key se filtra: revocarla en `/mis-api-keys/` y generar otra.
