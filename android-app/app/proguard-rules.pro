# Gson utiliza los nombres de campos de DTOs remotos y snapshots locales de remito.
# Preservar este contrato tambien en el APK release optimizado.
-keep,allowoptimization class com.conformados.app.data.remote.** { *; }

# ML Kit (lector QR y escaner de documentos) registra componentes por reflexion/metadata;
# ofuscarlos rompe BarcodeScanning.getClient en el APK release.
-keep class com.google.mlkit.** { *; }
-keep class com.google.android.gms.internal.mlkit_vision_** { *; }
-keep class com.google.android.gms.internal.mlkit_common.** { *; }
-keep class * implements com.google.firebase.components.ComponentRegistrar { *; }
-keep class * implements com.google.android.gms.common.internal.* { *; }
-dontwarn com.google.mlkit.**
