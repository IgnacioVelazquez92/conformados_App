# Control de conformados

Seguimiento de si cada remito volvio conformado. Todos los remitos existen desde la importacion de su hoja de ruta, por eso el estado "pendiente" es automatico (a diferencia de una planilla donde solo existe lo que alguien escaneo).

## Fisico vs digital (independientes)

- **Fisico** = RECEPCION del conformado (el remito firmado vuelve al deposito): `recepcion_fisica_*`, etiqueta "Recepcion del conformado" / "Recibido". Es lo UNICO que apaga las alertas.
- **Salida** (etapa previa, primer escaneo): `Remito.salida_at` / `salida_por` / `salida_obs` (migracion `0019`). No afecta las alertas. Se guarda en `Remito.recepcion_fisica_at`, `recepcion_fisica_por` (usuario logueado) y `recepcion_fisica_obs`.
- **Digital**: existe `Evidencia` subida por el portal o la app. Estado mostrado = evidencia mas relevante del remito: validada > pendiente de revision > observada > rechazada; sin evidencia si no hay ninguna.
- No hay conformado automatico: marcar uno nunca cambia el otro. Subir evidencia no marca recepcion fisica y viceversa.
- No existe el concepto "puesto": quien lo hizo es el usuario logueado. Sucursal y deposito salen del ERP (`HojaRuta.sucursal`, `HojaRuta.deposito`), no se tipean.

## Fechas y alertas

- Fecha de despacho = `HojaRuta.fecha`. Fecha limite = despacho + `Empresa.dias_vencimiento_conformado` (default 2). La bandeja la muestra como "Entrega estimada (limite)" (equivale a la "fecha de entrega" de `main.py`).
- `Empresa.dias_aviso_consulta` (default 2). Ambos se editan en el admin de Django (Empresas).
- Sin recepcion fisica: **SIN CONFORMAR** si fecha limite < hoy; **CONSULTAR** si faltan <= `dias_aviso_consulta` dias para el limite (incluye el dia del limite); si no, "En plazo". Con recepcion fisica: sin alerta.
- Dias transcurridos = (fecha de recepcion o hoy) - fecha de despacho.
- Implementado en `tracking/services/control_conformados.py` (`calcular_alerta`); el filtro de alerta de la bandeja y los conteos de la Torre usan los mismos limites aplicados en SQL (`q_alerta`, una sola definicion; hay tests que verifican la coincidencia).
- Equipo de trabajo (`Remito.equipo_trabajo`): viene solo del ERP (`NotaVenta.Equipo -> EquipoTrabajo.Nombre`), opcional, nunca se pisa con vacio; `completar_datos_erp` lo rellena si esta vacio. Se muestra bajo la nota de venta en la bandeja, es filtro (select con los equipos existentes de la empresa, igualdad exacta) y es la ultima columna de la exportacion.
- Nota de venta (`Remito.nota_venta`): viene solo del ERP (`RemitoFacturacion.NotaVenta -> NotaVenta.Numero`); es opcional y la importacion por PDF/CSV nunca la pisa con vacio. Se muestra en la bandeja (y se busca por ella), en la previsualizacion y en la exportacion.
- Transporte: la bandeja muestra tipo de transporte y transporte (tercero); flete y chofer solo si el transporte es propio (ver "Chofer y vehiculo solo en transporte propio").
- Las hojas cerradas siguen mostrandose; las hojas ANULADAS se excluyen. Se muestran todos los remitos, tengan o no evidencia.

## Permisos

| Accion | Quien |
| --- | --- |
| Escanear (salida y recepcion del conformado) en la bandeja `/panel/control/` y editar la fecha posible de entrega | `RoleDefinition.can_recepcion_fisica` (Deposito y Jefe por defecto) |
| Ver todos los remitos de la bandeja y filtrar por usuario que escaneo | Jefe (`can_ver_torre`), superusuario y auditores sin permiso de escaneo; el resto (deposito, etc.) ve solo lo que escaneo el mismo + el remito recien escaneado/importado en su sesion |
| Ver la bandeja (`/panel/control/`) | `can_recepcion_fisica` o `can_audit_remitos` / `can_review_evidence` |
| Ver el conformado digital (solo lectura) | auditoria o `can_recepcion_fisica`; no habilita validar ni auditar |
| Ver la Torre de control (`/panel/control/torre/`) y exportarla | `RoleDefinition.can_ver_torre` (SOLO el rol `jefe`: la migracion `0018` pone el flag en False al resto y `can_ver_torre` exige ademas `rol == "jefe"`) o superusuario. Todas las vistas de la Torre (incluidas completar-erp, estado, cancelar, reanudar y exportar) rechazan a los demas y la tarjeta del panel no se muestra |
| Completar sucursal/deposito/nota de venta desde el ERP | solo admin de Django (accion en Empresas, superusuario/staff con permiso) o el comando `completar_datos_erp`; NO esta en la Torre |
| Exportar la bandeja a Excel (`/panel/control/exportar/`) | igual que ver la bandeja |
| Revertir una recepcion | solo Jefe (`can_recepcion_fisica` + `can_review_evidence`) o superusuario; motivo obligatorio |

Todo se limita a la empresa activa de la sesion; un remito de otra empresa no se encuentra ni se puede marcar.

## Flujo del operador (Deposito) — escaneo en la bandeja, dos etapas

`/panel/control/recepcion/` ya no existe como pantalla (redirect a `/panel/control/`). El escaneo vive arriba de la bandeja; solo lector (pistola), sin camara.

1. La barra de escaneo tiene el foco siempre y autoformatea el numero (`00009-00022221`); el lector envia Enter. `POST /panel/control/escanear/` ubica el remito (o lo importa del ERP, ver abajo) y filtra la bandeja a el (`?remito=<id>`). Escanear NO marca nada.
2. La tarjeta de confirmacion dice que accion hara, segun el estado del remito:
   - **Sin salida → SALIDA** (1.er escaneo): pide la **fecha posible de entrega** (obligatoria; atajos Hoy/Manana/+2/+3) y confirma con Enter (`POST .../remitos/<id>/salida/`). Crea el evento `salida` y `fecha_entrega`. NO toca `recepcion_fisica_*` ni las alertas.
   - **Con salida, sin recepcion → RECEPCION DEL CONFORMADO** (2.º escaneo, vuelve firmado): confirma con Enter, sin fecha (`POST .../remitos/<id>/recibir/`). Crea el evento `recepcion_fisica` y apaga SIN CONFORMAR/CONSULTAR.
   - **Con recepcion → aviso** "Ya fue marcado como recibido (fecha, usuario)"; no se re-marca (idempotente; tambien una salida repetida avisa y no duplica).
3. Tras confirmar la salida, si la hoja queda incompleta: "Escaneaste N remitos de la hoja X pero hay M sin marcar salida" (calculado con `salida_at`), con los numeros faltantes y link a `?hoja=X&fisico=sin_salida`.
4. Si el remito no esta cargado, el escaneo busca en el ERP (tenant de `Empresa.erp_identifier`) e IMPORTA la hoja COMPLETA (origen "importacion automatica al escanear"); importar NO marca nada (`importar_remito_desde_erp`). Despues se muestra el remito para confirmar la salida. Reglas:
   - Entrada: numero fiscal (`00009-00028315`) u OID del remito (QR); regex estrictas antes de armar el SQL.
   - Varias hojas: la mas reciente no anulada, con aviso. Remito sin hoja en el ERP (retiro por sucursal): mensaje claro.
   - Hoja anulada (ERP `Estado = 3` o sistema): no se importa. Hoja CERRADA: no se reimporta ni se reabre; consultar con un jefe. Hoja abierta existente: se actualiza para traer el remito faltante.
   - Consulta al ERP fuera de la transaccion; errores amigables (mensajes), nunca 500. Limite por usuario: `ERP_LOOKUP_RATE_LIMIT_COUNT` (20) por `ERP_LOOKUP_RATE_LIMIT_WINDOW_SECONDS` (60). Sin `erp_identifier`: "Importa primero su hoja de ruta".
5. Eventos: `salida`, `recepcion_fisica`, `fecha_entrega`, `reversion_salida`, `reversion_recepcion`; la importacion crea los `importacion` de la hoja y de cada remito.

### Resaltado por fecha posible de entrega

Regla pura `control_conformados.calcular_entrega` (unica fuente; `q_entrega_proxima` es su version SQL): solo si el remito NO tiene recepcion del conformado y tiene fecha posible, con (fecha − hoy) ≤ 1 dia. La bandeja pinta TODO el renglon: `table-warning` (amarillo, entrega hoy o mañana) o `table-danger` (rojo, ya vencida: "Entrega vencida hace N d"), con badge y leyenda sobre la tabla. Filtro "Entrega próxima (≤ 1 día)" (`?entrega=proxima`, incluye las vencidas).

### Fecha posible de entrega

`Remito.fecha_posible_entrega` (DateField null, migracion `0018`). Obligatoria al confirmar la SALIDA por escaneo; editable despues en la bandeja (columna "Fecha posible entrega" > Editar) y en el detalle del remito (`POST /panel/control/remitos/<id>/fecha-entrega/`). CADA alta o cambio crea un `EventoTrazabilidad` tipo `fecha_entrega` con detalle `usuario: anterior -> nueva` ("sin fecha" cuando no habia), visible en la cronologia. Sin cambios no se crea evento. La bandeja filtra por rango (`entrega_desde` / `entrega_hasta`).

### Fecha real de entrega

`Remito.fecha_entrega_real` (DateField null, migracion `0020`): fecha en que realmente se entrego la mercaderia, cargada a mano (a veces se sabe antes de que vuelva el conformado). Es DISTINTA de `recepcion_fisica_*` (2.º escaneo) y NO apaga ni cambia las alertas SIN CONFORMAR / CONSULTAR / En plazo ni el renglon amarillo/rojo. Se edita en el mismo "Editar" de la columna "Fecha posible entrega" (mismo endpoint `POST /panel/control/remitos/<id>/fecha-entrega/` y mismos permisos): el form manda ambas fechas; cada una se procesa solo si viene en el POST. No puede ser futura y puede vaciarse (campo en blanco). Cada alta/cambio/vaciado crea un `EventoTrazabilidad` tipo `fecha_entrega_real` con detalle `usuario: anterior -> nueva`. Se muestra bajo la fecha posible ("Entregado: dd/mm/aaaa") y en la exportacion Excel (columna "Fecha real de entrega", antes de "Equipo de trabajo").

### Visibilidad

Un usuario comun solo ve en la bandeja (y en su Excel) los remitos que el escaneo (`salida_por` o `recepcion_fisica_por` = el) mas los escaneados/importados en su sesion (para poder confirmarlos); solo puede marcar/editar esos. Entra viendo "Todos" en vez de "Pendientes de conformado". Los jefes/superusuarios ven todo y tienen el select "Escaneo" (usuario que marco la salida o la recepcion).

## Flujo del jefe

1. Bandeja: por defecto "pendientes de conformado" (sin salida + en calle); estado: Sin salida / En calle (salio, sin conformado) / Recibido / Todos; filtros por digital, alerta, sucursal, tipo de transporte (Propio/Tercero), transporte de terceros (nombre), cliente (contiene), rango de fecha posible de entrega, equipo de trabajo, usuario que escaneo (solo jefes) y texto (remito, nota de venta, cliente, HDR y chofer; el chofer solo se busca en hojas de transporte propio). "Exportar Excel" baja los remitos con los mismos filtros activos (HDR, remito, cliente, sucursal, deposito, tipo y empresa de transporte (chofer y vehiculo solo si es propio), nota de venta, despacho, fecha limite, recepcion fisica y usuario, estado digital, alerta, dias, observaciones), sin limite de filas.
2. "Ver conformado" abre la evidencia mas relevante; el auditor tambien tiene "Detalle".
3. Cada etapa se revierte por separado (solo jefes, motivo obligatorio): "Revertir recepcion" (evento `reversion_recepcion`) y "Revertir salida" (evento `reversion_salida`; exige revertir antes la recepcion).

## Torre de control (`/panel/control/torre/`)

Pantalla EXCLUSIVA de jefes y superusuarios (`can_ver_torre`; el rol `jefe`), siempre de la empresa activa. Todo se calcula con agregaciones en base de datos (`tracking/services/torre_control.py`), no recorriendo remitos.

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
- **En segundo plano (solo desde el admin)**: la accion "Completar datos del ERP en segundo plano" de Empresas en el admin de Django crea una `TareaCompletarErp` y un hilo del proceso web procesa **una hoja por vez** (pausa de 0,3 s entre consultas al ERP) hasta terminar, sin bloquear la operacion; reutiliza `completar_empresa` (solo rellena vacios y deja `EventoTrazabilidad`). El seguimiento, **Cancelar** y **Reanudar** estan en "Tareas de completar datos del ERP" del admin. Una sola tarea activa por empresa. Si el ERP no responde o falta `API_KEY_GRIBA`, la tarea queda **cortada** con el motivo (lo ya procesado queda guardado) y se reanuda desde donde quedo. Limite: no hay worker externo; un reinicio o deploy mata el hilo y la tarea queda "en curso" sin latido (>2 min), visible como interrumpida para **Reanudar** (idempotente). La Torre de control NO ofrece esta accion (se retiro su boton, progreso y endpoints).
- Local: con `API_KEY_GRIBA` en el entorno, correr primero `--dry-run`. Railway: `railway run python manage.py completar_datos_erp --dry-run` y luego sin `--dry-run` (o desde la shell del servicio). Es una tarea manual: NO se agrega al arranque (Procfile).

## Fuera de alcance de esta version

Retiros por sucursal sin hoja de ruta (se avisa al escanear) y marcar recepcion desde la app movil.

## Panel (`/panel/`) y detalle del remito

- Filtros del listado de hojas: numero de entrega, **cliente** (hojas con al menos un remito cuyo cliente contiene el texto; subconsulta, no altera los contadores), **tipo de transporte** (solo Propio / Tercero, sobre `HojaRuta.transporte_tipo`) y sucursal. La tabla muestra badge Propio/Tercero (y el transporte de terceros). Los filtros se conservan en paginacion, accesos rapidos de estado y exportacion (querystring unico: `services/querystring.armar_querystring`).
- Validar evidencias (`/panel/evidencias/`): el link de Validar lleva `next` (URL completa con filtros y pagina) y se vuelve exactamente a ella tras validar o con "Volver"; si la pagina queda vacia cae a la anterior. `next` se valida (mismo host).
- Detalle del remito (`/panel/auditoria/remitos/<id>/`): muestra los datos guardados de la importacion (remito: numero, uid, cliente, subcliente, direccion, observacion, nota de venta, fecha, estado; salida fisica: fecha, usuario, observacion, fecha posible de entrega con edicion; hoja: nro, fecha, estado, empresa, tipo y nombre de transporte, flete, chofer, acompanante, sucursal, deposito). No consulta el ERP.

## Datos existentes: reclasificar salidas

Los remitos marcados con el flujo de una sola etapa (entre la migracion `0018` y la `0019`) quedaron en `recepcion_fisica_*` siendo en realidad salidas. NO se migran solos. Comando manual:

```text
python manage.py reclasificar_salidas --desde YYYY-MM-DD [--dry-run] [--empresa slug]
```

Mueve `recepcion_fisica_*` → `salida_*` de los remitos con `recepcion_fisica_at >= --desde`, `fecha_posible_entrega` no nula y sin salida; crea un evento `salida` ("Reclasificado de recepcion fisica a salida"). Con `--dry-run` solo informa cuantos son y no modifica nada. Correrlo primero con `--dry-run`.

## Limpiar la actividad de un usuario (pruebas en produccion)

```text
python manage.py limpiar_usuario --usuario alobo [--empresa slug]            # DRY-RUN (por defecto): solo informa
python manage.py limpiar_usuario --usuario alobo [--empresa slug] --aplicar  # ejecuta (una sola transaccion)
```

NO borra la cuenta, el perfil ni los permisos. Para ese usuario:

1. **Remitos** con `salida_por` / `recepcion_fisica_por` = el: se vacian `salida_*` y/o `recepcion_fisica_*`. La `fecha_posible_entrega` se pone en null si la ultima edicion registrada en eventos `fecha_entrega` fue suya (o, sin eventos, si la salida era suya); si la edito otro despues, se conserva y se lista.
2. **Eventos** que lo tienen como actor, con match exacto por tipo (`Salida marcada por U.`, `Recepcion fisica marcada por U.`, `Salida/Recepcion fisica revertida por U (`, `U: ...` en `fecha_entrega`, `Reclasificado ... (marcado por U el`). `alobo` nunca matchea `alobo2`. Los eventos que solo lo mencionan (p. ej. otro revirtio su marca) se LISTAN, no se borran.
3. **Hojas importadas por sus escaneos** (el evento `importacion` dice `importacion automatica al escanear el remito N, usuario U)`): se BORRAN (con sus remitos y eventos en cascada, contados en el resumen) solo si TODO se cumple: hoja abierta/importada y sin PDF original; todas sus importaciones son de su escaneo; sin evidencias ni intentos; ningun remito marcado por otro; todos los eventos son importaciones o acciones suyas. Cualquier duda → "revisar a mano", nunca se borra (y se listan las rutas de bucket de sus evidencias/PDF).
4. `TareaCompletarErp.creada_por` se desvincula. Los archivos del bucket NO se borran.
5. A mano (no atribuible, no guardan usuario): validaciones de evidencia, cargas/intentos de portales publicos, registros del log del admin de Django (se informa la cantidad). Como la hoja se borra, no queda evento de auditoria: el resumen se registra con `logging`.
