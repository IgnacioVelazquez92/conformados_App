# Estructura tecnica viva de Android

Demo lista para emulador: `probar-emulador.ps1`, con backend y fixtures aislados. Ver [inventario completo y recorrido](../../docs/prueba_emulador.md). El manifiesto de debug permite solo loopback; MainActivity puede preconfigurarlo mediante extra exclusivo debug. BuildConfig diferencia release, que mantiene HTTPS obligatorio.

Prototipo conectado a la API propia `mobile_api/`, sin Firebase ni correo. PostgreSQL y bucket permanecen en Railway. Los archivos del telefono son temporales hasta confirmar la carga.

### android-app/app/src/main/java/com/conformados/app/ConformadosApplication.kt

Crea dependencias compartidas por proceso.

- `ConformadosApplication(...)`: inicializa repositorio, identidad y Room de forma diferida.

### android-app/app/src/main/java/com/conformados/app/MainActivity.kt

Punto de entrada nativo y contratos de captura/permisos.

- `MainActivity.onCreate(...)`: inicia Compose y acceso desde aviso.
- `onNewIntent(...)`: abre Mis envios al tocar otro aviso.
- `onStart / onStop(...)`: habilitan y pausan consulta en primer plano.
- `Content(...)`: coordina el escaner documental ML Kit (unica via de captura, sin galeria: `setGalleryImportAllowed(false)`) y el permiso de camara, que se pide solo para el lector QR. Si el escaner no esta disponible, registra `Log.e` y avisa con `AppViewModel.scannerUnavailable` sin caer en camara simple.

### android-app/app/src/main/java/com/conformados/app/core/IdentityStore.kt

Configuracion e identidad distintas por servidor.

- `IdentityStore(...)`: conserva servidor y credencial cifrada.
- `key(...)`: obtiene o genera AES-GCM en Android Keystore.
- `credentials(...)`: persiste UUID/secreto antes del registro y descifra al reutilizar.
- `normalizeServer(...)`: acepta dominio HTTPS sin rutas o credenciales; exclusivamente en debug admite `http://127.0.0.1:8020/` para demo local.
- `RegistroIdentity(...)`: identidad de instalacion en memoria.

### android-app/app/src/main/java/com/conformados/app/data/remote/AppApi.kt

Contrato Retrofit/JSON de la API propia.

- `AppApi(...)`: registro, resolver remito/hoja (sin empresa), evidencia, intento y envios paginados.
- `HojaDto / RemitoDto / EnvioDto(...)`: representaciones de datos del servidor.
- `PageDto(...)`: pagina de resultados.
- `RegistroRequest / RegistroResponse(...)`: alta idempotente de instalacion.
- `ResolverRequest / ResolverResponse / HojaResponse(...)`: entrada y resultado de resolucion/importacion.

### android-app/app/src/main/java/com/conformados/app/data/remote/ApiFactory.kt

Transporte autenticado y errores legibles.

- `ApiFactory.create(...)`: cliente HTTPS por servidor, header Device y sin redirecciones.
- `register(...)`: alta o recuperacion idempotente de instalacion.
- `AppFailure / HojaChoice(...)`: error legible y alternativas de hoja.
- `asAppFailure(...)`: traduce HTTP/red sin mostrar secretos o trazas.

### android-app/app/src/main/java/com/conformados/app/data/local/EnvioDatabase.kt

Persistencia temporal offline del dispositivo.

- `LocalEnvio(...)`: foto, remito, empresa, servidor, UUID estable y ultimo estado avisado.
- `EnvioDao.observe / pendientes / get / save(...)`: observan, recuperan y persisten envios.
- `EnvioDatabase.open(...)`: abre Room; no reemplaza PostgreSQL ni bucket.

### android-app/app/src/main/java/com/conformados/app/data/repository/AppRepository.kt

Coordina red, fotos temporales, cola y estados.

- `AppRepository.connect(...)`: registra la instalacion en el servidor (ya no carga empresas).
- `resolver(...)`: consulta remito u hoja al backend.
- `prepareImage(...)`: prepara JPEG reducido para vista previa.

La preparacion de bitmap se delega a `feature/captura/ImageProcessor.kt`.
- `enqueue(...)`: persiste foto confirmada y cola antes de programar trabajo.
- `upload(...)`: serializa con consultas de estado, envia con UUID estable, clasifica errores y elimina foto solo tras confirmacion; evita carreras entre worker y actualizacion.
- `refresh(...)`: pagina estados y genera avisos locales por cambios nuevos.
- `retry(...)`: reprograma envio sin cambiar UUID.
- `noticeKey(...)`: identifica estado/comentario ya avisado.
- `remoteDate(...)`: conserva orden cronologico de envios recuperados desde el servidor.

### android-app/app/src/main/java/com/conformados/app/worker/UploadWorker.kt

Envios persistentes con restriccion de conectividad.

- `UploadWorker.doWork(...)`: procesa cola; reintenta fallos temporales y conserva errores definitivos.
- `schedule(...)`: agenda trabajo unico con backoff exponencial.

### android-app/app/src/main/java/com/conformados/app/notification/LocalNotices.kt

Avisos del propio telefono, sin servicios externos.

- `LocalNotices.show(...)`: notifica cambios con vibracion y acceso a Mis envios si el permiso lo permite.

### android-app/app/src/main/java/com/conformados/app/feature/AppViewModel.kt

Estado y coordinacion de flujos.

- `Screen / AppState(...)`: navegacion, carga, contenido, vacio, error, offline, exito y permiso denegado.
- `AppViewModel(...)`: coordina pantallas y consulta cada 30 segundos solo en primer plano.
- `observeQueue(...)`: observa envios del servidor seleccionado.
- `operation(...)`: controla progreso, cancelacion y errores.
- `connect(...)`: registra la instalacion y abre el inicio; la busqueda es solo por OID/codigo, sin seleccionar empresa.
- `navigate / clearMessage / dismissChoices / scan(...)`: navegacion y mensajes.
- `resolve / open(...)`: resuelven documentos y abren detalle real.
- `image(...)`: prepara previsualizacion.
- `scannerUnavailable / permissionDenied()`: avisan que el escaner no esta disponible o ofrecen recuperacion con manual o Ajustes si se niega la camara del QR.
- `submit(...)`: encola carga confirmada y vuelve al inicio.
- `retry / reopen(...)`: reenvio y nueva captura.
- `refresh / refreshNow(...)`: consultan estados conservando la vista local si falla la red.
- `normalizeCode(...)`: extrae datos de links de hoja sin abrirlos; exige canal valido (`*-logistica` o `*-cliente`).

### android-app/app/src/main/java/com/conformados/app/feature/escaneo/QrScanner.kt

Lectura nativa de QR.

- `QrScanner(...)`: CameraX + ML Kit, linterna, alternativa manual y liberacion de camara al salir.

### android-app/app/src/main/java/com/conformados/app/feature/captura/ImageProcessor.kt

- `ImageProcessor.prepare(uri)`: lee orientacion EXIF, reduce a lado largo 2800px y JPEG calidad 90; si supera 8 MB baja calidad (hasta 70) y luego escala antes de fallar. La salida del escaner ML Kit (recortada, enderezada y mejorada) no se procesa de nuevo. La vista previa usa exactamente el archivo que se enviara.
- `autoContrast(...)`: estira niveles (percentiles 1-99 de luminancia) con ColorMatrix, sin librerias nuevas.

### android-app/app/src/main/java/com/conformados/app/ui/AppScreen.kt

Contenedor de navegacion Material 3.

- `AppScreen(...)`: Scaffold, progreso, seleccion de hoja y recuperacion de permisos.

### android-app/app/src/main/java/com/conformados/app/ui/SetupScreen.kt

Conexion inicial sin login.

- `SetupScreen(...)`: permite configurar dominio HTTPS del sistema.

### android-app/app/src/main/java/com/conformados/app/ui/HomeScreen.kt

Inicio centrado en remito.

- `HomeScreen(...)`: empresa, escaneo directo, ingreso manual y opcion por hoja.

### android-app/app/src/main/java/com/conformados/app/ui/DetailScreen.kt

Captura y confirmacion de entrega.

- `DetailScreen(...)`: datos reales, foto, vista previa, duplicada confirmada e intento fallido.

### android-app/app/src/main/java/com/conformados/app/ui/HistoryScreen.kt

Seguimiento de cargas.

- `HistoryScreen(...)`: muestra cola, estados, motivos, reintento y nueva captura.
- `statusLabel(...)`: etiquetas localizadas por estado.

### android-app/app/src/main/java/com/conformados/app/ui/CommonComponents.kt

Componentes compartidos.

- `MessageCard(...)`: mensaje de error o exito.
- `CheckLine(...)`: confirmacion explicita.
- `PreviewImage(...)`: decodifica imagen fuera del hilo principal.

### android-app/app/src/main/java/com/conformados/app/ui/theme/AppTheme.kt

Tokens y tema nativo.

- `AppSpace(...)`: dimensiones compartidas y tamano minimo tactil.
- `ConformadosTheme(...)`: Material 3 claro/oscuro segun sistema.

### android-app/app/src/main/AndroidManifest.xml

Registra Application y Activity de inicio (ya no hay FileProvider: no se capturan fotos fuera del escaner). Permisos de red, camara, avisos y vibracion. HTTP y backups deshabilitados.

### android-app/app/src/main/res/values/strings.xml

Textos rioplatenses, motivos de no entrega y etiquetas de accesibilidad.

### android-app/app/src/main/res/values/styles.xml

Tema Android sin ActionBar nativa; Compose administra cabecera e insets, evitando doble titulo y barras superpuestas.

### android-app/app/src/main/res/xml/data_extraction_rules.xml

Excluye secretos y cola de backups y transferencias.

### android-app/app/src/main/res/drawable/ic_notification.xml

Icono vectorial de documento para app y avisos.

### android-app/app/build.gradle.kts y app/schemas/

SDK 24/37, Java 17, Compose, KSP/Room, schemas exportados y optimizacion release. Firma release pendiente.

### android-app/app/proguard-rules.pro

Conserva DTOs/contratos usados por Gson al optimizar el release, evitando romper nombres JSON y snapshots locales de remito.

### android-app/settings.gradle.kts, build.gradle.kts, gradle.properties y gradle/libs.versions.toml

Proyecto independiente, repositorios oficiales, plugins y versiones fijas. Sin SDK externo de mensajeria.

JUnit Android 1.3.0 y Espresso 3.7.0 actualizan las pruebas de interfaz para el emulador API 37; no cambian dependencias del APK de usuario.

### android-app/gradlew, gradlew.bat y gradle/wrapper/

Gradle 9.3.1 reproducible con checksum oficial.

### android-app/README.md, .gitignore y local.properties.example

Guia de arranque, verificacion y ruta SDK local. Excluye caches, APKs, credenciales y firma privada del repositorio.

### android-app/app/src/androidTest/java/com/conformados/app/RepositoryTest.kt

- `RepositoryTest`: integra Retrofit real sobre HTTPS de prueba, Room en memoria y Keystore del emulador; verifica reintentos sin duplicados, retencion de fotos, errores definitivos, confirmaciones cruzadas, estados y separacion de identidad por servidor.
- `setup/cleanup`: crean y cierran servidor TLS y DB aislados; el certificado de prueba solo se confia mediante transporte inyectado en el test.
- `row/response/json`: fixtures sin documentos reales ni datos de Railway.

### android-app/app/src/androidTest/java/com/conformados/app/SetupScreenTest.kt

- `SetupScreenTest.firstLaunchShowsConfigurationAndDoesNotRequestPermissions(...)`: verifica pantalla inicial y boton deshabilitado hasta ingresar servidor, sin pedir permisos al abrir.


### Cambios visuales recientes

- `ui/theme/AppTheme.kt`: paleta de marca azul/teal clara y oscura, formas redondeadas, tipografia con jerarquia y `StatusColors` semanticos.
- `ui/CommonComponents.kt`: `StatusChip`/`StatusTone` (estado con color + icono + texto); `PreviewImage` presenta el documento como hoja con borde y sombra.
- `ui/AppScreen.kt`: TopAppBar con colores de marca e IconButtons (volver/ajustes); NavigationBar con iconos Home/List; boton Escanear remito con icono.
- `ui/DetailScreen.kt`: tarjeta de remito, boton principal `Escanear conformado` (recorta, endereza y mejora), unico camino de captura, vista previa con advertencia de legibilidad y `Volver a escanear` antes de confirmar, envio fijo con icono.
- `ui/HistoryScreen.kt`: `statusTone/statusIcon/statusLabel` y chips por estado. `ui/HomeScreen.kt`, `ui/SetupScreen.kt`: tarjetas y bienvenida renovadas.

### Logo e icono (versiones 0.2.0+)

- `res/drawable/ic_logo.xml` y `ic_logo_foreground.xml`: logo vectorial (hoja con tilde de conformado, azul `#0B3C6F` y teal `#00A896`).
- `res/mipmap-anydpi-v26/ic_launcher(_round).xml`: icono adaptativo; `res/mipmap-anydpi/` es el respaldo API 24-25 con el logo completo.
- `LogoMark(size)` en `ui/CommonComponents.kt`: dibuja el logo en Setup y en la cabecera de Inicio.
- Web: `static/img/logo-conformados.svg` se usa en el navbar y favicon de `templates/base.html` y en `templates/mobile_api/descargar_app.html`.
