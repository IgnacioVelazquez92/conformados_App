from django.urls import path

from . import downloads

urlpatterns = [
    path("", downloads.descargar_app, name="descargar_app"),
    path("descargar/", downloads.descargar_apk, name="descargar_apk"),
]
