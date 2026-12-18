# Estructura tecnica viva

## Demo individual de emulador

Inventario y recorrido en [prueba_emulador.md](prueba_emulador.md). `android-app/probar-emulador.ps1` inicia el entorno; `tools/emulator_backend.py` sirve la API con fixtures ERP y DB/storage en memoria; `tools/emulator_views.py`, `emulator_urls.py` y `tools/templates/emulator.html` permiten revisar las cargas. `config/settings/emulator.py` lo aisla de produccion. Android debug admite unicamente el loopback HTTP exacto mediante `IdentityStore.normalizeServer(...)`, `MainActivity.onCreate(...)`, BuildConfig y manifiesto/configuracion de red en `app/src/debug/`. Release exige HTTPS.

## API Android (prototipo)

`mobile_api/` implementa la API independiente para dispositivos, resolucion directa de remitos/hojas desde ERP, carga idempotente y consulta de envios. Inventario por archivo, clase y funcion en [estructura_api_android.md](estructura_api_android.md); contrato en [api_app_android.md](api_app_android.md).

`config/settings/test.py` aisla las pruebas en memoria, sin Railway ni archivos definitivos. `config/settings/base.py` registra DRF y `mobile_api`; `config/urls.py` monta `/api/app/v1/` y la descarga publica del APK en `/app/` (ver `estructura_api_android.md`); `requirements.txt` incluye DRF. `tracking/services/erp_queries.py` agrega `buscar_hoja_por_oid(...)` y estado ERP; `build_parsed_from_erp_rows(...)` en `tracking/services/import_erp.py` conserva ese estado.

## manage.py

Punto de entrada para comandos administrativos de Django.

- `main()`: carga `DJANGO_SETTINGS_MODULE` (default `config.settings.development`) y ejecuta comandos.

## requirements.txt

Dependencias base del backend Django.

- `Django`: framework web principal.
- `psycopg[binary]`: conexion PostgreSQL.
- `dj-database-url`: lectura de `DATABASE_URL` para Railway/PostgreSQL.
- `django-storages` + `boto3`: integracion con bucket object storage.
- `gunicorn`: servidor WSGI de produccion.
- `whitenoise`: servicio de archivos estaticos en produccion.
- `openpyxl`: lectura de Excel.
- `PyMuPDF`, `numpy`, `opencv-python-headless`: lectura de PDF y QR sin dependencias graficas.

## Procfile

Comando de arranque para Railway.

- ejecuta migraciones.
- asegura el superusuario inicial con `ensure_initial_admin`.
- ejecuta `collectstatic`.
- levanta Gunicorn contra `config.wsgi:application`.

## railway.json

Configuracion declarativa de Railway.

- `build.buildCommand`: ejecuta `python manage.py collectstatic --noinput` durante el build.
- `deploy.startCommand`: ejecuta migraciones, asegura el admin inicial y levanta Gunicorn.

## .env.example

Variables de entorno de referencia para configuracion local y despliegue.

- `DJANGO_SETTINGS_MODULE`: selecciona settings de `development` o `production`.
- `SQLITE_PATH`: ruta opcional de base local SQLite.
- `DB_*`: conexion PostgreSQL para produccion.
- `DATABASE_URL`: conexion PostgreSQL completa usada por Railway.
- `PG*`: variables PostgreSQL generadas por Railway cuando no se usa `DATABASE_URL`.
- `DB_SSL_REQUIRE`: activa SSL al parsear `DATABASE_URL`.
- `DJANGO_SECURE_*`: controles de redireccion HTTPS y HSTS en produccion.
- `DJANGO_RUN_STARTUP_COMMANDS`: permite ejecutar migraciones/admin desde WSGI como respaldo.
- `WHITENOISE_USE_FINDERS`: permite servir estaticos desde finders si no existe `staticfiles`.
- `RAILWAY_CHECK_DB_ON_READY`: activa diagnostico opcional de DB en `AppConfig.ready`.
- `INITIAL_ADMIN_*`: credenciales privadas del superusuario idempotente; no se documentan con valores reales en `.env.example`.
- `AWS_*`: parametros para storage bucket en produccion.
- `BUCKET_*`: variables del bucket generadas por Railway, equivalentes a `AWS_*`.
- `DJANGO_CSRF_TRUSTED_ORIGINS`: origenes HTTPS confiables separados por coma.
- `API_KEY_GRIBA`, `ERP_API_BASE_URL`, `ERP_API_TIMEOUT_SECONDS`: acceso a la API del ERP (api_griba); la key es secreta y no se documenta con valor real.

## docs/integracion_api_griba.md

Referencia de la API del ERP (api_griba): host, autenticacion por API key, tenants, endpoints utiles para conformados, uso de `/sql/` y plan de adopcion (cliente ERP, importacion de HDR por consulta, retiro por sucursal, app movil). Incluye el estado del plan: cliente ERP e importador por numero de entrega ya implementados, y como configurar `Empresa.erp_identifier`.

## docs/control_conformados.md

Reglas de negocio del modulo Control de conformados: conformado fisico vs digital, alertas, parametros por empresa, permisos, flujo del operador (incluida la importacion automatica de la hoja al escanear un remito) y del jefe, exportacion a Excel y Torre de control.

## docs/requerimiento_app_android.md

Requerimiento de la app Android (APK) para cargar conformados: alcance por version, flujos, escaneo de documento, cola sin conexion, avisos locales con vibracion al consultar estados en Railway, endpoints JSON necesarios en el backend, seguridad y decisiones abiertas. Prototipo implementado en `android-app/` y `mobile_api/`; escaneo directo con importacion ERP automatica, alternativa por hoja y avisos locales.

## docs/propuesta_multi_empresa.md

Propuesta tecnica completa para migrar el sistema a multiempresa con aislamiento de datos, URLs publicas por empresa, auditoria corporativa y branding por tenant.

## config/settings/base.py

Configuracion comun de Django para todos los entornos.

- apps, middleware, templates e internacionalizacion.
- static/media y defaults globales.
- `STATICFILES_DIRS`: incluye `static/` del proyecto para servir assets frontend versionados localmente.
- usa WhiteNoise middleware para servir archivos estaticos en produccion.
- registra `tracking.context_processors.empresa_theme` para exponer empresa activa, nombre de marca y CSS Bootstrap por empresa.
- `EVIDENCIA_MAX_IMAGE_SIZE_MB`, `EVIDENCIA_MAX_PDF_SIZE_MB`: limites de tamano para evidencias.
- `EVIDENCIA_RATE_LIMIT_COUNT`, `EVIDENCIA_RATE_LIMIT_WINDOW_SECONDS`: limite de frecuencia para cargas de evidencia (default 10 por minuto).
- `NO_ENTREGADO_RATE_LIMIT_COUNT`, `NO_ENTREGADO_RATE_LIMIT_WINDOW_SECONDS`: limite de frecuencia para intentos no entregados.
- `PUBLIC_LINK_INVALID_RATE_LIMIT_COUNT`, `PUBLIC_LINK_INVALID_RATE_LIMIT_WINDOW_SECONDS`: limite suave para probes invalidos a links publicos.
- `ERP_LOOKUP_RATE_LIMIT_COUNT`, `ERP_LOOKUP_RATE_LIMIT_WINDOW_SECONDS`: limite de busquedas al ERP por usuario desde la recepcion fisica (default 20 por 60 segundos).
- `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS`, `EMAIL_USE_SSL`, `EMAIL_HOST_USER`, `EMAIL_FROM`, `PUBLIC_ALERT_RECIPIENTS`: configuracion SMTP para avisos.
- `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REFRESH_TOKEN`, `GOOGLE_OAUTH_TOKEN_URL`: credenciales OAuth para autenticar el envio SMTP de alertas.

## static/vendor/bootstrap/css/bootstrap.min.css

Bootstrap CSS local del proyecto (sin dependencia CDN en runtime).

## static/vendor/bootstrap/css/pharma.css

Tema Bootstrap/Bootswatch local para usuarios y portales de Pharmacenter.

## static/vendor/bootstrap/css/sr.css

Tema Bootstrap/Bootswatch local para usuarios y portales de Salud Renal.

## static/vendor/bootstrap/css/dyn.css

Tema Bootstrap/Bootswatch local para usuarios y portales de Dynamic.

## static/vendor/bootstrap/js/bootstrap.bundle.min.js

Bootstrap JS local del proyecto (incluye componentes interactivos).

## static/css/app.css

Estilos globales de interfaz del proyecto.

- variables visuales, cards y layout compartido.
- dashboard operativo con encabezado sobrio, tarjetas KPI, accesos rapidos, grafico de hojas cargadas y progreso por hoja.
- asegura contraste legible en fondos claros y mantiene componentes Bootstrap como base visual.
- ajustes mobile-first para contenedores y tablas en pantallas chicas.
- estilos del visor administrativo de evidencias para imagenes y PDF.
- estilos del marco de escaneo QR con guia central y sombreado externo.
- estilos de la previsualizacion de evidencia antes de subir.

## static/js/app.js

Inicializacion frontend global para templates Django.

- aplica clases Bootstrap a campos de formularios renderizados con `as_p`.

## static/vendor/jsqr/jsQR.js

Libreria local para decodificar QR desde frames de camara cuando el navegador no soporta `BarcodeDetector`.

## config/settings/development.py

Configuracion local para desarrollo.

- `DEBUG` activo por defecto.
- base de datos SQLite.
- almacenamiento local de archivos.

## config/settings/production.py

Configuracion para despliegue.

- base de datos PostgreSQL.
- usa `DATABASE_URL` si esta disponible y cae a `DB_*` o `PG*` si no.
- storage bucket S3 compatible.
- acepta credenciales de bucket con nombres `AWS_*` o `BUCKET_*`.
- archivos estaticos con `CompressedStaticFilesStorage` para evitar 500 si falta el manifest de `collectstatic`.
- cookies seguras, redireccion HTTPS configurable, HSTS configurable y cabecera proxy https.

## config/settings/railway.py

Configuracion de despliegue especifica para Railway.

- extiende `production.py`.
- usa hosts por defecto de Railway y `RAILWAY_PUBLIC_DOMAIN` para CSRF.
- permite configurar origenes CSRF adicionales con `DJANGO_CSRF_TRUSTED_ORIGINS`.
- usa `WHITENOISE_USE_FINDERS` activo por defecto para servir estaticos aunque Railway no ejecute `collectstatic`.

## config/urls.py

Router principal del proyecto.

- `urlpatterns`: conecta `admin/` y rutas de `tracking`.
- en modo debug sirve `MEDIA_URL` para ver archivos cargados localmente.

## config/wsgi.py

Inicializacion WSGI para Gunicorn/Railway.

- registra logs tempranos de arranque.
- carga la aplicacion Django.
- en `config.settings.railway`, ejecuta migraciones y `ensure_initial_admin` al arrancar si `DJANGO_RUN_STARTUP_COMMANDS=1`.

## tracking/forms.py

Formulario de carga del PDF de Hoja de Ruta.

- `ImportPdfForm`: exige empresa autorizada y valida que el archivo recibido sea un PDF.
- `ImportErpForm`: un solo campo `numero_hoja` (numero de entrega reparto, ej. `ER0010017635`); normaliza a mayusculas y valida el formato con `NUMERO_HOJA_RE`.
- `ImportSpreadsheetForm`: exige empresa autorizada y valida que el archivo recibido sea Excel o CSV.
- `EvidenciaForm`: permite sacar foto desde camara o subir imagen/PDF de conformado, valida comentario y confirmacion de duplicada.
- `EvidenciaForm`: valida tamano maximo de imagen/PDF antes de persistir evidencia.
- `NoEntregadoForm`: valida el motivo y comentario de un intento fallido.
- `ValidacionEvidenciaForm`: valida estado y comentario para revision administrativa.
- `CierreHojaForm`: valida comentario opcional para cierre operativo.
- `LoginForm`: formulario de autenticacion para panel interno.
- `UserCreateForm`: alta de usuario interno con rol, empresa principal, empresas autorizadas y permisos de compartir links.
- `UserUpdateForm`: edicion de datos de usuario interno, estado, rol y alcance por empresa.
- `ImportUsersForm`: valida archivo Excel para alta/actualizacion masiva de usuarios internos.
- `UserDeleteForm`: confirmacion de borrado de usuario.
- `UserCreateForm` y `UserUpdateForm`: cargan los roles activos desde `RoleDefinition` para que el panel refleje la matriz editable del admin.

## tracking/models.py

Define entidades del dominio de trazabilidad y conformados.

- `Empresa`: tenant raiz del dominio; define codigo, nombre, slug publico, estado activo y CSS Bootstrap del branding. `erp_identifier` guarda el tenant de la API del ERP (`pharma`, `fenix`, `dynamic`, `saludrenal`) y es el unico origen del tenant al importar por API.
- `Empresa.dias_vencimiento_conformado` / `Empresa.dias_aviso_consulta`: parametros (admin de Django, default 2 y 2) del Control de conformados: dias desde el despacho hasta la fecha limite y dias de anticipacion para el aviso CONSULTAR.
- `HojaRuta`: hoja importada desde ERP, identificada por `empresa + oid`. `sucursal` y `deposito` (texto, opcionales) vienen de la API del ERP (sucursal de la hoja y deposito de origen mas frecuente); PDF/CSV no los pisan.
- `Remito.equipo_trabajo` (texto max 100, opcional, default vacio): equipo de trabajo de la nota de venta del ERP (`NotaVenta.Equipo -> EquipoTrabajo.Nombre`); igual que `nota_venta`, solo lo trae la API del ERP, PDF/CSV no lo pisan con vacio y es filtro de la bandeja de control (migracion `0021`).
- `Remito.nota_venta` (texto max 50, opcional): nota de venta del ERP (`NotaVenta.Numero`); solo la trae la API del ERP y PDF/CSV no la pisan con vacio (migracion `0015`).
- `Remito`: documento asociado a una hoja; guarda empresa para consultas y auditoria segmentadas. `recepcion_fisica_at`, `recepcion_fisica_por` (FK User) y `recepcion_fisica_obs` registran el conformado FISICO vigente (RECEPCION del conformado, 2.º escaneo; unico que apaga las alertas), `salida_at` / `salida_por` (FK User) / `salida_obs` (SALIDA, 1.er escaneo; migracion `0019`) `fecha_posible_entrega` (DateField null, migracion `0018`) y `fecha_entrega_real` (DateField null, carga manual de la entrega real; migracion `0020`; no afecta alertas) (la historia completa esta en `EventoTrazabilidad`); es independiente de `Evidencia` (conformado digital).
- `Evidencia`: archivo de conformado asociado a empresa, hoja, remito y canal.
- `IntentoEntrega`: registra no entregados asociado a empresa, hoja, remito y canal.
- `IntentoAccesoPortal`: audita intentos invalidos o inexistentes, con empresa cuando el link publico la identifica.
- `EventoTrazabilidad`: bitacora asociada a empresa para no mezclar auditoria entre tenants.
- `RoleDefinition`: define roles editables desde admin y sus permisos base.
- `RoleDefinition.can_audit_remitos`: permiso independiente para entrar a la auditoria transversal de remitos sin habilitar revision de evidencias.
- `RoleDefinition.can_recepcion_fisica`: permiso para marcar la recepcion fisica de remitos (migracion `0014` lo activa en `deposito` y `jefe`).
- `RoleDefinition.can_ver_torre`: permiso para la Torre de control (migracion `0016` lo activa en `jefe` y `0018` lo apaga en el resto; superusuario siempre); incluido en `permission_flags` / `permission_map`.
- `TareaCompletarErp`: tarea en segundo plano que completa sucursal/deposito/nota de venta desde el ERP (estados pendiente/en_curso/terminada/cortada/cancelada, contadores, `ultimo_pk`, heartbeat `actualizada_at`, token `ejecutor`); restriccion: una sola activa por empresa (migracion `0017`).
- `EventoTrazabilidad.Tipo.RECEPCION_FISICA` / `REVERSION_RECEPCION`: eventos del Control de conformados.
- `UserProfile.rol`: guarda el codigo de rol sin enum hardcodeado; se resuelve contra `RoleDefinition`.
- `UserProfile.empresa_principal`: empresa por defecto visual/operativa del usuario.
- `UserProfile.empresas`: empresas autorizadas para usuarios internos o auditores corporativos.

## tracking/admin.py

Admin del dominio de trazabilidad para operacion interna.

- `EmpresaAdmin`: gestiona empresas activas, slug publico y archivo CSS de tema; accion "Completar datos del ERP en segundo plano".
- `TareaCompletarErpAdmin`: seguimiento solo lectura de las tareas de completado, con acciones Cancelar y Reanudar.
- `MultiEmpresaUserCreationForm`: formulario de alta de usuario en Django admin con rol, empresa principal y empresas autorizadas.
- `UserProfileInline`: permite ver y editar alcance multiempresa desde la ficha del usuario en Django admin.
- `UserAdmin`: reemplaza el admin default de usuarios para listar empresa principal/autorizadas y permitir alta multiempresa.
- `RoleDefinitionAdmin`: permite crear y editar roles y sus permisos asociados.
- `HojaRutaAdmin`, `RemitoAdmin`, `EvidenciaAdmin`, `IntentoEntregaAdmin`, `IntentoAccesoPortalAdmin` y `EventoTrazabilidadAdmin`: exponen empresa en listados/filtros para auditoria segmentada.
- `UserProfileAdmin`: permite asociar empresa principal y empresas autorizadas desde la tabla de perfiles.

## tracking/context_processors.py

Contexto visual multiempresa para templates.

- `empresa_theme(...)`: obtiene la empresa activa del request o sesion del usuario, expone `bootstrap_css_path`, `brand_name`, `active_empresa` y `empresas_usuario`; usuarios anonimos quedan con marca generica salvo portales publicos con empresa resuelta por URL.

## tracking/services/authz.py

Servicio de autenticacion/autorizacion de usuario interno.

- `get_or_create_profile(...)`: asegura perfil de rol para el usuario autenticado.
- `get_user_empresas(...)`: devuelve empresas activas autorizadas para un usuario; superusuarios ven todas.
- `user_can_access_empresa(...)`: valida si un usuario interno puede operar una empresa.
- `get_active_empresa_for_user(...)`: resuelve la empresa activa desde querystring/sesion, perfil o Pharmacenter como default permitido antes de caer al primer acceso disponible.
- `create_user_with_profile(...)`: crea usuario y su `UserProfile` asociado con alcance por empresa.
- `can_manage_users(...)`: permiso para CRUD de usuarios internos.
- `can_import_pdf(...)`: permiso para importar hojas desde PDF.
- `can_review_evidence(...)`: permiso para revisar/validar evidencias.
- `can_audit_remitos(...)`: permiso para ver auditoria de remitos; tambien acepta roles antiguos con `can_review_evidence`.
- `can_recepcion_fisica(...)`: permiso para marcar recepcion fisica (flag `can_recepcion_fisica`; superusuario siempre).
- `can_ver_control_conformados(...)`: puede ver la bandeja Control de conformados (recepcion fisica o auditoria de remitos).
- `can_ver_torre(...)`: Torre de control SOLO para el rol `jefe` (con el flag) y superusuario; otros roles nunca, aunque tengan el flag.
- `can_ver_todos_los_remitos_control(...)`: ve todos los remitos de la bandeja (jefe/superusuario y auditores sin permiso de escaneo); el resto ve solo lo que escaneo.
- `can_revertir_recepcion(...)`: solo jefatura (`can_recepcion_fisica` y `can_review_evidence`) o superusuario.
- `can_ver_conformado_digital(...)`: solo lectura de la evidencia (`descargar_evidencia`): auditoria o recepcion fisica.
- `can_close_hoja(...)`: permiso para cierre operativo de hoja.
- `can_grant_staff(...)`: permiso para otorgar o quitar flag staff.
- `update_user_with_profile(...)`: actualiza usuario, perfil de rol y alcance por empresa.
- `delete_user_and_profile(...)`: elimina usuario y su perfil.
- consulta `RoleDefinition` para resolver permisos de rol desde datos administrables.

## tracking/management/commands/ensure_initial_admin.py

Comando idempotente para crear el usuario administrador inicial durante deploy.

- `Command.handle(...)`: lee `INITIAL_ADMIN_USERNAME`, `INITIAL_ADMIN_PASSWORD` e `INITIAL_ADMIN_EMAIL`; si falta password no crea nada, si el usuario ya existe no modifica nada, si no existe crea superusuario.

## tracking/apps.py

Configuracion de la app `tracking`.

- `TrackingConfig.ready(...)`: permite diagnostico opcional de DB solo si `RAILWAY_CHECK_DB_ON_READY=1`.

## tracking/services/erp_client.py

Cliente HTTP de solo lectura para la API del ERP (`/api/<tenant>/sql/`). Solo transporte, sin SQL ni logica de negocio; usa biblioteca estandar.

- `ejecutar_sql(tenant, sql, timeout=None)`: ejecuta un SELECT y devuelve `SqlResult`; traduce errores a excepciones propias.
- `SqlResult`: columnas, filas y bandera `truncado`; `as_dicts()` devuelve una lista de dicts.
- `ErpApiError`, `ErpApiConfigError`, `ErpApiAuthError`, `ErpApiUnavailableError`, `ErpApiQueryError`: jerarquia de errores (la API responde 400 incluso ante fallas de conexion a SQL Server; se distinguen por el mensaje).
- `_config()`: lee `API_KEY_GRIBA` (o `ERP_API_KEY`), `ERP_API_BASE_URL` y `ERP_API_TIMEOUT_SECONDS` desde el entorno. La key nunca se incluye en mensajes ni logs.

## tracking/services/erp_queries.py

SQL contra el ERP y su armado seguro (el endpoint `/sql/` no admite parametros, por eso todo valor se valida con regex estricta).

- `HOJA_POR_NUMERO_SQL`: hoja de ruta (`EntregaReparto`) con una fila por remito fiscal; validada contra pharma. Trae `Sucursal` (`EntregaReparto.Sucursal` -> `Sucursal.Nombre`) y `Deposito` (deposito mas frecuente de `EntregaRepartoDetalle.Deposito` -> `Deposito.Nombre`, NULL si la hoja no tiene detalle).
- `HOJA_POR_NUMERO_SQL` tambien trae `NotaVenta` (`RemitoFacturacionFiscal.RemitoFacturacion` -> `RemitoFacturacion.NotaVenta` -> `NotaVenta.Numero`, con `CAST(... AS nvarchar(50))` porque en el DDL es `nvarchar(MAX)`).
- `HOJA_POR_NUMERO_SQL` tambien trae `EquipoTrabajo` (`LEFT JOIN EquipoTrabajo eq ON eq.Oid = nv.Equipo` -> `eq.Nombre`); `buscar_hoja_por_oid` sigue reemplazando solo el `WHERE`.
- `HOJAS_POR_REMITO_SQL`: hojas (`EntregaReparto`) a las que pertenece un remito fiscal por numero u OID, via la tabla intermedia `RemitoFacturacionFiscalRemitoFacturacionFiscals_EntregaRepartoEntregaRepartoes`; incluye `EstadoEntregaReparto` (3 = anulada, `ESTADO_HOJA_ANULADA`).
- `normalizar_clave_remito(numero, oid)`: unica puerta de valores externos a `HOJAS_POR_REMITO_SQL`; acepta `^\d{4,6}-\d{4,10}$` o UUID y rechaza todo lo demas con `ErpApiQueryError`.
- `buscar_hojas_por_remito(tenant, numero|oid)`: devuelve las hojas del remito (lista vacia si no pertenece a ninguna).
- `normalizar_numero_hoja(numero)`: valida el formato `ER` + digitos y lo devuelve en mayusculas.
- `buscar_hoja_por_numero(tenant, numero)`: devuelve las filas de la hoja como dicts (lista vacia si no existe).

## tracking/tests/test_import_erp.py

Tests (Django `TestCase`, ERP mockeado, sin red) del importador por API: mapeo, deduplicacion, hoja inexistente/sin remitos, empresa sin tenant, traduccion de errores del cliente, datos faltantes, import con eventos, conservacion del PDF existente, hoja anulada, aislamiento entre empresas y la vista `panel_importar_erp`. Se corren con `python manage.py test tracking`.

## tracking/tests/test_erp_client.py

Tests unitarios (unittest, sin red ni Django) del cliente y de las consultas del ERP: errores, mapeo de excepciones, validacion de tenant y numero, y que la key no aparezca en mensajes. Se corren con `python -m unittest tracking.tests.test_erp_client`.

## tracking/tests/test_recepcion_erp.py

Tests de la recepcion fisica con importacion automatica: validacion/rechazo de inyeccion en `normalizar_clave_remito`, eleccion de hoja (anulada, varias, ninguna), importacion + marca en una transaccion (rollback sin dejar la hoja), hoja cerrada/anulada que no se reabre, errores del ERP amigables, limite de frecuencia y entradas peligrosas que nunca llegan al ERP. ERP mockeado.

## tracking/tests/test_torre_export.py

Tests de la exportacion a Excel (columnas, filtros, permisos, empresa, formulas como texto, sin N+1), de `Remito.nota_venta` (ERP, no pisar con vacio, bandeja y busqueda) y de la Torre (KPIs, alertas vs regla pura, meses, sucursales, propio vs terceros, filtros, aislamiento, consultas constantes, permiso `can_ver_torre`).

## tracking/services/import_erp.py

Importacion de una Hoja de Ruta consultando la API del ERP por numero de entrega reparto. Produce el mismo dict `parsed` que el PDF y CSV/Excel y delega la escritura en `_import_parsed_hoja`.

- `ErpImportError`: `ValueError` con mensaje apto para el usuario (todo error del ERP o de validacion se traduce a esta clase).
- `build_parsed_from_erp_rows(filas, nombre_empresa, numero)`: funcion pura; convierte las filas de `buscar_hoja_por_numero` al dict `parsed` (None a vacio, incluye `sucursal` y `deposito` de la hoja y `nota_venta` y `equipo_trabajo` de cada remito, descarta filas sin `OidRemitoFiscal`, deduplica por ese OID, `remito_uid` como string UUID); falla si la hoja no existe o no tiene remitos.
- `consultar_erp(funcion, *args, contexto, **kwargs)`: ejecuta una consulta de `erp_queries` y traduce todo `ErpApi*Error` a `ErpImportError` legible (sin key ni SQL); reutilizada por `obtener_hoja_desde_erp` y por la recepcion automatica. Debe llamarse fuera de transacciones.
- `resolver_tenant(empresa)`: devuelve `Empresa.erp_identifier`; si esta vacio levanta `ErpImportError` (nunca adivina otro tenant).
- `obtener_hoja_desde_erp(empresa, numero)`: valida numero, resuelve tenant, consulta el ERP, arma `parsed` y ejecuta `_validate_parsed_hoja`; traduce `ErpApi*Error` a mensajes legibles sin exponer la key. Es lo que usa la previsualizacion.
- `import_hoja_desde_erp(empresa, numero)`: transaccional; consulta de nuevo el ERP e importa con `_import_parsed_hoja(parsed, None, empresa, origen="el ERP (API)")`.

## tracking/services/recepcion_erp.py

Recepcion fisica de un remito cuya hoja no esta importada: lo resuelve contra el ERP en un solo paso. Ver `docs/control_conformados.md`.

- `ResultadoRecepcionErp`: remito, hoja, `creada` (salida marcada ahora; False si solo se importo), `hoja_existia` y `avisos`.
- `elegir_hoja(filas)`: elige la hoja mas reciente no anulada en el ERP; avisa si hay varias; falla si no hay hojas (retiro) o todas estan anuladas.
- `importar_remito_desde_erp(empresa, user, numero|remito_uid, observacion, marcar=False)`: consulta el ERP (hoja del remito y hoja completa, FUERA de la transaccion), rechaza hojas locales cerradas/anuladas y en UNA transaccion llama a `_import_parsed_hoja(..., origen="el ERP (importacion automatica al escanear ...)")`. Por defecto NO marca la salida de ningun remito (la usa el escaneo de la bandeja); con `marcar=True` tambien llama a `marcar_recepcion_fisica`. Todo error se traduce a `ErpImportError`.
- `recibir_remito_desde_erp(...)`: alias de `importar_remito_desde_erp(..., marcar=True)` (importar y marcar todo o nada).

## tracking/services/import_pdf.py

Servicio de importacion y parseo de PDF de Hoja de Ruta.

- `RemitoData.nota_venta`: nota de venta opcional (solo del ERP). `_import_parsed_hoja` la guarda solo si viene con valor.
- `RemitoData.equipo_trabajo`: equipo de trabajo opcional (solo del ERP); mismo criterio que `nota_venta`.
- `_import_parsed_hoja(parsed, pdf_file, empresa, origen="archivo")`: crea/actualiza hoja y remitos y registra eventos (fuerza la hoja a ABIERTA: quien la llame debe rechazar antes hojas cerradas); con `pdf_file=None` (API del ERP) conserva el `archivo_pdf_original` existente; `origen` solo cambia el texto de los eventos.

- `extract_text_from_pdf(...)`: obtiene texto plano del PDF.
- `extract_page_texts_from_pdf(...)`: obtiene texto por pagina para separar cabecera y remitos en importaciones multipagina.
- `extract_oid_from_qr(...)`: decodifica el QR o extrae el oid desde la URL embebida; rechaza PDFs con multiples OID de hoja y falla si no detecta ninguno.
- `_decode_qr_from_page(...)`: intenta decodificar QR con `cv2.QRCodeDetectorAruco` (mas robusto, prioritario) y `cv2.QRCodeDetector` clasico como refuerzo, en varios niveles de resolucion y escala de grises, para PDFs donde el QR sale chico o el detector clasico no lo reconoce.
- `_extract_labelled_value(...)`: extrae cabeceras por etiqueta (nro, flete, chofer, acompanante, transporte) con fallback de linea siguiente.
- `_extract_labelled_value(...)`: evita tomar la linea siguiente como valor cuando una etiqueta viene vacia, como `Transporte Tipo:` antes de `Peso Total:`.
- `_merge_wrapped_uuid_lines(...)`: reconstruye UUID de remitos cortados en dos lineas por el PDF.
- `_infer_transporte_tipo(...)`: infiere tipo de transporte cuando el PDF no trae valor junto a la etiqueta.
- `_extract_date_value(...)`: extrae una fecha real evitando falsos positivos como encabezados.
- `_split_cliente_subcliente(...)`: separa lineas de cliente y subcliente, manteniendo continuaciones como parentesis o `Y ...` dentro del cliente.
- `_extract_remitos(...)`: interpreta filas de la tabla de remitos a partir de la linea con fecha + remito; extrae fecha individual de cada remito.
- `_extract_remitos(...)`: soporta tambien tablas PDF donde cada columna llega en lineas separadas (`oid`, fecha, cliente, remito, direccion).
- `parse_hoja_ruta_pdf(...)`: interpreta los datos visibles de la hoja y remitos, incluida fecha de envio por remito.
- `parse_hoja_ruta_pdf_pages(...)`: usa solo la primera pagina para cabecera (chofer/transporte/etc.) y concatena todas las paginas para extraer remitos.
- `_validate_parsed_hoja(...)`: valida OID, fecha, cantidad minima y campos obligatorios de remitos.
- `_import_parsed_hoja(...)`: crea o actualiza `HojaRuta` dentro de una empresa, actualiza remitos existentes por `remito_uid` o por `numero`, propaga empresa y audita importacion.
- `import_hoja_ruta_pdf(...)`: crea o actualiza `HojaRuta`, `Remito` y eventos de trazabilidad para una empresa obligatoria.

## tracking/services/import_tabular.py

Servicio de importacion de hojas de ruta desde Excel o CSV.

- `parse_csv_file(...)`: transforma CSV en estructura de hoja + remitos, incluyendo fecha individual de remito.
- `parse_xlsx_file(...)`: transforma Excel en estructura de hoja + remitos, incluyendo fecha individual de remito.
- `parse_tabular_file(...)`: selecciona parser CSV/XLSX segun extension para reutilizar en previsualizacion.
- `import_tabular_file(...)`: persiste la importacion tabular para una empresa obligatoria usando la misma logica de dominio.
- exige columna `remito_oid`, la valida como UUID y la guarda como `Remito.remito_uid` para filtrar por QR fisico del remito.
- acepta columna `fecha` para asignar fecha individual a cada remito.
- tolera fechas de Excel como `date` o `datetime` y las normaliza antes de guardar `Remito.fecha`.

## tracking/services/import_users.py

Servicio de importacion masiva de usuarios internos desde Excel.

- `USER_IMPORT_HEADERS`: define columnas esperadas para la plantilla de usuarios.
- `DEFAULT_IMPORT_PASSWORD`: contrasena generica usada si un usuario nuevo no trae password.
- `ImportedUserRow`: estructura validada de una fila de usuario.
- `UserImportResult`: resultado con cantidad de usuarios creados y actualizados.
- `_empresa_by_token(...)`: resuelve empresa activa por `code` o `slug`.
- `_parse_empresas(...)`: interpreta empresas separadas por coma o punto y coma.
- `parse_users_excel(...)`: valida encabezados, roles, empresas y duplicados antes de persistir.
- `import_users_excel(...)`: crea o actualiza usuarios, perfil, rol, empresa principal y empresas autorizadas.

## tracking/admin.py

Admin del dominio de trazabilidad para inspeccion y operacion interna.

- `RemitoAdmin`: lista remitos con `fecha` visible para verificar importaciones.

## tracking/services/conformados.py

Servicio de alta de evidencias y registros de no entrega.

- `registrar_evidencia(...)`: crea `Evidencia`, propaga empresa desde la hoja, actualiza `Remito` y audita la carga.
- `registrar_intento_no_entregado(...)`: crea `IntentoEntrega`, propaga empresa desde la hoja, actualiza `Remito` y audita el evento.
- `registrar_intento_acceso_portal(...)`: crea `IntentoAccesoPortal` para registrar accesos a oids invalidos o inexistentes, con empresa cuando el canal publico la informa.

## tracking/services/email_alerts.py

Servicio de envio de alertas por correo usando Gmail OAuth.

- `send_public_access_alert(...)`: envia un email al detectar acceso a una hoja inexistente, con deduplicacion por canal+oid y destinatarios activos leidos desde `PublicAlertRecipient`.

## tracking/services/admin_ops.py

Servicio de operaciones administrativas sobre evidencias y hojas.

- `validar_evidencia(...)`: actualiza la validacion de la evidencia, estado del remito y evento dentro de la empresa.
- `cerrar_hoja_ruta(...)`: cambia la hoja a cerrada solo si todos los remitos estan conformados u observados y luego registra evento con empresa.
- `hoja_ruta_pdf_upload_to(...)`: construye ruta `hojas-ruta/{empresa}/{oid}/original.ext` para PDF.
- `conformado_upload_to(...)`: construye ruta `conformados/{empresa}/{oid}/{remito_uid}/{timestamp}.ext`.
- `_delete_file_field(...)`: elimina del storage el archivo asociado a un `FileField`.
- `delete_evidencia_file(...)`: borra del storage la imagen/PDF de una evidencia cuando se elimina desde admin o codigo.
- `delete_hoja_ruta_pdf(...)`: borra del storage el PDF original de una hoja cuando se elimina desde admin o codigo.

## tracking/services/control_conformados.py

Reglas y operaciones del Control de conformados (fisico vs digital). Reglas puras testeables + consulta de la bandeja acotada a una empresa + recepcion fisica auditada. Ver `docs/control_conformados.md`.

- `fecha_limite(fecha_despacho, dias_vencimiento)`: despacho + dias de vencimiento.
- `calcular_alerta(...)`: pura; `sin_conformar` / `consultar` / `en_plazo` / vacio si hay recepcion fisica.
- `dias_transcurridos(fecha_despacho, recepcion_at, hoy)`: dias hasta la recepcion (o hoy).
- `FiltrosControl.desde_querydict(data, fisico_default=...)`: normaliza los filtros GET (fisico, digital, alerta, sucursal, q, transporte (grupo), transportista (nombre de terceros), cliente, usuario, entrega_desde/entrega_hasta, hoja, remito) con valores seguros. `desde` y `hasta` solo los usa la Torre.
- `remitos_de_control(..., solo_de_usuario, ids_visibles)`: acota la bandeja a lo escaneado por el usuario mas los ids visibles de la sesion (excepcion: filtro por una hoja donde ya marco algo).
- `transportistas_de_empresa(...)`, `usuarios_que_marcaron(...)`: opciones de los selects de transporte de terceros y usuario.
- `resumen_hoja_salida(hoja, user)`: remitos con salida marcada por el usuario (`salida_at`) y numeros que siguen sin salida (aviso de hoja incompleta).
- `registrar_fecha_posible_entrega(remito, user, fecha)`: guarda la fecha y crea el evento `fecha_entrega` con `usuario: anterior -> nueva`; no hace nada si no cambia.
- `registrar_fecha_entrega_real(remito, user, fecha)`: guarda la fecha real de entrega (admite None para vaciar) y crea el evento `fecha_entrega_real` con `usuario: anterior -> nueva`; no hace nada si no cambia; no toca recepcion ni alertas.
- `q_transporte(grupo, prefijo="hoja_ruta__")`: con `prefijo=""` se aplica sobre HojaRuta (filtro Tipo de transporte del panel).
- `GRUPO_TRANSPORTE`, `q_transporte(grupo)`, `TRANSPORTE_*`: categoria Propio/Terceros/Sin dato segun `HojaRuta.transporte_tipo` (anotacion y condicion SQL equivalentes).
- `categoria_transporte(transporte_tipo)`: version Python de `GRUPO_TRANSPORTE` (terceros tiene prioridad; "Tercero" del PDF y "Transporte de Terceros" del ERP).
- `transporte_para_mostrar(transporte_tipo, transporte)`: `{categoria, label, empresa}` para bandeja y Excel (Tercero + empresa / Propio / texto original). `armar_fila` lo expone como `fila["transporte"]`.
- `cortes_alerta(empresa, hoy)` y `q_alerta(alerta, empresa, hoy)`: traduccion SQL unica de las reglas de alerta; la usan la bandeja y la Torre.
- `remitos_de_control(empresa, filtros, hoy, para_agregar=False)`: QuerySet de TODOS los remitos de la empresa (sin anuladas) con `digital_estado` y `digital_evidencia_id` (evidencia mas relevante: validada > pendiente > observada > rechazada). Con `para_agregar=True` devuelve el queryset base liviano para agregaciones. El texto libre tambien busca por nota de venta.
- `sucursales_de_empresa(empresa)`: sucursales distintas para el filtro.
- `armar_fila(remito, empresa, hoy)`: datos de presentacion (limite, alerta, dias, digital).
- `buscar_remito_en_empresa(empresa, numero|remito_uid)`: busca solo en la empresa; prefiere pendiente y hoja mas reciente.
- `marcar_salida(remito, user, fecha_posible_entrega, observacion)`: ETAPA 1; idempotente, evento `salida` + `registrar_fecha_posible_entrega`; no toca la recepcion ni las alertas.
- `revertir_salida(remito, user, motivo)`: solo jefatura (lo valida la vista); motivo obligatorio, exige no tener recepcion; evento `reversion_salida`.
- `marcar_recepcion_fisica(remito, user, observacion)`: ETAPA 2 (recepcion del conformado); idempotente (UPDATE condicional), evento `recepcion_fisica` solo la primera vez; no toca la Evidencia.
- `calcular_entrega(fecha_posible, recibido, hoy)` / `q_entrega_proxima(hoy)`: regla pura (y su SQL) del resaltado amarillo/rojo por fecha posible de entrega (≤ 1 dia, sin recepcion).
- `BANDEJA_ESTADO_FILTROS`: estados de la bandeja (pendientes, sin salida, en calle, recibido, todos); la Torre sigue con `FISICO_FILTROS`. `armar_fila` agrega `salio`, `etapa` (salida/recepcion/completo) y `entrega`.
- `revertir_recepcion_fisica(remito, user, motivo)`: limpia la recepcion; exige motivo; evento `reversion_recepcion`.

## tracking/services/tarea_completar_erp.py

Completar datos del ERP en segundo plano (se inicia SOLO desde el admin —accion en Empresas— o desde el comando; la Torre ya no lo ofrece): hilo daemon del proceso web (sin Celery ni worker), una hoja por vuelta, progreso en `TareaCompletarErp`.

- `iniciar_tarea(empresa, usuario)`: cuenta pendientes, crea la tarea `en_curso` (una activa por empresa) y lanza el hilo; levanta `SinPendientesError` / `TareaActivaError`.
- `ejecutar_tarea(tarea_id, ejecutor, pausa)`: rutina del hilo; reutiliza `completar_empresa(limit=1, desde_pk=ultimo_pk)`, actualiza contadores y heartbeat, y termina, corta (ERP caido/sin configuracion/error) o se detiene si la cancelaron o la tomo otro ejecutor. Toda escritura filtra por estado y token `ejecutor`.
- `reanudar_tarea(tarea)`: toma de forma atomica una tarea cortada o huerfana (heartbeat > 2 min) con un token nuevo y relanza el hilo desde `ultimo_pk`.
- `cancelar_tarea(tarea)`: marca cancelada; el hilo se detiene en la siguiente vuelta.
- `tarea_activa(empresa)`, `ultima_tarea(empresa)`, `es_huerfana(tarea)`, `estado_tarea(tarea)`: consultas y representacion JSON del progreso.
- `_arrancar_hilo(...)`: unico punto que crea el hilo (los tests lo reemplazan).

## tracking/services/completar_erp.py

Completa datos vacios de hojas ya importadas consultando el ERP (usado por el comando `completar_datos_erp`). Solo rellena `HojaRuta.sucursal`, `HojaRuta.deposito`, `Remito.nota_venta` y `Remito.equipo_trabajo`; una hoja se reprocesa si algun remito tiene nota de venta o equipo vacio; no pisa valores, no cambia estados, no crea/borra remitos ni toca recepcion/evidencias. Una transaccion por hoja, consultas al ERP fuera de ella.

- `hojas_a_completar(empresa, numero, desde_pk)`: hojas con sucursal/deposito vacios o algun remito sin NV (incluye anuladas y cerradas). Con `desde_pk` (tarea en segundo plano) devuelve solo pk mayores, ordenadas por pk, para que la tarea no repita hojas que el ERP tampoco tiene completas.
- `completar_empresa(empresa, dry_run, limit, numero, pausa, desde_pk, resultado)`: recorre las hojas, consulta `buscar_hoja_por_numero` via `consultar_erp`, completa y audita (evento `importacion`); acumula en `ResultadoCompletar`. Corta si el ERP no esta disponible o falla la configuracion.
- `empresas_a_procesar(slug)`: la empresa pedida o todas las activas con `erp_identifier`.
- `_calcular_cambios(...)`, `_aplicar(...)`: calculo de cambios (remito por `remito_uid`, si no por numero) y escritura atomica.

## tracking/management/commands/completar_datos_erp.py

Comando delgado sobre `completar_erp`: `python manage.py completar_datos_erp [--empresa slug] [--dry-run] [--limit N] [--numero ER...] [--pausa 0.1]`. Imprime totales en espanol y la lista de hojas no encontradas/saltadas. Tarea manual: NO va en el arranque del Procfile. Ver `docs/control_conformados.md`.

## tracking/services/control_export.py

Exportacion a Excel de remitos del Control de conformados (openpyxl, mismos estilos que `panel_exportar_excel`). Una sola consulta, sin limite de filas.

- `exportar_remitos_excel(remitos, empresa, hoy, titulo, filtros_texto)`: genera el `.xlsx` (HDR, remito, cliente, subcliente, sucursal, deposito, tipo de transporte, transporte (empresa, solo terceros), chofer, vehiculo/flete, nota de venta, despacho, fecha limite, recepcion fisica fecha y usuario, estado digital, alerta, dias, observaciones, fecha real de entrega y, al final, equipo de trabajo); alerta coloreada; textos que parecen formulas se guardan como texto.
- `_fila_excel(...)`, `_celda_segura(...)`: armado de la fila (reusa `armar_fila`) y escritura segura de celdas.

## tracking/services/torre_control.py

Torre de control: indicadores calculados con agregaciones en base de datos (Count/Avg con filter) sobre `remitos_de_control(para_agregar=True)`.

- `filtros_torre_desde_querydict(data, hoy)`: normaliza desde/hasta (default ultimos 60 dias), sucursal, transporte y fisico.
- `calcular_torre(empresa, filtros, hoy)`: devuelve `kpis`, `meses`, `sucursales`, `sucursales_agrupadas` (por sucursal con totales y sus depositos; "Sin dato" al final), `por_tipo` (propio vs terceros) y `por_transporte` (tipo, empresa solo para terceros, chofer, vehiculo); % fisico y % digital validado por separado.
- `_agrupar_sucursales(filas)`: agrupa sucursal+deposito por sucursal (demora del grupo ponderada por remitos).
- `remitos_torre(empresa, filtros, hoy)`: queryset de detalle para exportar con los mismos filtros.
- `_base`, `_metricas`, `_completar`, `_pct`, `_dias`: anotaciones (digital validado, dias transcurridos), agregados comunes y formato.

## tracking/views_control.py

Vistas delgadas de Control de conformados (rutas bajo `/panel/control/`).

- `control_conformados(...)`: bandeja paginada con filtros, barra de escaneo, tarjeta de confirmacion (`?remito=<id>`) y aviso de hoja incompleta (`?aviso_hoja=<nro>`); visible con `can_ver_control_conformados`; acota por usuario con `_alcance_bandeja` y `_filtros_bandeja`.
- `control_exportar_excel(...)`: exporta la bandeja con los mismos filtros (permiso de la bandeja, empresa activa).
- `control_torre(...)` / `control_torre_exportar(...)`: Torre de control y su exportacion; exigen `can_ver_torre` (via `_empresa_para_torre`).
- `_importar_desde_erp(...)`: si el remito no esta cargado, aplica el limite de frecuencia por usuario y llama a `importar_remito_desde_erp` (sin marcar); informa por `messages`.
- `control_escanear(...)`: POST del lector; interpreta el codigo (`_resolver_codigo`, reutiliza `_extract_remito_oid_from_qr` y `_format_manual_remito` de `views.py`), ubica o importa el remito, lo recuerda en la sesion (`_recordar_escaneo`) y redirige a la bandeja filtrada. No marca.
- `control_salida_marcar(...)`: POST ETAPA 1, confirma la SALIDA (exige `fecha_posible_entrega`; no re-marca; redirige con el aviso de hoja incompleta).
- `control_recepcion_marcar(...)`: POST ETAPA 2, confirma la RECEPCION del conformado (sin fecha; no re-marca). Ambas solo operan remitos visibles para el usuario (`_remito_visible`, via `_remito_para_marcar`).
- `control_salida_revertir(...)`: POST solo jefatura, revierte la salida (motivo obligatorio).
- `control_fecha_entrega(...)`: POST, edita la fecha posible (evento `fecha_entrega`) y/o la fecha real de entrega (evento `fecha_entrega_real`; no futura, admite vaciar); cada campo solo si viene en el POST; `next` validado.
- `control_recepcion_revertir(...)`: POST, solo jefatura, revierte la recepcion (motivo obligatorio); ambas usan `_revertir`.
- `/panel/control/recepcion/` es un `RedirectView` a la bandeja (ya no hay pantalla ni vista `control_recepcion`).

## tracking/views.py

Vistas HTTP iniciales para panel y portales publicos.

- `root_redirect(...)`: redirige `/` hacia panel interno.
- `login_view(...)`: autentica usuarios internos.
- `logout_view(...)`: cierra sesion de usuario.
- `panel_usuarios(...)`: listado de usuarios internos con acciones CRUD.
- `descargar_evidencia(...)`: ahora exige `can_ver_conformado_digital` y admite `?inline=1` para ver imagenes/PDF en el navegador. `panel_permisos` y `panel_home` incluyen el flag de recepcion fisica / acceso al control.
- `panel_descargar_plantilla_usuarios(...)`: genera plantilla Excel con hoja de usuarios, roles, empresas e instrucciones.
- `panel_importar_usuarios(...)`: importa usuarios desde Excel usando rol y empresas autorizadas.
- `panel_permisos(...)`: muestra matriz de permisos por rol.
- `panel_permisos(...)`: construye la matriz de permisos desde `RoleDefinition`, incluida auditoria de remitos, para que el admin pueda agregar nuevos roles sin tocar codigo.
- `panel_crear_usuario(...)`: alta de usuarios internos.
- `panel_editar_usuario(...)`: edicion de usuarios internos.
- `panel_eliminar_usuario(...)`: eliminacion de usuarios internos.
- `dashboard(...)`: muestra dashboard principal en `/dashboard/` con filtros de fecha/estado/sucursal/entrega, KPIs de hojas/remitos/evidencias y grafico diario de hojas cargadas, siempre limitado por empresas autorizadas.
- `panel_home(...)`: muestra panel operativo en `/panel/` con accesos de gestion, listado paginado de hojas de ruta por empresa y filtros por entrega/estado/sucursal/cliente/tipo de transporte (Propio/Tercero) sin filtro de fecha implicito; arma un querystring unico (`armar_querystring`) para paginacion, estados y exportar. Helpers: `_transporte_param`, `_cliente_param`, `_destino_seguro` (movido desde views_control), `_url_tras_validar`.
- `panel_hoja_detalle(...)`: muestra detalle de hoja por empresa + oid con filtros de remitos y contexto operativo.
- `panel_evidencias(...)`: lista evidencias recientes para revision administrativa dentro de las empresas permitidas, con filtros por remito, estado y sucursal; entrega `next_url` (URL completa) para que Validar vuelva con filtros y pagina.
- `panel_auditoria_hr_no_cargadas(...)`: lista intentos de acceso a hojas de ruta no cargadas, con filtros por fecha, canal e identificador.
- `panel_auditoria_remitos(...)`: lista transversal de remitos de las empresas permitidas con filtros de estado, conformado y sucursal.
- `_sucursal_param(...)` / `_sucursales_opciones(...)`: leen el filtro `sucursal` del GET y listan las sucursales de la empresa activa (reutilizan `sucursales_de_empresa`); los usan panel, dashboard, evidencias, auditoria de remitos y `panel_exportar_excel`.
- `panel_auditoria_remito_detalle(...)`: muestra datos guardados del remito y de su hoja (sin consultar el ERP), salida, recepcion del conformado y fecha posible de entrega (editable con `can_recepcion_fisica`), cronologia de eventos, evidencias e intentos de un remito.
- `conformados_portal(...)`: valida acceso publico por `{empresa_slug}-{canal}` + oid y registra intentos a oids invalidos o inexistentes.
- `conformados_portal(...)`: rechaza rutas antiguas como `/conformados/logistica/{oid}/` para evitar mezclar errores de formato con hojas no importadas.
- `panel_importar_pdf(...)`: exige empresa autorizada, recibe el PDF, llama al servicio de importacion y redirige al panel.
- `panel_importar_erp(...)`: usa la empresa activa y el permiso de importacion; el usuario ingresa solo el numero de entrega reparto, previsualiza (consulta al ERP segun `Empresa.erp_identifier`, sin escribir en base) y luego confirma; la confirmacion exige que la misma empresa+numero haya sido previsualizada en la sesion (`erp_import_preview`) y re-consulta el ERP al importar. Errores se muestran en el formulario, nunca como 500.
- `panel_importar_pdf(...)`: permite previsualizar cabecera/remitos del PDF, guarda una copia temporal en storage y luego confirma la importacion sin volver a seleccionar archivo.
- `panel_importar_excel(...)`: exige empresa autorizada, permite previsualizar Excel/CSV, guarda una copia temporal en storage y luego confirma la importacion sin volver a seleccionar archivo.
- `panel_exportar_excel(...)`: exporta en una sola planilla el listado de hojas de ruta filtradas por estado, numero de entrega y fechas opcionales elegidas al exportar, con conteos de remitos/evidencias para comparacion operativa.
- `_save_import_preview_file(...)`: guarda un archivo previsualizado en storage bajo `import-preview/{usuario}/{token}/`.
- `_open_import_preview_file(...)`: reabre el archivo temporal asociado al token guardado en sesion.
- `_delete_import_preview_file(...)`: elimina el archivo temporal tras una importacion exitosa.
- `_get_client_ip(...)`: obtiene IP de cliente considerando `X-Forwarded-For`.
- `_check_rate_limit(...)`: limita intentos por ventana usando cache de Django.
- `_rate_limit_key(...)`: construye clave de limite por accion, IP, canal, hoja y remito.
- `_evidencia_limits_context(...)`: expone limites de tamano al template publico.
- `_scope_by_empresa(...)`: limita querysets a la empresa activa autorizada, usando `?empresa=` o la empresa guardada en sesion.
- `_get_scoped_hoja_or_404(...)`: obtiene hoja por empresa + oid evitando ambiguedad por OID repetido.
- `_resolve_public_empresa_canal(...)`: interpreta canales publicos con formato `{empresa_slug}-{canal}`.
- `_public_canal_segment(...)`: genera el segmento publico `{empresa_slug}-{canal}` para links compartidos.
- `_render_invalid_public_route(...)`: responde 400 para links publicos sin slug de empresa o con slug invalido, sin registrarlos como HR no cargadas.
- `conformados_portal(...)`: valida existencia/estado de hoja y lista remitos por canal.
- `conformados_portal(...)`: agrega flujo por pasos (buscar/escaneo de remito, seleccion y accion unica).
- `_format_manual_remito(...)`: valida la busqueda manual con formato `00009-00022221` o 13 digitos sin guion, informando digitos faltantes o sobrantes.
- `_extract_remito_oid_from_qr(...)`: extrae un UUID desde el payload escaneado por QR.
- `_find_remito_in_hoja(...)`: valida remito dentro de la hoja; busqueda manual contra `Remito.numero` y QR contra `Remito.remito_uid`.
- `_build_evidencia_file_context(...)`: prepara URL, nombre y tipo visualizable del archivo para revision administrativa.
- `subir_evidencia(...)`: recibe archivo de conformado y crea la evidencia.
- `subir_evidencia(...)`: aplica rate limit solo cuando el formulario ya es valido, evitando contar intentos incompletos sin archivo.
- `no_entregado(...)`: registra un intento de entrega no concretada.
- `no_entregado(...)`: aplica rate limit solo cuando el formulario ya es valido.
- `validar_evidencia(...)`: permite validar, observar o rechazar una evidencia; vuelve al listado de origen (`next` validado) con filtros y pagina.
- `validar_evidencia(...)`: entrega contexto de visor para revisar imagenes o PDF antes de guardar la validacion.
- `cerrar_hoja(...)`: cierra operativamente una hoja de ruta por empresa + oid solo cuando todos los remitos estan conformados u observados.

## tracking/urls.py

Define endpoints iniciales del modulo tracking.

- ``: redireccion raiz hacia panel.
- `accounts/login/`: login del panel interno.
- `accounts/logout/`: cierre de sesion.
- `panel/control/exportar/` (`panel-control-exportar`), `panel/control/torre/` (`panel-control-torre`) y `panel/control/torre/exportar/` (`panel-control-torre-exportar`): exportacion de la bandeja y Torre de control.
- `dashboard/`: dashboard interno de auditoria y KPIs.
- `panel/`: panel operativo interno.
- `panel/permisos/`: matriz de permisos por rol.
- `panel/usuarios/`: listado de usuarios internos.
- `panel/usuarios/importar/`: importacion masiva de usuarios desde Excel.
- `panel/usuarios/plantilla/`: descarga de plantilla Excel para usuarios.
- `panel/usuarios/nuevo/`: alta de usuario interno con rol.
- `panel/usuarios/<id>/editar/`: edicion de usuario interno.
- `panel/usuarios/<id>/eliminar/`: eliminacion de usuario interno.
- `panel/empresas/<empresa_slug>/hojas/<oid>/`: detalle de hoja con identidad empresa + oid.
- `panel/hojas/<oid>/`: detalle legado de hoja; se conserva por compatibilidad y usa scope de empresas autorizadas.
- `panel/importar/pdf/`: formulario y procesamiento de importacion de PDF.
- `panel/importar/erp/`: importacion por numero de entrega reparto consultando la API del ERP.
- `panel/exportar/excel/`: descarga Excel del listado de hojas de ruta aplicando los filtros vigentes.
- `panel/evidencias/`: listado de evidencias para revision.
- `panel/evidencias/<id>/validar/`: formulario de validacion administrativa.
- `panel/auditoria/hr-no-cargadas/`: auditoria interna de intentos a hojas de ruta inexistentes.
- `panel/auditoria/remitos/`: listado transversal de remitos con filtros y acceso a cronologia.
- `panel/auditoria/remitos/<id>/`: detalle del remito con linea de tiempo y evidencias historicas.
- `panel/control/`: bandeja Control de conformados (`views_control.control_conformados`).
- `panel/control/recepcion/`: redirect a la bandeja (ruta retirada).
- `panel/control/remitos/<id>/salida/` (`panel-control-salida`) y `.../revertir-salida/` (`panel-control-revertir-salida`): etapa 1 y su reversion.
- `panel/control/escanear/` (`panel-control-escanear`) y `panel/control/remitos/<id>/fecha-entrega/` (`panel-control-fecha-entrega`): escaneo POST y edicion de las fechas posible y real de entrega.
- `panel/control/remitos/<id>/recibir/` y `.../revertir/`: POST de marcar recibido / revertir (solo jefatura).
- `panel/empresas/<empresa_slug>/hojas/<oid>/cerrar/`: confirmacion de cierre de hoja con identidad empresa + oid.
- `panel/hojas/<oid>/cerrar/`: cierre legado de hoja; se conserva por compatibilidad y usa scope de empresas autorizadas.
- `conformados/<empresa_slug>-<canal>/<oid>/`: portal publico por empresa, canal y hoja.
- `conformados/<empresa_slug>-<canal>/<oid>/subir/`: alta publica de evidencia por empresa y canal.
- `conformados/<empresa_slug>-<canal>/<oid>/no-entregado/`: alta publica de intento fallido por empresa y canal.

## tracking/admin.py

Configuracion del admin para operacion interna de entidades principales.

- `RemitoInline`: muestra remitos dentro de la hoja con numero, OID/remito_uid y datos operativos.
- `EvidenciaInline`: muestra evidencias relacionadas dentro de la hoja.
- `IntentoEntregaInline`: muestra intentos fallidos relacionados dentro de la hoja.
- `EventoTrazabilidadInline`: muestra eventos de auditoria relacionados dentro de la hoja.
- `HojaRutaAdmin`: muestra todos los datos principales de la hoja, archivo PDF, auditoria e inlines relacionados.
- `RemitoAdmin`: muestra y permite buscar por numero, OID/remito_uid, cliente, direccion y hoja.
- `EvidenciaAdmin`: revision rapida de evidencias por canal/estado con OID del remito visible.
- `IntentoEntregaAdmin`: consulta de no entregados con OID del remito visible.
- `IntentoAccesoPortalAdmin`: consulta de accesos publicos invalidados o a hojas inexistentes.
- `PublicAlertRecipientAdmin`: gestion de destinatarios de alertas por correo desde admin.
- `EventoTrazabilidadAdmin`: auditoria de eventos con OID del remito visible.
- `UserProfileAdmin`: administracion de roles y permisos de compartir links.

## tracking/migrations/0001_initial.py

Migracion inicial del dominio `tracking`.

- crea tablas para `HojaRuta`, `Remito`, `Evidencia`, `IntentoEntrega`, `EventoTrazabilidad`.

## tracking/migrations/0002_alter_evidencia_archivo_and_more.py

Migracion de ajuste para rutas de almacenamiento de archivos.

- actualiza `Evidencia.archivo` y `HojaRuta.archivo_pdf_original` para usar funciones `upload_to` alineadas al dominio.

## tracking/migrations/0003_userprofile.py

Migracion de perfiles de usuario y roles internos.

- crea `UserProfile` vinculado a `User` con rol y permisos de compartir links.

## tracking/migrations/0005_intentoaccesoportal.py

Migracion de auditoria de accesos publicos.

- crea `IntentoAccesoPortal` para registrar oids invalidos y hojas inexistentes.

## tracking/migrations/0006_publicalertrecipient.py

Migracion de destinatarios dinamicos para alertas publicas.

- crea `PublicAlertRecipient` para administrar correos activos desde admin.

## tracking/migrations/0008_multi_empresa_foundation.py

Migracion fundacional multiempresa.

- crea `Empresa`.
- siembra Pharmacenter, Salud Renal y Dynamic con sus CSS Bootstrap locales.
- agrega empresa a hojas, remitos, evidencias, intentos, accesos publicos, eventos y perfiles.
- asigna registros historicos a Pharmacenter como empresa inicial.
- reemplaza unicidad global de `HojaRuta.oid` por unicidad compuesta `empresa + oid`.

## tracking/migrations/0021_remito_equipo_trabajo.py

Agrega `Remito.equipo_trabajo`.

## tracking/migrations/0015_remito_nota_venta.py

Agrega `Remito.nota_venta`.

## tracking/migrations/0019_salida_y_recepcion_separadas.py

Agrega `Remito.salida_at/salida_por/salida_obs` y los tipos de evento `salida` y `reversion_salida`; restaura las etiquetas "Recepcion fisica" / "Reversion de recepcion fisica".

## tracking/services/limpieza_usuario.py

Limpia la actividad de un usuario (pruebas en produccion) sin borrar su cuenta. Ver `docs/control_conformados.md`.

- `limpiar_usuario(username, aplicar=False, empresa_slug="")`: en una transaccion calcula (y con `aplicar` ejecuta) la limpieza; devuelve `ResultadoLimpieza` (`lineas()` para imprimirlo); loguea el resumen. Levanta `UsuarioInexistenteError`.
- `patrones_actor(username)`: regex exactas por tipo de evento (formatos reales de `control_conformados`), delimitadas para que `alobo` no matchee `alobo2`.
- `evaluar_hoja(hoja, username)`: criterio conservador de borrado de una hoja importada por sus escaneos ("" = borrable; si no, el motivo).

## tracking/management/commands/limpiar_usuario.py

Comando delgado: `limpiar_usuario --usuario U [--empresa slug] [--aplicar]` (dry-run por defecto).

## tracking/tests/test_limpiar_usuario.py

Dry-run sin cambios, aplicar (marcas, fecha, eventos exactos, hoja candidata), hojas con evidencia/actividad ajena no se borran, fecha editada por otro se conserva, usuario inexistente.

## tracking/management/commands/reclasificar_salidas.py

Comando `reclasificar_salidas --desde YYYY-MM-DD [--dry-run] [--empresa slug]`: mueve `recepcion_fisica_*` a `salida_*` de los remitos marcados con el flujo de una etapa (con `fecha_posible_entrega`), con evento `salida`. Ver `docs/control_conformados.md`.

## tracking/migrations/0018_salida_fecha_entrega_torre_jefe.py

Agrega `Remito.fecha_posible_entrega`, el tipo de evento `fecha_entrega` (y renombra las etiquetas a "Salida fisica") y deja `can_ver_torre` solo en el rol `jefe` (RunPython).

## tracking/migrations/0016_role_can_ver_torre.py

Agrega `RoleDefinition.can_ver_torre` y lo activa en el rol `jefe` (RunPython).

## tracking/migrations/0014_control_conformados.py

Agrega parametros de `Empresa`, `sucursal`/`deposito` en `HojaRuta`, campos de recepcion fisica en `Remito`, `RoleDefinition.can_recepcion_fisica` (activado en `deposito` y `jefe` por RunPython) y los nuevos tipos de `EventoTrazabilidad`.

## tracking/migrations/0013_empresa_erp_identifier_seed.py

Migracion de datos: completa `Empresa.erp_identifier` solo si esta vacio (`pharmacenter`=`pharma`, `salud_renal`=`saludrenal`, `dynamic`=`dynamic`). Fenix no existe como Empresa; al crearla desde el admin se debe cargar `fenix`. Reversa sin efecto.

## tracking/migrations/0009_role_audit_remitos.py

Migracion de permiso granular para auditoria.

- agrega `RoleDefinition.can_audit_remitos`.
- habilita inicialmente el permiso en roles que ya tenian `can_review_evidence` para no quitar accesos existentes.

## templates/tracking/panel_home.html

Template del panel operativo interno.

- agrupa accesos operativos a importacion PDF, importacion desde ERP, evidencias, auditoria de remitos, HR no cargadas y usuarios.
- accesos "Control de conformados", "Escanear remitos" (lleva a la bandeja) y "Torre de control" (esta ultima solo con `can_ver_torre`).
- mantiene tabla de hojas de ruta paginada de a 20, con busqueda por numero de entrega y accesos rapidos a todas/abiertas/cerradas.
- muestra empresa en el listado y enlaza detalle/cierre por `empresa_slug + oid`.
- filtra tambien por sucursal (select con las sucursales de la empresa activa), cliente (texto) y tipo de transporte (Propio/Tercero), conservados en paginacion, accesos rapidos y exportacion; columna Transporte con badge Propio/Tercero.
- permite exportar el listado filtrado a Excel con fechas opcionales solo en el formulario de exportacion.
- enlaza al dashboard para lectura de KPIs sin mezclar responsabilidades operativas.

## templates/tracking/dashboard.html

Template del dashboard interno de auditoria.

- muestra filtros por fecha, estado, sucursal y numero de entrega.
- muestra KPIs de hojas de ruta cargadas, remitos totales, remitos con evidencia, evidencia aprobada y evidencias sin auditar.
- separa el KPI de `HR no cargadas` como auditoria externa al circuito operativo y enlaza a su detalle.
- renderiza con Chart.js un grafico de barras de hojas cargadas por dia.

## templates/tracking/panel_auditoria_hr_no_cargadas.html

Template de auditoria interna para hojas de ruta no cargadas.

- lista intentos de acceso a hojas inexistentes registrados como `IntentoAccesoPortal`.
- permite filtrar por fecha, identificador solicitado y canal.
- muestra totales de intentos y HR unicas.

## templates/tracking/panel_hoja_detalle.html

Template de detalle de hoja con filtros de remitos, evidencias e intentos recientes.

- muestra links publicos con segmento `{empresa_slug}-{canal}` para evitar cruces por OID repetido.

## templates/tracking/panel_crear_usuario.html

Template para alta de usuario interno con rol.

## templates/tracking/panel_usuarios.html

Template para listar usuarios internos y navegar al CRUD.

- muestra rol, empresa principal y empresas autorizadas de cada usuario.
- enlaza descarga de plantilla e importacion Excel de usuarios.

## templates/tracking/importar_usuarios.html

Template Bootstrap para importar usuarios desde Excel.

- resume columnas requeridas.
- explica uso de empresas separadas por coma.
- informa la contrasena generica para usuarios nuevos sin password.

## templates/tracking/panel_permisos.html

Template de referencia con matriz de permisos por rol.

- muestra el permiso independiente de auditoria de remitos.

## templates/tracking/panel_editar_usuario.html

Template para editar datos y rol de un usuario interno.

## templates/tracking/panel_eliminar_usuario.html

Template para confirmar y ejecutar la eliminacion de un usuario.

## templates/tracking/panel_evidencias.html

Template basico para listar evidencias y acceder a su revision. Filtra por remito, estado y sucursal (conservados al paginar); el link Validar lleva `next` con la URL completa.

- muestra la fecha del remito con fallback `-` cuando el dato no fue importado o aun no existe.
- muestra empresa para separar evidencias en vistas corporativas.

## templates/tracking/validar_evidencia.html

Template para validar, observar o rechazar una evidencia.

- muestra visor embebido de imagen o PDF cargado antes del formulario de validacion.
- permite abrir el archivo original en una pestaña nueva cuando se necesita inspeccion ampliada.
- reenvia `next` (hidden) y "Volver" apunta al listado de origen con sus filtros y pagina.

## templates/tracking/cerrar_hoja.html

Template para confirmar el cierre operativo de una hoja con alerta cuando existen remitos pendientes.

## templates/tracking/control_conformados.html

Bandeja Bootstrap (mobile-first, tabla responsive) de Control de conformados con barra de escaneo (input siempre enfocado para el lector, autoformato 00009-00022221; JS minimo inline), tarjeta de confirmacion del remito escaneado (cliente, direccion, hoja, transporte, fecha posible de entrega obligatoria con atajos; o aviso "Ya fue marcado"), aviso de hoja incompleta, renglones amarillo/rojo por fecha posible de entrega con leyenda, filtros (texto, cliente, estado (sin salida/en calle/recibido), entrega proxima, digital, alerta, sucursal, tipo de transporte, transporte de terceros, rango de fecha posible de entrega y, solo jefes, usuario que escaneo) y columnas HDR/remito/cliente/sucursal-deposito/transporte/chofer-vehiculo/despacho/limite/fecha posible entrega (editable, con badge de entrega)/salida/recepcion del conformado/digital/alerta/dias. Incluye `_control_acciones.html` y `_control_badges.html`. Reemplaza al antiguo `control_recepcion.html` (eliminado, junto con el codigo de camara).

## templates/tracking/_control_acciones.html

Parcial de acciones por remito: Marcar recibido, Ver conformado (`?inline=1`), Detalle (auditoria) y Revertir (jefatura, con motivo).

## templates/tracking/_control_badges.html

Parcial con el badge de alerta (SIN CONFORMAR / CONSULTAR / En plazo).

## templates/tracking/control_torre.html

Torre de control (Bootstrap estandar, mobile-first, cards y `table table-hover` dentro de `table-responsive`): filtros en card, KPIs en cards, propio vs terceros, volumen por mes con `progress`, sucursales con subfilas por deposito ("Sin dato" como badge) y desempeno por transporte con badges de tipo. `@media print` minimo y boton `window.print()`.

## tracking/tests/test_filtro_sucursal.py

Verifica el filtro de sucursal en panel de hojas, dashboard, revision de evidencias, auditoria de remitos y exportacion Excel (incluye sucursal inexistente sin error).

## tracking/tests/test_torre_completar_erp.py

Tests de la tarea en segundo plano (`TareaCompletarErpServicioTests`: iniciar, una activa por empresa, procesar hasta terminar sin repetir, cancelacion, ERP caido, huerfana/reanudar, ejecutor viejo ignorado; el hilo se simula llamando `ejecutar_tarea` directo) y de las vistas y de `_agrupar_sucursales` (las vistas/UI de la Torre para completar datos se eliminaron).

## tracking/tests/test_control_escaneo_v2.py

Tests de querystring, alcance por usuario (jefes ven todo, filtro de usuario), fecha posible de entrega y su evento, aviso de hoja incompleta, filtros nuevos de la bandeja, Torre solo para jefes (todas las vistas), filtros de cliente/transporte del panel y retorno de la validacion de evidencias con filtros/pagina.

## tracking/services/querystring.py

Armado unico de querystrings.

- `armar_querystring(params, excluir=())`: convierte dict/QueryDict en querystring omitiendo vacios y claves excluidas (paginacion, links de estado y exportaciones).

## tracking/tests/test_control_conformados.py

Tests (Django `TestCase`, base temporal): reglas de alerta con distintos parametros, coherencia filtro SQL vs regla pura, aislamiento por empresa, bandeja sin restriccion por conformado, permisos por rol, idempotencia de la recepcion, reversion solo jefe, vista solo lectura del conformado digital e importacion con sucursal/deposito sin romper PDF/CSV.

## templates/tracking/_hoja_preview.html

Parcial Bootstrap con la previsualizacion de hoja (cabecera, sucursal/deposito si existen, + tabla de remitos con nota de venta) a partir de `preview`; compartido por `importar_pdf.html` e `importar_erp.html`.

## templates/tracking/importar_erp.html

Template Bootstrap mobile-first para importar por numero de entrega reparto: muestra empresa y tenant del ERP (avisa si falta), boton Previsualizar y, tras previsualizar, Confirmar importacion.

## templates/tracking/importar_pdf.html

Template Bootstrap para subir PDF, previsualizar datos detectados y confirmar importacion (la tabla de previsualizacion es el parcial `_hoja_preview.html`).

- despues de previsualizar muestra el archivo temporal listo para importar sin re-seleccionarlo.
- muestra `remito_uid`/OID de remito en la previsualizacion cuando el PDF lo trae.

## templates/tracking/importar_excel.html

Template Bootstrap para subir Excel/CSV, previsualizar datos detectados y confirmar importacion.

- informa que el archivo debe incluir `oid` de hoja y `remito_oid` por cada remito.
- muestra `remito_uid` en la previsualizacion para validar el dato que se usara al escanear QR.
- despues de previsualizar muestra el archivo temporal listo para importar sin re-seleccionarlo.

## templates/tracking/estado_hoja.html

Template Bootstrap de estado para hoja inexistente o cerrada en portal publico.

- distingue ruta publica invalida/sin empresa de hoja no importada para no contaminar auditoria de HR no cargadas.

## templates/tracking/conformados_portal.html

Template Bootstrap responsivo con UX por pasos para canal publico:

- filtro por remito (manual o escaneo QR desde camara del navegador).
- busqueda manual por numero de remito con ayuda de formato `00009-00022221`; el QR se resuelve por OID interno del remito.
- al escanear QR envia `origen=qr` para que el backend busque exclusivamente contra `Remito.remito_uid`.
- guia visual para centrar el QR del remito dentro de un cuadro de escaneo.
- escaneo con recorte central usando `jsQR` para priorizar el QR apuntado e ignorar ruido alrededor.
- fallback de escaneo con `BarcodeDetector` cuando el recorte central no detecta codigo.
- solicita camara trasera con mayor resolucion ideal y aplica enfoque/exposicion continuos o luz cuando el navegador lo soporta.
- remito seleccionado con detalle visible.
- flujo de evidencia dentro de modal de conformado, con tabs para `cargar conformado` o `no entregado`.
- el modal de conformado se renderiza solo cuando hay `remito_seleccionado`, evitando aperturas vacias al entrar al portal sin escanear.
- boton `Sacar foto` que alterna del modal principal al modal de camara para evitar conflicto de dos modales abiertos en simultaneo.
- boton `Subir archivo` que abre el input real del formulario Django (sin duplicar inputs de archivo).
- inicializacion de modales diferida a `window.load` para asegurar que `bootstrap.bundle.min.js` ya este cargado y evitar errores `bootstrap is not defined`.
- previsualizacion obligatoria de imagen/PDF antes de subir evidencia y validacion cliente de tamano.
- la vista de camara para fotografiar conformados no espeja el video, de modo que la direccion del movimiento coincida con la camara trasera.
- errores del formulario de evidencia visibles dentro del modal (incluye rechazo por evidencia duplicada o archivo invalido).
- confirmacion explicita para permitir evidencia duplicada, sincronizada con `confirmar_duplicada` del formulario.
- el check de duplicada solo se muestra cuando el backend confirma que el remito ya tiene evidencia (`remito_tiene_evidencia`).
- tabla de remitos con semaforo visual por estado: `table-danger` para `pendiente` o `intento_fallido`; `table-success` para remitos con avance de conformado.
- una sola accion activa a la vez: cargar conformado o informar no entregado.
- formularios de evidencia y no entregado postean al segmento publico `{empresa_slug}-{canal}`.

## templates/base.html

Layout base compartido por todos los templates.

- carga Bootstrap CSS/JS desde `static/vendor/bootstrap/`, usando el CSS asociado a la empresa activa.
- deja `bootstrap-icons` como unica dependencia por CDN.
- centraliza navbar responsive con `bg-primary` del tema activo para que el contexto visual cambie por empresa.
- muestra marca generica antes de login; luego muestra empresa activa o selector para usuarios con alcance multiple, guardando la seleccion en sesion.
- expone bloques `extra_head` y `extra_scripts` para assets especificos de cada pagina.
- mantiene accesos simples al panel y a evidencias desde la barra superior.

## templates/registration/login.html

Template de autenticacion para ingreso al panel interno.

## Regla frontend mobile-first

Todos los templates del proyecto deben ser responsive mobile-first.

- priorizar navegacion y formularios para uso en celular.
- no usar dependencias CDN para Bootstrap CSS/JS; se deben servir desde `static/`.
- se permite CDN unicamente para `bootstrap-icons`.

## android-app/

Prototipo Android independiente conectado a la API Django `mobile_api/`. Usa Kotlin, Compose Material 3, SDK minimo 24 y objetivo 37. Incluye remito directo, alternativa por hoja, captura/previsualizacion, cola Room/WorkManager, Mis envios y avisos locales. Bootstrap sigue reservado al frontend web existente.

- `android-app/README.md`: instalacion, apertura en Android Studio, verificacion, alcance de avisos locales y pendientes de firma y API.
- `android-app/docs/estructura.md`: inventario por archivo importante y responsabilidades de los paquetes reservados.
- `android-app/settings.gradle.kts`, `build.gradle.kts`, `gradle.properties`: configuracion aislada del build.
- `android-app/gradle/libs.versions.toml`: versiones fijas de plugins y dependencias.
- `android-app/gradlew`, `gradlew.bat`, `gradle/wrapper/`: arranque reproducible de Gradle con checksum de distribucion.
- `android-app/app/build.gradle.kts`: modulo Android, SDKs, Compose, KSP y optimizacion release.
- `android-app/app/src/main/AndroidManifest.xml`: Application/Activity inicial, FileProvider, permisos de camara/avisos/vibracion, HTTPS y backups deshabilitados.
- `android-app/app/src/main/res/values/strings.xml`: nombre inicial de la app.
- `android-app/app/src/main/res/xml/data_extraction_rules.xml`: excluye backups y transferencias de datos en Android 12+.
- `android-app/app/proguard-rules.pro`: reserva de reglas R8 especificas.
- `android-app/local.properties.example`, `.gitignore`: referencia SDK e ignorados locales.

La API implementada y el inventario de funciones/clases estan en `docs/api_app_android.md`, `docs/estructura_api_android.md` y `android-app/docs/estructura.md`. La cola Room es temporal en el dispositivo; PostgreSQL y el bucket siguen siendo los destinos del servidor. Requiere desplegar backend y migracion `mobile_api.0001` antes de probar el APK contra Railway.
