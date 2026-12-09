# API del prototipo Android

Estado: implementacion inicial, no desplegada automaticamente. Django REST Framework bajo `/api/app/v1/`. PostgreSQL y storage del servidor conservan su configuracion; no requiere Firebase ni correo. La app nunca llama directamente al ERP.

## Identidad de instalacion

La app genera y guarda antes de la primera solicitud un UUID y un secreto aleatorio de 256 bits cifrado con Android Keystore. `POST dispositivos/` recibe `install_id`, `secreto` (base64url de 43 caracteres o mas) y `nombre` opcional. Devuelve solo `install_id`; repetir con el mismo secreto es idempotente. El servidor almacena SHA-256 del secreto de alta entropia. Otra clave para el mismo UUID devuelve 409, nunca rota ni recupera credenciales de otra instalacion.

Todas las demas solicitudes usan `Authorization: Device <install_id>:<secreto>`. Sin sesion web ni usuario/password. Un dispositivo desactivado no puede operar. Throttling por IP, dispositivo y carga; el registro tiene limite propio. El cache por defecto es por proceso: para limites estrictos entre replicas se necesitara cache compartido/proxy; no se presenta como control de cuota global.

## Endpoints

- `POST dispositivos/`: registro idempotente de instalacion.
- `GET empresas/`: `results` con `slug` y `name` de empresas activas. La app ya no lo usa (se busca solo por OID/codigo); se conserva por compatibilidad.
- `POST remitos/resolver/`: JSON `codigo` (UUID de remito o numero fiscal con/sin guion), `hoja_oid` opcional y `empresa` opcional. Sin `empresa` busca en todas las empresas activas (local primero, luego ERP de cada una); la empresa sale del documento hallado. Responde `remito` y `origen` (`local`/`erp`). Si hay varias coincidencias (hojas o empresas) responde 409 con `detail` y `hojas` (`oid`, `numero`, `empresa`, `empresa_nombre`); el usuario elige y reintenta con `hoja_oid`. Si el ERP de alguna empresa no responde y nada coincide, 503.
- `POST hojas/resolver/`: JSON `codigo` (UUID de hoja o numero ER), `empresa` y `hoja_oid` opcionales (misma busqueda global y 409 con `hojas` si el numero se repite entre empresas). Responde `hoja` y `remitos`. La app extrae el UUID de los links publicos antes de llamar.
- `POST evidencias/`: multipart `empresa`, `remito_id`, `client_upload_id`, `archivo`, `canal` (`logistica` por defecto, o `cliente`), `comentario`, `confirmar_legibilidad=true`, `permitir_duplicada` si corresponde. 201 al crear, 200 al repetir el mismo envio y contenido. 409 si cambia el contenido de un identificador ya usado o falta confirmar duplicada.
- `POST no-entregado/`: mismo contrato, `motivo` obligatorio de `NO_ENTREGADO_CHOICES`, archivo opcional y sin confirmacion de legibilidad.
- `GET envios/?page=1`: paginacion de 50; `count`, `next`, `previous`, `results`. Solo devuelve envios de esta instalacion; no expone URLs de archivos.

Un remito incluye `id`, `uid`, `numero`, `empresa`, `cliente`, `subcliente`, `direccion`, `observacion`, `estado`, `tiene_evidencia`, `hoja` (`oid`, `numero`, `estado`). Un envio incluye `id`, `client_upload_id`, `tipo`, `estado`, `comentario`, `motivo`, `fecha`, `remito`.

Errores: 400 entrada invalida; 401 dispositivo invalido; 404 documento/empresa no disponible; 409 hoja no abierta, ambiguedad o duplicado sin confirmar; 429 limite de frecuencia; 503 ERP temporalmente inaccesible. El cliente conserva la foto hasta confirmar el exito y reutiliza `client_upload_id` al reintentar.

## Resolucion y reglas

Primero busca datos conocidos (en la empresa indicada o, sin ella, en todas las activas). Si faltan, consulta al ERP y valida el remito dentro de su hoja antes de importar la hoja completa. No registra recepcion fisica. Varias hojas requieren seleccion; una hoja anulada en ERP no se importa. Estado ERP 2 (cierre logistico) no equivale a cierre administrativo local: se conserva el comportamiento existente.

Una hoja local cerrada/anulada nunca se reabre. La importacion vuelve a comprobar el estado bajo lock; las llamadas de red se hacen fuera de transacciones. Si el ERP falla, los datos locales de hojas abiertas permiten operar; un desconocido devuelve error recuperable, no se inventa un remito. Retiros sin hoja fuera de este prototipo.

Las cargas usan formularios y servicios existentes, guardan en el storage configurado (bucket en Railway), dejan evidencia pendiente y registran auditoria con dispositivo y UUID de envio. `EnvioApp` correlaciona el dominio existente con el dispositivo e idempotencia sin duplicar modelos de evidencia. Un retry de un envio ya confirmado devuelve su resultado incluso si la hoja se cerro despues.

## Validacion y despliegue

Instalar `requirements.txt` y ejecutar migraciones de `mobile_api` en el backend. Para pruebas aisladas: `.venv/Scripts/python.exe manage.py test mobile_api tracking.tests --settings=config.settings.test`. Este settings usa SQLite exclusivamente en memoria para tests y storage en memoria; no carga `.env`, no consulta Railway ni guarda archivos definitivos. No usarlo para desarrollo funcional compartido ni produccion.

No se ejecutan migraciones ni cargas de prueba sobre produccion automaticamente. La API debe desplegarse antes de probar el APK contra Railway.

Validacion del 2026-12-09: 151 pruebas del backend aprobadas (incluyen 19 de la API movil), con ERP simulado y DB/storage en memoria. Android tiene 8 pruebas instrumentadas aprobadas sobre emulador API 37, con HTTPS de prueba, Room y Keystore. Revisar una carga real en Railway despues de desplegar; esa prueba no se sustituye por los tests aislados.
