# Control de conformados

Seguimiento de si cada remito volvio conformado. Todos los remitos existen desde la importacion de su hoja de ruta, por eso el estado "pendiente" es automatico (a diferencia de una planilla donde solo existe lo que alguien escaneo).

## Fisico vs digital (independientes)

- **Fisico**: el remito original volvio al deposito y alguien lo marco como recibido. Se guarda en `Remito.recepcion_fisica_at`, `recepcion_fisica_por` (usuario logueado) y `recepcion_fisica_obs`.
- **Digital**: existe `Evidencia` subida por el portal o la app. Estado mostrado = evidencia mas relevante del remito: validada > pendiente de revision > observada > rechazada; sin evidencia si no hay ninguna.
- No hay conformado automatico: marcar uno nunca cambia el otro. Subir evidencia no marca recepcion fisica y viceversa.
- No existe el concepto "puesto": quien lo hizo es el usuario logueado. Sucursal y deposito salen del ERP (`HojaRuta.sucursal`, `HojaRuta.deposito`), no se tipean.

## Fechas y alertas

- Fecha de despacho = `HojaRuta.fecha`. Fecha limite = despacho + `Empresa.dias_vencimiento_conformado` (default 2). La bandeja la muestra como "Entrega estimada (limite)" (equivale a la "fecha de entrega" de `main.py`).
- `Empresa.dias_aviso_consulta` (default 2). Ambos se editan en el admin de Django (Empresas).
- Sin recepcion fisica: **SIN CONFORMAR** si fecha limite < hoy; **CONSULTAR** si faltan <= `dias_aviso_consulta` dias para el limite (incluye el dia del limite); si no, "En plazo". Con recepcion fisica: sin alerta.
- Dias transcurridos = (fecha de recepcion o hoy) - fecha de despacho.
- Implementado en `tracking/services/control_conformados.py` (`calcular_alerta`); el filtro de alerta de la bandeja y los conteos de la Torre usan los mismos limites aplicados en SQL (`q_alerta`, una sola definicion; hay tests que verifican la coincidencia).
- Nota de venta (`Remito.nota_venta`): viene solo del ERP (`RemitoFacturacion.NotaVenta -> NotaVenta.Numero`); es opcional y la importacion por PDF/CSV nunca la pisa con vacio. Se muestra en la bandeja (y se busca por ella), en la previsualizacion y en la exportacion.
- Transporte: la bandeja muestra tipo de transporte y transporte (tercero); flete y chofer solo si el transporte es propio (ver "Chofer y vehiculo solo en transporte propio").
- Las hojas cerradas siguen mostrandose; las hojas ANULADAS se excluyen. Se muestran todos los remitos, tengan o no evidencia.

## Permisos

| Accion | Quien |
| --- | --- |
| Marcar recepcion fisica (`/panel/control/recepcion/`) | `RoleDefinition.can_recepcion_fisica` (Deposito y Jefe por defecto) |
| Ver la bandeja (`/panel/control/`) | `can_recepcion_fisica` o `can_audit_remitos` / `can_review_evidence` |
| Ver el conformado digital (solo lectura) | auditoria o `can_recepcion_fisica`; no habilita validar ni auditar |
| Ver la Torre de control (`/panel/control/torre/`) y exportarla | `RoleDefinition.can_ver_torre` (solo Jefe por defecto, migracion `0016`) o superusuario |
| Completar sucursal/deposito/nota de venta desde el ERP (boton en la Torre) | `can_completar_datos_erp` = `can_ver_torre` |
| Exportar la bandeja a Excel (`/panel/control/exportar/`) | igual que ver la bandeja |
| Revertir una recepcion | solo Jefe (`can_recepcion_fisica` + `can_review_evidence`) o superusuario; motivo obligatorio |

Todo se limita a la empresa activa de la sesion; un remito de otra empresa no se encuentra ni se puede marcar.

## Flujo del operador (Deposito)

1. Panel > "Recepcion fisica". El campo ya tiene foco.
2. Escanear el remito con pistola (Enter) o escribir el numero (`00009-00022221`, se auto-formatea), o usar el boton de camara para leer el QR (OID del remito).
3. Si existe: queda marcado como recibido y se muestra una tarjeta con hoja, cliente, direccion, estado digital y dias. Si ya estaba recibido, se muestra quien y cuando, sin duplicar ni generar otro evento.
4. Si el remito no esta cargado en la empresa, se busca en el ERP (tenant de `Empresa.erp_identifier`) y, si pertenece a una hoja de ruta, se importa esa hoja (origen "importacion automatica al escanear") y se marca el remito como recibido, todo en un paso. La pantalla avisa "Se importo la hoja ER... automaticamente desde el ERP". Reglas:
   - Entrada: numero fiscal (`00009-00028315`) u OID del remito (QR); se validan con regex estrictas antes de armar el SQL.
   - Si el remito figura en varias hojas se usa la mas reciente no anulada y se avisa.
   - Remito sin hoja en el ERP (retiro por sucursal): mensaje claro, no se registra (fuera de esta etapa).
   - Hoja anulada en el ERP (`Estado = 3`) o en el sistema: no se importa. Hoja ya CERRADA en el sistema: no se reimporta ni se reabre; el operador debe consultar con un jefe. Hoja existente y abierta: se actualiza para traer el remito faltante.
   - La consulta al ERP va fuera de la transaccion; importacion y marca de recepcion son una sola transaccion (sin recepciones a medias). Errores del ERP (caido, credenciales, etc.) se muestran amigables, nunca como 500.
   - Limite de frecuencia por usuario: `ERP_LOOKUP_RATE_LIMIT_COUNT` (20) por `ERP_LOOKUP_RATE_LIMIT_WINDOW_SECONDS` (60); solo cuenta las busquedas al ERP.
   - Sin `erp_identifier` en la empresa: mensaje "Importa primero su hoja de ruta".
5. Cada marca crea un `EventoTrazabilidad` (`recepcion_fisica`); una importacion automatica crea ademas los eventos `importacion` de la hoja y de cada remito (detalle con el usuario y el remito escaneado).

## Flujo del jefe

1. Bandeja: por defecto "pendientes de recepcion"; filtros por fisico, digital, alerta, sucursal y texto (remito, nota de venta, cliente, HDR y chofer; el chofer solo se busca en hojas de transporte propio). "Exportar Excel" baja los remitos con los mismos filtros activos (HDR, remito, cliente, sucursal, deposito, tipo y empresa de transporte (chofer y vehiculo solo si es propio), nota de venta, despacho, fecha limite, recepcion fisica y usuario, estado digital, alerta, dias, observaciones), sin limite de filas.
2. "Ver conformado" abre la evidencia mas relevante; el auditor tambien tiene "Detalle".
3. "Revertir recepcion" (con motivo) deja el remito pendiente y crea el evento `reversion_recepcion`.

## Torre de control (`/panel/control/torre/`)

Pantalla para jefatura (`can_ver_torre`), siempre de la empresa activa. Todo se calcula con agregaciones en base de datos (`tracking/services/torre_control.py`), no recorriendo remitos.

- Filtros: despacho desde/hasta (por defecto ultimos 60 dias; vaciar un campo quita el limite), sucursal, tipo de transporte (propio/terceros) y estado fisico (por defecto todos). Las hojas anuladas se excluyen.
- KPIs: remitos totales, hojas unicas, pendientes de recepcion fisica, en alerta (SIN CONFORMAR + CONSULTAR), demora promedio (dias transcurridos), y dos porcentajes SEPARADOS: % recibido fisicamente y % con conformado digital validado (fisico y digital no se mezclan).
- Volumen por mes de despacho con barras recibidos vs pendientes (Bootstrap `progress`, sin librerias JS).
- Resumen por sucursal y deposito (reemplaza "sede/puesto" de `main.py`): remitos, recibidos, digital validado, % de cada uno, demora y alertas.
- Propio vs terceros (comparacion lado a lado, evidencia para negociar convenios con terceros) y desempeno por transporte (los 50 con mas remitos): terceros agrupados solo por empresa; propio por chofer y vehiculo; sin dato solo por tipo.
- Conteo de alertas con enlace a la bandeja filtrada. El tipo de transporte sale de `HojaRuta.transporte_tipo` ("tercero" -> Terceros, "propio" -> Propio, otro -> Sin dato).
- "Imprimir / PDF" usa `window.print()` con `@media print` minimo; "Exportar Excel" reutiliza la exportacion de la bandeja (detalle de remitos con los mismos filtros de la torre).

## Columnas de transporte

La bandeja y el Excel separan el transporte (`control_conformados.transporte_para_mostrar`): si `transporte_tipo` contiene "tercero" (sin importar mayusculas) se muestra "Tercero" y la empresa (`HojaRuta.transporte`); si contiene "propio", "Propio" sin empresa; si no, el texto original o "-". Chofer y vehiculo (`flete`) van en otra columna (chofer arriba, vehiculo debajo en gris) y solo se muestran si el transporte es propio. El Excel trae "Tipo de transporte", "Transporte (empresa)", "Chofer" y "Vehiculo/flete" (estas dos vacias si no es propio); la Torre usa el mismo criterio. La bandeja usa un contenedor ancho (`brand-shell-wide`, bloques `shell_class`/`shell_class_main` de `base.html`); bajo 1400 px el limite y los dias se muestran debajo del despacho y en celular se ocultan (la tabla desplaza horizontalmente).

### Chofer y vehiculo solo en transporte propio

No se muestran choferes ni vehiculos de empresas de terceros (no se pueden mantener). La regla es solo de visualizacion, exportacion, agrupacion y busqueda: los datos importados (`HojaRuta.chofer`, `flete`, `acompanante`) no se modifican ni se borran, y la importacion no cambia.

- Regla unica: `control_conformados.chofer_vehiculo_para_mostrar` (usa `categoria_transporte`): solo `propio` devuelve chofer y flete; terceros y sin dato devuelven vacio. `armar_fila` expone `chofer` y `flete` ya filtrados.
- Bandeja: columna "Chofer / vehiculo" con un "-" tenue si no es propio; se mantienen el badge y la empresa del tercero.
- Busqueda libre: `remitos_de_control` solo coincide con `hoja_ruta.chofer` si la hoja es propia (`q_transporte`).
- Excel: columnas "Chofer" y "Vehiculo/flete" vacias si no es propio (la bandeja y la Torre comparten la exportacion).
- Torre (`torre_control.calcular_torre`, `por_transporte`): terceros se agrupan solo por empresa; propio por chofer y vehiculo; sin dato solo por tipo. Se mantienen las claves `etiqueta`, `transporte`, `chofer`, `flete` (con "-" donde no aplica).
- Previsualizaciones de importacion (`_hoja_preview.html`, `importar_excel.html`): chofer, flete y acompanante solo si el tipo de transporte es propio.
- Tests: `tracking/tests/test_transporte_propio.py`.

## Completar datos desde el ERP (hojas ya importadas)

Las hojas importadas por PDF antes de existir `sucursal`, `deposito` y `Remito.nota_venta` los tienen vacios. El comando los completa desde el ERP:

```text
python manage.py completar_datos_erp --dry-run          # solo informa, no escribe
python manage.py completar_datos_erp                    # aplica
python manage.py completar_datos_erp --empresa pharma --limit 50
python manage.py completar_datos_erp --numero ER0010017635
```

- Opciones: `--empresa <slug>` (por defecto todas las activas con `erp_identifier`), `--dry-run`, `--limit N` (por empresa), `--numero ER...`, `--pausa` (segundos entre consultas, 0.1 por defecto).
- Completa SOLO campos vacios; nunca pisa valores, cambia el estado de la hoja (puede estar cerrada/anulada), crea o borra remitos, ni toca recepcion fisica o evidencias. Remito emparejado por `remito_uid` (OidRemitoFiscal) y, si no, por numero.
- Hojas inexistentes en el ERP o con numero que no cumple `ER` + digitos se saltean y se listan al final. Si el ERP no esta disponible o falta la API key, corta con un mensaje claro; lo ya procesado queda guardado (una transaccion por hoja). Un error en una hoja no frena las demas.
- Idempotente. Cada hoja modificada deja un `EventoTrazabilidad` de tipo importacion: "Datos completados desde el ERP (comando): sucursal, depósito, N notas de venta".
- **Desde la web (Torre de control)**: si hay hojas con datos pendientes, la Torre muestra un aviso con el boton **Completar datos del ERP en segundo plano**. Requiere `can_ver_torre` (Jefe y superusuario; funcion `can_completar_datos_erp`). Crea una `TareaCompletarErp` y un hilo del proceso web procesa **una hoja por vez** (pausa de 0,3 s entre consultas al ERP) hasta terminar, sin bloquear la operacion; reutiliza `completar_empresa` (mismas reglas: solo rellena vacios y deja `EventoTrazabilidad`). La Torre muestra una barra de progreso (X de N, completadas, sin cambios, salteadas, con error) que se actualiza sola cada 3 s (`GET /panel/control/torre/completar-erp/estado/`) y botones **Cancelar** y **Reanudar**. Una sola tarea activa por empresa. Si el ERP no responde o falta `API_KEY_GRIBA`, la tarea queda **cortada** con el motivo (lo ya procesado queda guardado) y se reanuda desde donde quedo. Limite: no hay worker externo, asi que un reinicio o deploy del servidor mata el hilo; la tarea queda "en curso" sin latido (>2 min) y se muestra como interrumpida para **Reanudar** (idempotente: solo rellena vacios). Tambien se puede iniciar desde el admin (accion "Completar datos del ERP en segundo plano" en Empresas) y seguir/cancelar/reanudar en "Tareas de completar datos del ERP".
- Local: con `API_KEY_GRIBA` en el entorno, correr primero `--dry-run`. Railway: `railway run python manage.py completar_datos_erp --dry-run` y luego sin `--dry-run` (o desde la shell del servicio). Es una tarea manual: NO se agrega al arranque (Procfile).

## Fuera de alcance de esta version

Retiros por sucursal sin hoja de ruta (se avisa al escanear) y marcar recepcion desde la app movil.
