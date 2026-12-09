from django.core.files.base import ContentFile
from django.core.management import call_command
from django.test import TestCase

from mobile_api.models import AppAndroidRelease
from mobile_api.releases import publicar_apk

APK = b"PK\x03\x04apk-de-prueba"


class DescargaAppTests(TestCase):
    def test_pagina_sin_release_no_falla(self):
        response = self.client.get("/app/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Todavía no hay una versión publicada")
        self.assertEqual(self.client.get("/app/descargar/").status_code, 404)

    def test_pagina_con_release_muestra_version_y_direccion(self):
        release = AppAndroidRelease(version="0.1.0")
        release.archivo.save("x.apk", ContentFile(APK), save=False)
        release.save()
        response = self.client.get("/app/")
        self.assertContains(response, "0.1.0")
        self.assertContains(response, "http://testserver/")
        self.assertContains(response, "noindex")
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(release.tamano, len(APK))

    def test_descarga_entrega_apk_de_la_version_activa_mas_reciente(self):
        for version, activa in (("0.1.0", True), ("0.2.0", False)):
            release = AppAndroidRelease(version=version, activa=activa)
            release.archivo.save("x.apk", ContentFile(APK + version.encode()), save=False)
            release.save()
        response = self.client.get("/app/descargar/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/vnd.android.package-archive")
        self.assertIn("conformados-0.1.0.apk", response["Content-Disposition"])
        self.assertEqual(b"".join(response.streaming_content), APK + b"0.1.0")

    def test_comando_publicar_apk(self):
        import tempfile, os
        with tempfile.NamedTemporaryFile(suffix=".apk", delete=False) as f:
            f.write(APK)
        try:
            call_command("publicar_apk", f.name, "--app-version", "1.0.0")
            publicar_apk(f.name, "1.0.0")  # republicar no duplica
        finally:
            os.unlink(f.name)
        release = AppAndroidRelease.objects.get(version="1.0.0")
        self.assertEqual(release.archivo.name, "app-android/conformados-1.0.0.apk")
        self.assertEqual(AppAndroidRelease.objects.count(), 1)
