# Estructura de la API Android

### mobile_api/apps.py

- `MobileApiConfig`: registra el modulo independiente de API movil en Django.

### mobile_api/models.py

- `DispositivoApp`: identifica una instalacion, conserva hash del secreto y permite desactivarla.
- `EnvioApp`: vincula evidencia o intento con su dispositivo, UUID y huella de contenido para idempotencia; obliga un unico documento por envio.

### mobile_api/authentication.py

- `secreto_hash(...)`: resume un secreto aleatorio de alta entropia con SHA-256.
- `DeviceAuthentication.authenticate(...)`: valida el header Device y devuelve instalacion activa sin sesion web.
- `DeviceAuthentication.authenticate_header(...)`: permite respuestas 401 con desafio Device.
- `DevicePermission.has_permission(...)`: exige instalacion autenticada y activa.
- `IpThrottle.get_cache_key(...)`: limita solicitudes por IP.
- `RegistrationThrottle`: limita altas por IP.
- `DeviceThrottle.get_cache_key(...)`: limita solicitudes por instalacion.
- `UploadThrottle`: limita cargas por instalacion.
- `UploadThrottle.allow_request(...)`: reutiliza limites de evidencia/no-entregado configurados en el backend.
- `UploadIpThrottle.get_cache_key(...)`: aplica esos mismos limites tambien por IP, separados por accion.

### mobile_api/serializers.py

- `RegistroSerializer`: valida UUID, secreto y nombre opcional.
- `ResolverSerializer`: valida empresa, codigo de documento y hoja elegida opcional.
- `CargaSerializer`: valida metadata de evidencia/intento e idempotencia.

### mobile_api/resolution.py

- `Conflicto`: error 409 para estado de hoja, ambiguedad o confirmacion pendiente.
- `ErpNoDisponible`: error 503 recuperable cuando no hay datos locales y falla el ERP.
- `empresa_activa(...)`: obtiene la empresa habilitada sin mezclar tenants.
- `validar_abierta(...)`: bloquea hojas cerradas, anuladas o aun no abiertas.
- `elegir_candidata(...)`: resuelve la seleccion de hoja o devuelve alternativas.
- `_importar(...)`: importa datos ERP bajo lock sin reabrir hojas locales cerradas/anuladas.
- `_consultar_hoja(...)`: traduce errores de consulta a respuestas de API.
- `resolver_remito_global(...)`: busca el remito en todas las empresas activas (local primero, luego ERP) sin pedir empresa; varias coincidencias dan 409 con `hojas` incluyendo `empresa`/`empresa_nombre`.
- `resolver_hoja_global(...)`: igual para hojas por OID o numero de entrega.
- `resolver_remito(...)`: busca localmente y, si falta, resuelve e importa desde ERP sin marcar recepcion fisica.
- `resolver_hoja(...)`: abre hoja por OID/numero, consultando ERP si falta.
- `registrar_apertura(...)`: audita consulta por instalacion, hoja y remito.

### mobile_api/uploads.py

- `cargar(...)`: reutiliza formularios y servicios del dominio, valida vista previa, serializa cargas y devuelve el resultado de reintentos sin persistir duplicados.

### mobile_api/presentation.py

- `hoja_json(...)`: presenta identificacion y estado de hoja.
- `remito_json(...)`: presenta datos de remito, pertenencia y existencia de evidencia.
- `envio_json(...)`: presenta estado/motivo del envio sin exponer URLs de archivos.

### mobile_api/views.py

- `AppView`: base JSON con autenticacion y limites por IP/dispositivo.
- `RegistroView.post(...)`: alta idempotente sin revelar ni reemplazar secretos.
- `EmpresasView.get(...)`: empresas activas para selector.
- `ResolverRemitoView.post(...)`: resuelve remito y audita apertura.
- `ResolverHojaView.post(...)`: resuelve hoja, lista remitos y audita apertura.
- `EvidenciaView.post(...)`: valida multipart y delega carga idempotente.
- `NoEntregadoView`: utiliza el mismo circuito para registrar intento fallido.
- `EnviosView.get(...)`: pagina envios solo de la instalacion autenticada.

### mobile_api/urls.py

Registra endpoints versionados; contrato completo en `docs/api_app_android.md`.

### mobile_api/migrations/0001_initial.py

Crea tablas de instalacion/correlacion y restricciones de unicidad y documento exclusivo, compatibles con Django 5.0+. No altera modelos del dominio ni migra datos productivos automaticamente.

### mobile_api/tests/test_api.py

- `AppApiTests`: verifica identidad, aislamiento de empresas/dispositivos, importacion al escanear, ambiguedad, bloqueos de hoja, auditoria, idempotencia, validacion de archivos y estados administrativos con ERP y storage aislados.
- `registrar(...)`, `resolver(...)`, `carga(...)`: helpers de solicitudes de prueba.

### config/settings/test.py

Configura SQLite solo en memoria para tests aislados y storage en memoria. Nunca es un entorno funcional compartido ni de produccion.

### Archivos existentes extendidos

- `config/settings/base.py`: registra DRF y mobile_api; mantiene configuracion productiva de PostgreSQL/bucket.
- `config/urls.py`: monta `/api/app/v1/` antes de las rutas web.
- `requirements.txt`: incorpora DRF 3.16 para API JSON.
- `tracking/services/erp_queries.py`: `buscar_hoja_por_oid(...)` consulta una hoja por UUID validado usando la query existente; la query de hoja ahora incluye estado ERP.
- `tracking/services/import_erp.py`: `build_parsed_from_erp_rows(...)` conserva `estado_erp` para rechazar anuladas al resolver desde app.


### mobile_api/models.py (descarga del APK)

- `apk_upload_to(...)`: define la clave `app-android/conformados-<version>.apk` en el storage por defecto.
- `AppAndroidRelease`: version publicada del APK (version, archivo, tamano, notas, activa); `save()` calcula el tamano.

### mobile_api/releases.py

- `release_activa(...)`: devuelve la version activa mas reciente o None.
- `publicar_apk(...)`: sube el APK al storage, reemplaza si la version existe y la deja activa.

### mobile_api/downloads.py

- `descargar_app(...)`: pagina publica `/app/` (noindex) con version, instrucciones y direccion del sistema.
- `descargar_apk(...)`: `/app/descargar/` entrega el APK activo como adjunto; 404 si no hay version.

### mobile_api/public_urls.py

Monta `/app/` (`descargar_app`) y `/app/descargar/` (`descargar_apk`) desde `config/urls.py`.

### mobile_api/admin.py

- `AppAndroidReleaseAdmin`: sube, activa y desactiva versiones del APK desde `/admin/`.

### mobile_api/management/commands/publicar_apk.py

- `Command`: `python manage.py publicar_apk <ruta.apk> --app-version 0.1.0 [--notas ...]` sube y publica el APK (`--version` lo reserva Django).

### mobile_api/migrations/0002_appandroidrelease.py

Crea la tabla `AppAndroidRelease`.

### templates/mobile_api/descargar_app.html

Pagina Bootstrap mobile-first de descarga: boton, pasos de instalacion y direccion copiable. `templates/base.html` suma el enlace "Descargar app Android" en el menu de usuario.

### mobile_api/tests/test_descarga_app.py

- `DescargaAppTests`: pagina sin/con release, descarga con content-type y version activa mas reciente, comando de publicacion idempotente.
