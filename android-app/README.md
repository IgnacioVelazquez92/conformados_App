# Conformados Android - prototipo

App Kotlin/Compose independiente del portal web. Entrada principal por remito; abrir una hoja sigue disponible como alternativa. El APK habla solo con la API propia Django; PostgreSQL y bucket siguen en Railway. Sin Firebase, correo ni credenciales ERP en el telefono.

## Probar el prototipo

Para probar ahora en emulador sin desplegar, ejecutar `powershell -ExecutionPolicy Bypass -File android-app/probar-emulador.ps1` desde la raiz. Deja la app abierta con una demo local y datos de ejemplo. Ver [recorrido y aislamiento](../docs/prueba_emulador.md). No usa Railway ni ERP real.

1. Desplegar primero el backend de este repositorio con `requirements.txt` actualizado y ejecutar `python manage.py migrate` en su entorno PostgreSQL. Se agrega `mobile_api.0001_initial`; no se modifica la base productiva desde esta tarea.
2. Verificar API_KEY_GRIBA y `Empresa.erp_identifier` en el servidor, y storage bucket configurado. No copiar esas credenciales a la app.
3. Instalar `app/build/outputs/apk/debug/app-debug.apk` en un Android 7 o superior. Es un APK de desarrollo, no la firma definitiva de distribucion.
4. En la primera apertura ingresar solo el dominio HTTPS del backend, por ejemplo `https://conformados.ejemplo.com/`. El servidor debe tener disponible `/api/app/v1/`; un backend anterior devolvera error hasta desplegarlo.
5. Elegir empresa, escanear el QR del remito o ingresar numero/OID. Si falta localmente, el backend resuelve e importa desde ERP. Si tiene varias hojas, elegir la correcta.
6. Capturar el documento, revisar la foto, confirmar legibilidad y duplicada si corresponde, y enviar. La foto queda temporalmente en el telefono hasta que el servidor confirma la carga.
7. Revisar Mis envios: cola, estado, motivo y reintentos. La validacion se hace en el panel existente; la app consulta cambios al abrir y cada 30 segundos mientras esta activa.

Los avisos son locales con vibracion si el usuario lo permite. Con la app cerrada no se promete aviso inmediato. Las subidas pendientes usan WorkManager y pueden continuar con red en segundo plano; los estados se consultan en primer plano.

## Alcance implementado

- Registro automatico sin usuario/password: secreto de 256 bits cifrado con Android Keystore y distinto por servidor; el backend guarda hash.
- Empresas recordadas, escaneo QR CameraX/ML Kit, linterna y entrada manual.
- Alternativa por hoja con QR/link, OID o numero ER. Los links se interpretan como datos y nunca se abren; deben corresponder a la empresa elegida.
- Resolucion/importacion ERP sin marcar recepcion fisica ni reabrir hojas cerradas/anuladas. Usa datos locales cuando ya existen; un desconocido con ERP caido muestra error recuperable.
- Scanner documental ML Kit, camara simple y galeria de respaldo. Normalizacion EXIF, JPEG lado largo hasta 2000px/calidad 80 y vista previa obligatoria.
- Room + WorkManager: UUID estable por envio, reintento exponencial de errores temporales, errores definitivos visibles, foto conservada hasta confirmacion y borrada del almacenamiento temporal tras exito.
- No entregado con motivo/comentario, sin cerrar el remito. Mis envios muestra estados de esta instalacion; observados/rechazados permiten nueva captura.
- Material 3 claro/oscuro, botones tactiles grandes, estados de carga/vacio/error/sin red, entrada manual y Ajustes al denegar camara.

## Limites de esta primera version

- Aun hay que desplegar la API y probar con un remito real en un telefono fisico; las pruebas automatizadas no cargan documentos a Railway ni consultan el ERP real.
- Retiros sin hoja, varias paginas/PDF, captura simple con recorte manual y nombre de quien entrega quedan pendientes. El recorte de perspectiva esta disponible en el scanner documental; la camara simple solo permite repetir o revisar la foto.
- El lector QR y el scanner documental pueden necesitar descargar componentes de Play Services durante su primer uso. Para equipos sin esos servicios quedan entrada manual y camara/galeria.
- Una evidencia subida queda pendiente de validacion. La app no valida, cierra hojas ni crea remitos manuales.
- Firma release y applicationId definitivo `com.conformados.app` pendientes antes de distribucion estable. No versionar keystores.
- El objetivo de menos de 15MB corresponde al release optimizado; no al APK debug de prueba.

## Abrir y compilar

Abrir esta carpeta `android-app/` en Android Studio como proyecto existente. JDK compatible con Gradle 9.3.1 (17 a 25), SDK Platform 37 y Build Tools 36.0.0. Android Studio genera `local.properties`; tambien se puede copiar `local.properties.example` ajustando la ruta SDK.

```powershell
$env:JAVA_HOME = 'C:\Program Files\Android\Android Studio\jbr'
$env:GRADLE_USER_HOME = "$PWD\.gradle"
.\gradlew.bat :app:assembleDebug :app:lintDebug
# Con emulador o telefono conectado:
.\gradlew.bat :app:connectedDebugAndroidTest
```

En Linux/macOS usar `sh ./gradlew` con JDK y SDK configurados. Gradle Wrapper y su distribucion tienen SHA-256 verificado. Los APK, caches, reportes y configuracion local estan ignorados por Git; schemas Room se versionan.

Stack fijado: AGP 9.1.1, Kotlin integrado 2.2.10, KSP 2.3.4, Compose Material 3, CameraX, ML Kit, Room, WorkManager y Retrofit/OkHttp. El manifiesto bloquea HTTP y backups; no se desactiva validacion TLS. El certificado del servidor HTTPS de pruebas solo se confia mediante un transporte inyectado en los tests.

## Documentacion

- [Inventario por archivo/clase/funcion](docs/estructura.md).
- [Contrato API y despliegue](../docs/api_app_android.md).
- [Inventario backend movil](../docs/estructura_api_android.md).
- [Requerimiento y limites funcionales](../docs/requerimiento_app_android.md).

## Verificacion del 2026-12-09

- Backend: 151 pruebas aprobadas, incluidas 19 de API movil; migraciones sin cambios pendientes de generar. DB, storage y ERP aislados.
- Android: `assembleDebug`, `assembleRelease` y `lintDebug` completados; lint sin errores, con avisos de actualizacion/estilo pendientes de pulido.
- Emulador Android 17/API 37: 8 pruebas instrumentadas aprobadas (HTTPS de prueba, idempotencia/reintentos, retencion de fotos, Keystore, validacion de servidor/QR y pantalla inicial).
- Release optimizado sin firma de distribucion: aproximadamente 2,7 MB. El debug instalable de prueba pesa aproximadamente 16,5 MB.
- Pruebas visuales de pantalla inicial e instalacion realizadas en emulador. Queda pendiente verificar camara fisica, calidad de foto y circuito real contra Railway despues del despliegue.
