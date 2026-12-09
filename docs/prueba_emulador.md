# Probar directamente en el emulador

Desde la raiz del repositorio:

```powershell
powershell -ExecutionPolicy Bypass -File android-app/probar-emulador.ps1
```

Compila debug, inicia demo y emulador visible, instala APK, copia una foto y abre la app conectada a empresa DEMO. Con el APK actualizado se puede agregar `-SinCompilar`.

## Recorrido

1. Buscar remito `00009-00028315` (precargado) o `00009-00028316` (importacion desde ERP simulado).
2. Tocar Escanear conformado y capturar el documento de prueba (el emulador necesita Google Play Services; la galeria ya no esta permitida). Debe estar marcado DEMO / SIN VALIDEZ.
3. Confirmar legibilidad y enviar. Abrir Mis envios para ver Pendiente de revision.
4. Abrir [panel local](http://127.0.0.1:8020/demo/), actualizar la pagina y validar, observar o rechazar indicando motivo.
5. Actualizar Mis envios para ver el resultado. Activar avisos permite probar notificacion local/vibracion. La camara virtual del emulador no reemplaza la prueba posterior en telefono fisico.

## Aislamiento

La API nueva en Railway respondio 404 al preparar esta demo (2026-12-09). Esta demo individual usa DB SQLite y storage exclusivamente en memoria, fixtures ERP y un unico proceso local; no carga `.env`, consulta ERP real ni modifica Railway. Al cerrar el servidor se pierde lo cargado. El JPEG en `.tooling` es una fixture, nunca destino definitivo de evidencias.

El backend escucha solo en `127.0.0.1:8020`; adb reverse conecta ese puerto al loopback del emulador. Solo debug permite HTTP en ese host/puerto exacto. Release exige HTTPS e ignora la preconfiguracion de demo; TLS no se deshabilita para conexiones HTTPS.

Si se reinicia el backend se borra la demo, mientras el telefono puede conservar su cola anterior. Para un reinicio total se pueden borrar datos exclusivamente de esta instalacion de prueba, siempre que no tenga evidencia real pendiente.

## Inventario

### android-app/probar-emulador.ps1

Comprueba/inicia backend, compila debug, inicia o reutiliza emulador, instala APK, copia fixture y abre la app preconfigurada. Logs en `android-app/.tooling/`.

### tools/emulator_backend.py

- `main()`: migra esquema en memoria, importa fixture con servicios existentes y sirve API/estaticos en un hilo local.
- `consulta_demo(...)`: consulta ERP simulada solo dentro de ese proceso; responde fixtures de remito y hoja, sin red externa.
- `create_sample_image()`: genera JPEG identificado como DEMO / SIN VALIDEZ.

### tools/emulator_views.py

- `health(...)`: identifica demo para no reutilizar otro servicio del mismo puerto.
- `panel(...)`: muestra cargas y reutiliza formulario/servicio administrativo para cambiar estados con CSRF.
- `image(...)`: muestra evidencia recibida desde storage en memoria.

### tools/emulator_urls.py y tools/templates/emulator.html

Montan rutas exclusivas y panel responsive Bootstrap de demo. No se incluyen en las rutas productivas.

### config/settings/emulator.py

Extiende aislamiento de tests; admite solo loopback y template/rutas de demo. No sirve para trabajo funcional compartido ni produccion.

### Android debug

- `app/src/debug/AndroidManifest.xml` y `res/xml/debug_network_security.xml`: excepcion de red HTTP restringida al loopback, incluida solo en debug.
- `IdentityStore.normalizeServer(...)`: acepta el origen local exacto solo con BuildConfig.DEBUG.
- `MainActivity.onCreate(...)`: reconoce extra `servidor_prueba` solo en debug y solo para ese loopback.
- `app/build.gradle.kts`: genera BuildConfig para separar comportamiento debug/release.
