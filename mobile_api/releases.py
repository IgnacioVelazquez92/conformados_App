"""Publicacion y consulta de versiones del APK Android."""
from pathlib import Path

from django.core.files.base import ContentFile

from .models import AppAndroidRelease


def release_activa():
    """Devuelve la version activa mas reciente o None."""
    return AppAndroidRelease.objects.filter(activa=True).exclude(archivo="").first()


def publicar_apk(ruta, version, notas=""):
    """Sube el APK al storage por defecto y deja la version activa (reemplaza el archivo si ya existe)."""
    contenido = Path(ruta).read_bytes()
    release = AppAndroidRelease.objects.filter(version=version).first() or AppAndroidRelease(version=version)
    if release.pk and release.archivo:
        release.archivo.delete(save=False)
    release.notas = notas
    release.activa = True
    release.archivo.save(f"conformados-{version}.apk", ContentFile(contenido), save=False)
    release.save()
    return release
