# Gson utiliza los nombres de campos de DTOs remotos y snapshots locales de remito.
# Preservar este contrato tambien en el APK release optimizado.
-keep,allowoptimization class com.conformados.app.data.remote.** { *; }
