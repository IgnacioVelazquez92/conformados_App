# Requerimiento: app Android de conformados (APK)

Estado: prototipo en desarrollo (2026-12-08), con app nativa y API propia implementadas para pruebas. Flujo principal aprobado: remito directo con importacion desde ERP cuando falta; hoja de ruta opcional. Sin despliegue automatico en Railway. Ver [guia del prototipo](../android-app/README.md), [inventario Android](../android-app/docs/estructura.md) y [contrato API](api_app_android.md).

## 1. Objetivo

App Android liviana para que quien entrega (chofer propio o transportista de terceros) **escanee un remito, fotografíe el conformado con calidad de escáner y lo envíe**, y que **reciba una notificación cuando administración lo acepte, lo observe o lo rechace**.

Es la versión nativa del portal público actual (`/conformados/<empresa>-<canal>/<oid>/`), que no tiene login. La app mantiene ese principio: **sin usuario y contraseña**.

Prioridades: fácil de usar con una mano, rápida, liviana, tolerante a mala señal.

## 2. Alcance

### Versión 1 (mínimo útil)
1. Escanear el QR de un remito directamente o ingresar su numero, ver cliente y direccion, y cargar el conformado. Si falta en el sistema, el backend lo resuelve e importa desde ERP.
2. Opcionalmente abrir una hoja de ruta escaneando su QR, pegando el link o ingresando numero ER, y ver sus remitos.
3. Foto con recorte automático, corrección de perspectiva y mejora de contraste (estilo CamScanner).
4. Informar "no entregado" con motivo y comentario.
5. Cola de envíos con reintento automático sin señal.
6. Pantalla "Mis envíos" con el estado de cada uno.
7. Aviso local de la app con vibración cuando detecte que un envío fue validado, observado o rechazado, con el motivo.

### Versión 2
1. Retiros por sucursal y remitos sin hoja en el ERP: requieren ampliar el dominio; no se crean hojas ficticias. El escaneo directo de remitos con hoja ya forma parte del prototipo inicial.
2. Detección de foto borrosa antes de enviar.
3. Varias páginas por conformado (un solo PDF).
4. Distribución por Google Play (prueba interna).

### Fuera de alcance
- Crear remitos u hojas de ruta, validar evidencia, cerrar hojas (eso es del panel web).
- Login con usuario y contraseña.
- iOS.

## 3. Usuarios

| Usuario | Cómo usa la app |
|---|---|
| Chofer propio | Escanea hoja y remitos al entregar. |
| Transportista de terceros | Igual que el propio. Hoy no lo hacen por falta de convenio, no por limitación técnica: el sistema no distingue por tipo de transporte. |
| Operador de depósito (retiro por sucursal) | Escanea el remito en el mostrador (versión 2). |

No hay roles dentro de la app. La validación sigue en el panel web.

## 4. Flujos

### 4.1 Primera vez
1. Se configura el dominio HTTPS del backend y se selecciona empresa; la app recuerda ambas opciones.
2. La app genera UUID y secreto aleatorio de 256 bits por servidor, los persiste cifrados con Android Keystore antes de registrarse y usa la credencial en cada llamada. El servidor conserva solo hash; repetir el registro no cambia el secreto. Sin token de notificaciones ni login.
3. Nombre de quien entrega opcional previsto en el contrato; su pantalla queda pendiente de una iteracion posterior.

### 4.2 Cargar un conformado (versión 1)
1. Home: boton principal **Escanear remito**, ingreso manual alternativo y opcion secundaria **Abrir hoja de ruta**.
2. Escanea el QR del remito (`remito_uid`, OID fiscal). El backend busca dentro de la empresa elegida y consulta/importa desde ERP si falta. Si hay varias hojas, pide elegir. Nunca marca recepcion fisica por cargar una imagen.
3. Muestra número, cliente y dirección. Si ya tiene evidencia, avisa y permite agregar otra (regla vigente: es mejor repetida que perdida).
4. **Capturar conformado** abre el escáner de documentos. Resultado: imagen recortada y corregida.
5. Vista previa obligatoria con el aviso vigente: *"Verifique que el conformado se lea correctamente. Si la imagen está borrosa, cortada, ilegible o no corresponde al documento, la evidencia será rechazada."*
6. **Enviar**. Pasa a la cola y se sube en segundo plano. La pantalla vuelve al escáner para el siguiente remito.

### 4.3 No entregado
Motivos vigentes: cliente ausente, fuera de horario, dirección incorrecta, cliente rechaza entrega, falta documentación, acceso restringido, otro. Comentario opcional y foto opcional. No cierra el remito.

### 4.4 Mis envíos
Lista ordenada por fecha con remito, cliente y estado: `En cola`, `Enviando`, `Pendiente de revisión`, `Validado`, `Observado`, `Rechazado`. En observado y rechazado muestra el motivo y un botón **Volver a cargar** que abre la captura de ese remito. Consulta el estado al abrir, volver a primer plano y mientras se usa la app; si detecta un cambio, actualiza la lista y genera un aviso local.

## 5. Requisitos funcionales

### 5.1 Escaneo de QR
- CameraX + lector de códigos de ML Kit. Linterna y entrada manual del número como respaldo.
- Acepta QR de hoja (URL con el `oid`) y QR de remito (`remito_uid`). Ignora otros valores con mensaje claro.

### 5.2 Foto tipo escáner
- **Recomendado: ML Kit Document Scanner** (`GmsDocumentScanner`). Detecta bordes, recorta, corrige perspectiva y aplica filtros. No agrega peso a la app porque lo provee Google Play Services.
- No hay camara simple ni galeria: el escaner es la unica via. Si el equipo no lo soporta (sin Play Services) se muestra un aviso claro y no se carga el conformado. Calidad de salida: lado largo 2800px, JPEG 90, tope 8 MB.
- Salida JPEG. Objetivo: lado largo 1600 a 2000 px, calidad 80, menos de 1 MB. Límite del servidor: 8 MB (imagen) y 15 MB (PDF).
- Siempre vista previa antes de enviar.

### 5.3 Cola de envíos y conectividad
- Room guarda cada envío pendiente; WorkManager sube con reintentos y espera a que haya red.
- Cada envío lleva un `client_upload_id` (UUID) para que un reintento no genere duplicados.
- Si el servidor responde con error de validación (hoja cerrada o anulada, remito inexistente), el envío pasa a `Error` con el motivo y no reintenta.

### 5.4 Avisos propios de la app
- Notificaciones locales de Android con vibración, respetando el permiso y la configuración del teléfono. Sin Firebase, servicios push ni correo para este flujo.
- La app consulta los estados a la API Django alojada en Railway al abrir, volver a primer plano y periódicamente mientras se usa. PostgreSQL en Railway sigue siendo la fuente de los estados.
- Eventos: `validada`, `observada`, `rechazada` (con motivo). Texto de ejemplo: *"Conformado rechazado: remito 00019-00003832. Motivo: imagen borrosa."*
- Tocar la notificación abre el envío en "Mis envíos".
- Guardar el último estado conocido por envío para avisar una sola vez por cambio, sin repetirlo en cada consulta. La primera sincronización muestra los estados existentes sin generar avisos históricos masivos.
- "Mis envíos" siempre refleja el estado consultado, incluso si el usuario no autoriza notificaciones o vibración.
- Alcance inicial simple: con la app cerrada no se garantiza aviso inmediato. Al reabrir se consulta el servidor y se muestran los cambios. No se exige conexión permanente ni servicio de notificaciones en el servidor.

## 6. Backend del prototipo

La API JSON versionada en `mobile_api/` usa Django REST Framework y autenticacion de dispositivo. Reutiliza `registrar_evidencia`, `registrar_intento_no_entregado`, formularios, limites y `EventoTrazabilidad`. El portal HTML mantiene sus rutas y comportamiento. Contrato detallado en [api_app_android.md](api_app_android.md).

| Endpoint | Función |
|---|---|
| `POST /api/app/v1/dispositivos/` | Registro idempotente con secreto generado y cifrado previamente en el dispositivo; responde UUID sin revelar secreto. |
| `GET /api/app/v1/empresas/` | Empresas activas para seleccion. |
| `POST /api/app/v1/hojas/resolver/` | Hoja y remitos por empresa + OID o numero ER; importa desde ERP si falta. |
| `POST /api/app/v1/remitos/resolver/` | Resuelve directamente por empresa + codigo fiscal/OID y hoja elegida opcional. |
| `POST /api/app/v1/evidencias/` | Multipart: empresa, remito_id, archivo, comentario, client_upload_id, permitir_duplicada y confirmar_legibilidad. |
| `POST /api/app/v1/no-entregado/` | Motivo, comentario, foto opcional. |
| `GET /api/app/v1/envios/` | Envíos de este dispositivo con su estado y motivo. |

Cambios en el modelo:
- `mobile_api.DispositivoApp`: `install_id`, hash del secreto, nombre opcional, activo y fecha. Sin token de notificaciones.
- `mobile_api.EnvioApp`: relaciona dispositivo + client_upload_id con una evidencia o intento, y guarda huella de contenido. Reintentos iguales no duplican; contenido distinto para el mismo UUID se rechaza. Los modelos de evidencia/intento existentes se reutilizan sin reemplazarlos. Evidencia con `origen=app`.
- Al validar, observar o rechazar en el panel (`validar_evidencia`), el estado y el motivo quedan disponibles en la consulta de envíos. La app detecta el cambio y genera el aviso local; el servidor no envía notificaciones.

Stack implementado: Django REST Framework para serializacion, autenticacion por secreto de dispositivo y throttling, segun las decisiones tecnicas del proyecto.

Los avisos no requieren un servidor de notificaciones ni cuentas de servicios adicionales.

## 7. Seguridad

- Sin login, pero **cada llamada va autenticada con el secreto del dispositivo**. Se guarda solo su hash (mismo criterio que las API keys de api_griba). Sin eso, cualquiera que conozca un `install_id` vería los envíos de otro.
- El secreto se guarda cifrado con AES-GCM y una clave de Android Keystore, distinto por servidor.
- Las reglas actuales no cambian: la hoja debe existir y estar abierta; una hoja cerrada o anulada no acepta cargas; subir evidencia no la valida.
- Límites de frecuencia por dispositivo, además de los de IP vigentes.
- Solo HTTPS. Sin credenciales del ERP en la app: la app nunca habla con el ERP, solo con este backend.
- El `remito_uid` es un GUID difícil de adivinar, pero cualquiera con el QR puede cargar evidencia. Es el mismo nivel de seguridad que el link público actual y toda evidencia queda pendiente de validación.

La importacion previa deja de ser requisito para el operador de la app: el backend puede hacerla automaticamente con datos ERP verificados. Si falla el ERP se puede usar informacion local de hojas abiertas; si tampoco existe, se informa que no pudo verificarse y no se inventa un remito. Una hoja cerrada/anulada local nunca se reabre al resolver/importar.

## 8. Requisitos no funcionales

- Kotlin + Jetpack Compose (Material 3). minSdk 24 (Android 7). targetSdk vigente.
- **Peso objetivo del APK: menos de 15 MB** (R8 y recorte de recursos activados).
- Funciona con mala señal (cola), pantallas grandes, una mano y exterior (alto contraste).
- Español rioplatense.
- Dependencias: CameraX, ML Kit (códigos de barras y escáner de documentos), WorkManager, Room, Retrofit/OkHttp, DataStore. Avisos locales con las APIs de Android.

## 9. Distribución

- Versión 1: APK firmado, instalación directa (fuera de la tienda). Los avisos locales no dependen de Google Play Services; el escáner de documentos conserva su respaldo previsto.
- Hay que resguardar el keystore de firma: sin él no se puede actualizar la app instalada.
- Versión 2: Google Play, prueba interna.

## 10. Criterios de aceptación de la versión 1

1. Escaneo un remito y cargo el conformado en menos de 30 segundos.
2. Sin señal, el envío queda en cola y se sube solo al volver la red, sin duplicarse.
3. Cuando una consulta de estados detecta un rechazo desde el panel, la app muestra el motivo y genera un aviso local con vibración si está permitido. No repite el aviso al consultar el mismo estado. Con la app cerrada, el cambio se muestra al reabrir; no se exige entrega inmediata.
4. Una hoja cerrada o anulada muestra mensaje claro y no permite enviar.
5. El APK pesa menos de 15 MB.
6. Cada envío queda con su `EventoTrazabilidad` y origen `app`.

## 11. Decisiones abiertas

1. **Retiros sin hoja:** definir modelo sin crear hojas ficticias.
2. **Nombre del que entrega:** definir si se pide en una proxima iteracion; no bloquea el prototipo.
3. **Distribucion:** confirmar identificador definitivo y firma de actualizaciones antes de entregar fuera de pruebas.
