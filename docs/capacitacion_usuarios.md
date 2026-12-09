---
marp: true
theme: default
paginate: true
size: 16:9
---

<!-- _class: lead -->

# Sistema de Conformados
## Capacitación de usuarios

Trazabilidad de hojas de ruta y conformados de entrega

---

## ¿Qué problema resuelve?

- El ERP genera las **hojas de ruta** y los **remitos** a entregar.
- Hoy falta evidencia digital de que cada remito fue **realmente entregado y conforme**.
- Este sistema permite:
  - Cargar **fotos de conformado** desde el celular, sin instalar nada.
  - Registrar cuándo una entrega **no pudo concretarse** y por qué.
  - Que administración **valide, observe o rechace** cada evidencia.
  - Tener **trazabilidad completa** de todo lo que pasó con cada remito.

> El sistema **no reemplaza al ERP**: no crea remitos ni hojas de ruta desde cero, solo importa lo que el ERP ya generó.

---

## Los 3 actores del sistema

| Actor | Cómo accede | Qué hace |
|---|---|---|
| **Usuario interno / Admin** | Login en el panel | Importa hojas, valida evidencias, audita, cierra hojas |
| **Operador logístico** | Link público (sin login) | Escanea remitos y carga conformados o "no entregado" |
| **Cliente** | Link público (sin login) | Carga el conformado de su propia entrega |

---

## Flujo general, de punta a punta

1. Admin **importa** la hoja de ruta (PDF o Excel) → se crean la Hoja y sus Remitos.
2. Admin **comparte el link** correspondiente con logística y/o con el cliente.
3. Logística/cliente abren el link, **escanean o buscan** el remito y **cargan la foto** del conformado (o informan "no entregado").
4. Admin **revisa y valida** cada evidencia (validar / observar / rechazar).
5. Cuando todos los remitos quedan resueltos, admin **cierra la hoja**.
6. Todo el recorrido queda **auditado** (quién, cuándo, qué pasó).

---

<!-- _class: lead -->

# Parte 1
## Panel interno (Admin)

---

## Pantalla principal del panel (`/panel/`)

- Accesos rápidos según permisos: Importar PDF, Revisar evidencias, Auditoría de remitos, HR no cargadas, Usuarios.
- Tabla de **todas las Hojas de Ruta**:
  - Nro de entrega, empresa, fecha, **estado** (Importada / Abierta / Cerrada / Anulada).
  - Barra de progreso: remitos con avance vs. pendientes.
  - Botón **Detalle** y botón **Cerrar** (solo si no quedan remitos pendientes).
- Filtros por estado, **sucursal** y búsqueda por número de entrega (se conservan al paginar y al exportar).
- Exportación a **Excel** con filtro de fechas.

---

## Importar Hoja de Ruta (PDF)

`/panel/importar/pdf/`

1. Seleccionar el PDF que emite el ERP.
2. **Previsualizar**: el sistema lee el OID (desde el QR del PDF), nro de entrega, fecha, transporte, chofer, y la lista de remitos con cliente y dirección.
3. Confirmar datos en la tabla de previsualización.
4. **Importar** → se crea la Hoja de Ruta (queda **Abierta**) y todos sus Remitos en estado **Pendiente**.

> Si el PDF no incluye el QR con el OID, no se puede vincular la hoja al identificador real del ERP.

---

## Importar Hoja de Ruta (Excel/CSV)

`/panel/importar/excel/`

- Mismo flujo que el PDF (previsualizar → importar).
- Columnas obligatorias: **oid** y **remito_oid**.
- **Ventaja clave**: permite que el QR físico pegado en cada remito funcione para el escaneo, incluso cuando el PDF del ERP no trae ese dato.
- Se usa quan el PDF no alcanza como única fuente operativa para logística.

---

## Compartir la hoja con logística y cliente

Dentro del **Detalle de Hoja** (`/panel/hojas/{oid}/`):

- Se generan dos links, uno por canal:
  - **Portal Logística**
  - **Portal Cliente**
- Son links públicos, copiables, sin login.
- Funcionan mientras la hoja esté en estado **Abierta**.
- Desde la misma pantalla se ve el detalle de remitos, últimas evidencias cargadas y últimos "no entregado".

---

<!-- _class: lead -->

# Parte 2
## Portal Logística
### (operador de transporte, sin login)

---

## Pantalla principal del portal logística

- Acceso por link público: hoja debe **existir** y estar **Abierta**.
- Campo para ingresar el **código del remito** (13 dígitos, el guión se agrega solo) o botón **Escanear con cámara**.
- El scanner detecta el QR del remito automáticamente y busca dentro de la hoja.
- Tabla con todos los remitos de la hoja:
  - 🔴 Rojo: pendiente o intento fallido.
  - 🟢 Verde: ya tiene evidencia o fue validado.
  - ⚠️ Icono de alerta si una evidencia fue **rechazada u observada** → al tocarlo muestra el motivo.

---

## Cargar el conformado

Al seleccionar un remito se abre el modal **"Cargar conformado"**, con dos opciones (tabs):

### Tab "Cargar conformado"
1. **Sacar foto** (cámara) o **Subir archivo** (imagen o PDF).
2. Vista previa obligatoria de la imagen antes de enviar.
3. Campo opcional de **Observación** (ej: "mercadería observada", "cliente solicitó cambio").
4. Checkbox obligatorio: *"Confirmo que he revisado la foto y es legible"*.
5. Si ya existe una evidencia previa para ese remito, se avisa y se pide confirmar igual la nueva carga (es preferible recibir evidencia repetida que perder un conformado válido).
6. **Enviar conformado**.

---

## Informar "No entregado"

Tab **"No entregado"** del mismo modal:

- Seleccionar **motivo** (obligatorio):
  cliente ausente · fuera de horario · dirección incorrecta · cliente rechaza entrega · falta documentación · acceso restringido · otro
- Comentario opcional.
- Opcional: foto de **constancia de visita** (domicilio o puerta de acceso) como respaldo.
- **Registrar no entregado.**

> Esto **no cierra** el remito: el link sigue activo y se puede reintentar la carga mientras la hoja esté abierta.

---

<!-- _class: lead -->

# Parte 3
## Portal Cliente
### (receptor de la entrega, sin login)

---

## Pantalla del portal cliente

- Mismo link público por hoja, distinto canal: `/conformados/{empresa}-cliente/{oid}/`
- El cliente **busca el remito** (sin escaneo automático de QR).
- Carga el conformado igual que logística: foto/archivo, vista previa, confirmación.
- Si una evidencia cargada fue rechazada u observada, ve una **alerta visual** al volver a entrar, indicando que debe reintentar.

---

<!-- _class: lead -->

# Parte 4
## Validación y ciclo de vida del remito

---

## Ciclo de vida de un Remito

```
PENDIENTE
   │  se carga el conformado
   ▼
EVIDENCIA CARGADA  ──►  admin valida  ──┬─► VALIDADO ✓
   │                                     ├─► OBSERVADO ⚠️ (con comentario)
   │ no se pudo entregar                 └─► RECHAZADO ✗ (con motivo)
   ▼
INTENTO FALLIDO  ──► se puede reintentar la carga

Cuando se CIERRA la hoja: todo remito no-pendiente pasa a CERRADO
```

---

## Revisar y validar evidencias

`/panel/evidencias/` → listado filtrable por estado, **sucursal** y número de remito.

Al entrar al detalle de una evidencia (`.../validar/`):

- A la izquierda: la **foto o PDF** cargado, en grande.
- A la derecha: datos de contexto (canal, cliente, dirección) y el formulario de decisión:
  - ✅ **Validar**
  - ⚠️ **Observar** (requiere comentario)
  - ❌ **Rechazar** (requiere motivo)

> El operador que cargó la evidencia ve el resultado: si fue observada o rechazada, aparece el ícono de alerta ⚠️ en su portal con el comentario.

---

## Cerrar una Hoja de Ruta

`/panel/hojas/{oid}/cerrar/`

- Solo se puede cerrar si **ningún remito** quedó en estado Pendiente o Evidencia cargada sin validar.
- Si hay remitos pendientes, el sistema lo bloquea y los muestra.
- Permite agregar una **observación final**.
- Al cerrar: todos los remitos resueltos pasan a **Cerrado** y los links públicos dejan de aceptar cargas.

---

## Anular una Hoja de Ruta

`/panel/hojas/{oid}/anular/`

- Solo si la hoja está **Abierta** y **no tiene evidencias cargadas** todavía.
- Acción **irreversible**: requiere escribir un **motivo de anulación** obligatorio.
- Se usa para hojas que se importaron por error o quedaron obsoletas antes de empezar a operar.

---

<!-- _class: lead -->

# Parte 5
## Auditoría y control

---

## Auditoría de remitos

`/panel/auditoria/remitos/`

- Listado de **todos** los remitos de todas las hojas, con filtros por estado, "con/sin evidencia", **sucursal**, cliente, OID.
- Detalle por remito: **línea de tiempo (cronología)** completa con cada evento — importación, carga de evidencia, intento fallido, validación, rechazo, cierre — con fecha, canal y archivos adjuntos descargables.

Sirve para responder rápido: *"¿qué pasó con este remito puntual?"*

---

## Auditoría de HR no cargadas

`/panel/auditoria/hr-no-cargadas/`

- Detecta cuando alguien intenta abrir un link de hoja de ruta que **todavía no fue importada** al sistema (ej: el link se compartió antes de subir el PDF).
- Agrupa los intentos por OID, con cantidad de intentos, primer y último intento.
- Permite ver el detalle de cada intento (fecha, canal, IP).

Sirve para detectar hojas que faltan importar urgente.

---

## Dashboard

`/dashboard/`

KPIs por período seleccionado:

- Hojas de ruta cargadas
- Remitos totales
- Remitos con evidencia
- Evidencia aprobada
- **Evidencias sin auditar** (pendientes de revisión)
- **HR no cargadas** (intentos a OIDs inexistentes)

Más un gráfico de hojas cargadas por día. Se puede filtrar por **sucursal**: indicadores y gráfico se calculan solo con esas hojas.

---

<!-- _class: lead -->

# Parte 6
## Usuarios y permisos

---

## Gestión de usuarios y roles

`/panel/usuarios/`

- Alta, edición y baja de usuarios internos.
- Cada usuario tiene un **rol** que define qué puede hacer (importar, revisar evidencias, auditar, cerrar/anular hoja, compartir links, gestionar usuarios).
- Un usuario puede estar habilitado para **una o varias empresas**.
- **Importación masiva** de usuarios vía plantilla Excel.
- Matriz de permisos por rol disponible en `/panel/permisos/`.
- Cambio de contraseña propio disponible desde el menú de usuario (navbar).

---

<!-- _class: lead -->

# Parte 7
## Control de conformados y Torre

---

## Torre de control (solo Jefes)

`/panel/control/torre/`

- **Tarjetas** de resumen: remitos, recibido físico, digital validado, demora promedio, en alerta.
- **Filtros**: fechas de despacho, sucursal, transporte, estado físico.
- Tablas: **propio vs. terceros**, **volumen por mes**, **sucursales y depósitos** (cada sucursal con sus depósitos) y **desempeño por transporte**.
- Imprimir / PDF y exportar a Excel.

---

## "Sin dato" y Completar datos del ERP

- Las hojas importadas antes de guardar sucursal y depósito aparecen como **Sin dato**.
- Botón **Completar datos del ERP en segundo plano** (aviso amarillo, solo Jefe): procesa **una hoja por vez** sin frenar la operación.
- La Torre muestra una **barra de progreso** que se actualiza sola; se puede **Cancelar** o, si el servidor se reinició o el ERP falló, **Reanudar**.
- Solo completa campos **vacíos**; cada hoja modificada queda auditada.
- Si sigue en "Sin dato", el ERP tampoco lo tiene.

---

<!-- _class: lead -->

# Parte 8
## App Android

---

## Instalar y conectar

1. Abrir `<dirección del sistema>/app/` en el celular y tocar **Descargar app Android**.
2. Permitir **instalar apps de orígenes desconocidos** y tocar Instalar.
3. En **Conectá tu app**, pegar la dirección del sistema (botón *Copiar* en `/app/`) y **Conectar**.

- Sin usuario ni contraseña: cada instalación se identifica sola.
- Requiere **Google Play Services** (lo usa el escáner de documentos).
- **Actualizar**: instalar el APK nuevo encima; se conservan los envíos pendientes.

---

## Cargar un conformado desde la app

1. **Escanear remito** (QR) o escribir el número / OID. **No se elige empresa.**
2. Si hay varias coincidencias: **Elegí la hoja de ruta**.
3. **Escanear conformado**: el escáner **recorta con la forma del documento, lo endereza y mejora la legibilidad**. No hay cámara común ni galería.
4. Revisar la **vista previa**; si no se lee, **Volver a escanear**. Confirmar que es legible.
5. **Enviar conformado**: queda en el teléfono y se sube cuando hay conexión.

**No se pudo entregar**: activar el interruptor, elegir motivo y registrar.

---

## Mis envíos

- **En cola** → **Enviando** → **Pendiente de revisión** → **Validado**.
- **Observado / Rechazado**: se ve el motivo y se vuelve a cargar con *Volver a cargar*.
- **Requiere atención**: error; revisar el mensaje y reintentar.
- Subir la foto **no** valida el conformado: siempre pasa por revisión administrativa.

---

<!-- _class: lead -->

# Reglas clave para recordar

---

## Lo que todo usuario debe saber

- El sistema **no reemplaza al ERP**: si la hoja no está importada, no hay nada que cargar.
- Una hoja **cerrada o anulada no acepta más cargas**.
- **Subir una foto no es lo mismo que validarla** — siempre pasa por revisión administrativa.
- Si ya cargaste un conformado y necesitás cargar otro, el sistema te avisa pero **te deja hacerlo** (mejor evidencia de más que entrega sin respaldo).
- Si tu evidencia fue **observada o rechazada**, vas a ver una alerta ⚠️ — revisá el comentario y volvé a cargar.
- Cada acción relevante queda **registrada y auditada**: quién, cuándo y desde qué canal.

---

<!-- _class: lead -->

# ¿Preguntas?
