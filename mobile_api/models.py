"""Identidad de instalacion y correlacion de envios; el dominio sigue en tracking."""
from django.db import models


class DispositivoApp(models.Model):
    install_id = models.UUIDField(unique=True)
    secreto_hash = models.CharField(max_length=64)
    nombre = models.CharField(max_length=120, blank=True)
    activo = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)


class EnvioApp(models.Model):
    dispositivo = models.ForeignKey(DispositivoApp, on_delete=models.PROTECT, related_name="envios")
    client_upload_id = models.UUIDField()
    huella = models.CharField(max_length=64)
    evidencia = models.OneToOneField("tracking.Evidencia", null=True, blank=True, on_delete=models.CASCADE)
    intento = models.OneToOneField("tracking.IntentoEntrega", null=True, blank=True, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        constraints = [
            models.UniqueConstraint(fields=["dispositivo", "client_upload_id"], name="app_envio_idempotente"),
            models.CheckConstraint(
                check=(models.Q(evidencia__isnull=False, intento__isnull=True)
                           | models.Q(evidencia__isnull=True, intento__isnull=False)),
                name="app_envio_un_documento",
            ),
        ]


def apk_upload_to(instance, filename):
    """Clave estable en el storage: app-android/conformados-<version>.apk."""
    return f"app-android/conformados-{instance.version}.apk"


class AppAndroidRelease(models.Model):
    """Version del APK publicada para descarga; el archivo vive en el storage por defecto."""
    version = models.CharField(max_length=30, unique=True)
    archivo = models.FileField(upload_to=apk_upload_to, max_length=200)
    tamano = models.PositiveBigIntegerField(default=0, editable=False)
    notas = models.CharField(max_length=300, blank=True)
    activa = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def save(self, *args, **kwargs):
        if self.archivo:
            self.tamano = self.archivo.size
        super().save(*args, **kwargs)

    def __str__(self):
        return f"App Android {self.version}"
