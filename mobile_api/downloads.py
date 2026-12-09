"""Paginas publicas de descarga del APK; sin login porque los choferes no tienen usuario."""
from django.http import FileResponse, Http404
from django.shortcuts import render

from .releases import release_activa


def descargar_app(request):
    response = render(request, "mobile_api/descargar_app.html", {
        "release": release_activa(), "server_url": request.build_absolute_uri("/"),
    })
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


def descargar_apk(request):
    release = release_activa()
    if release is None:
        raise Http404("No hay una version publicada.")
    try:
        archivo = release.archivo.open("rb")
    except OSError:
        raise Http404("El archivo no esta disponible.")
    return FileResponse(archivo, as_attachment=True, filename=f"conformados-{release.version}.apk",
                        content_type="application/vnd.android.package-archive")
