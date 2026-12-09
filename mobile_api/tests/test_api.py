import uuid
from unittest.mock import patch

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from mobile_api.models import DispositivoApp, EnvioApp
from tracking.models import Empresa, Evidencia, EventoTrazabilidad, HojaRuta, IntentoEntrega, Remito
from tracking.services.erp_client import ErpApiUnavailableError
from tracking.tests.test_import_erp import fila, HOJA_OID, R1

BASE = "/api/app/v1/"


class AppApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.install_id = str(uuid.uuid4())
        self.secret = "a" * 64
        self.empresa = Empresa.objects.create(code="test-app", name="Empresa prueba", slug="test-app", erp_identifier="pharma")
        self.otra = Empresa.objects.create(code="otra-app", name="Otra empresa", slug="otra-app")
        self.hoja = HojaRuta.objects.create(empresa=self.empresa, oid=HOJA_OID, nro_entrega="ER0010017635", fecha="2026-12-08", estado="abierta")
        self.remito = Remito.objects.create(empresa=self.empresa, hoja_ruta=self.hoja, remito_uid=R1, numero="00009-00028315", cliente="Cliente", direccion="Calle 123")
        self.registrar()

    def registrar(self):
        response = self.client.post(BASE + "dispositivos/", {"install_id": self.install_id, "secreto": self.secret}, format="json")
        self.assertIn(response.status_code, (200, 201))
        self.client.credentials(HTTP_AUTHORIZATION=f"Device {self.install_id}:{self.secret}")

    def resolver(self, **extra):
        return self.client.post(BASE + "remitos/resolver/", {"empresa": self.empresa.slug, "codigo": R1, **extra}, format="json")

    def carga(self, upload_id=None, content=b"\xff\xd8\xff\xe0foto", **extra):
        data = {"empresa": self.empresa.slug, "remito_id": self.remito.pk, "client_upload_id": str(upload_id or uuid.uuid4()), "confirmar_legibilidad": "true", "archivo": SimpleUploadedFile("foto.jpg", content, "image/jpeg"), **extra}
        return self.client.post(BASE + "evidencias/", data, format="multipart")

    def test_registro_idempotente_no_expone_secreto(self):
        self.client.credentials()
        payload = {"install_id": self.install_id, "secreto": self.secret}
        response = self.client.post(BASE + "dispositivos/", payload, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("secreto", response.data)
        payload["secreto"] = "b" * 64
        self.assertEqual(self.client.post(BASE + "dispositivos/", payload, format="json").status_code, 409)

    def test_todas_las_consultas_requieren_dispositivo(self):
        self.client.credentials()
        self.assertEqual(self.client.get(BASE + "envios/").status_code, 401)
        self.assertEqual(self.resolver().status_code, 401)
        self.client.credentials(HTTP_AUTHORIZATION=f"Device {self.install_id}:" + "b" * 64)
        self.assertEqual(self.client.get(BASE + "empresas/").status_code, 401)

    def test_dispositivo_desactivado(self):
        DispositivoApp.objects.filter(install_id=self.install_id).update(activo=False)
        self.assertEqual(self.client.get(BASE + "envios/").status_code, 401)

    @patch("mobile_api.resolution.buscar_hojas_por_remito")
    def test_resuelve_local_sin_erp_y_audita(self, consultar):
        self.assertEqual(self.resolver().status_code, 200)
        consultar.assert_not_called()
        self.assertTrue(EventoTrazabilidad.objects.filter(tipo="apertura_link", remito=self.remito).exists())
        self.assertEqual(self.resolver(codigo="0000900028315").data["remito"]["id"], self.remito.pk)

    def test_hoja_cerrada_o_anulada_no_admite_resolucion_ni_carga(self):
        for estado in ("cerrada", "anulada"):
            self.hoja.estado = estado
            self.hoja.save()
            self.assertEqual(self.resolver().status_code, 409)
            self.assertEqual(self.carga().status_code, 409)
        self.assertFalse(Evidencia.objects.exists())

    @patch("mobile_api.resolution.buscar_hojas_por_remito", side_effect=ErpApiUnavailableError())
    def test_desconocido_con_api_caida_no_inventa_remito(self, consultar):
        response = self.resolver(codigo=str(uuid.uuid4()))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(Remito.objects.count(), 1)

    @patch("mobile_api.resolution.buscar_hojas_por_remito")
    def test_codigo_invalido_no_consulta_erp(self, consultar):
        self.assertEqual(self.resolver(codigo="' OR 1=1 --").status_code, 400)
        consultar.assert_not_called()

    @patch("mobile_api.resolution.buscar_hojas_por_remito", return_value=[])
    def test_no_filtra_remito_de_otra_empresa(self, consultar):
        self.otra.erp_identifier = "fenix"
        self.otra.save(update_fields=["erp_identifier"])
        self.assertEqual(self.resolver(empresa=self.otra.slug).status_code, 404)
        self.assertEqual(self.carga(empresa=self.otra.slug).status_code, 404)

    @patch("mobile_api.resolution.buscar_hojas_por_remito")
    @patch("tracking.services.import_erp.buscar_hoja_por_numero")
    def test_importa_al_escanear_sin_marcar_recepcion_fisica(self, buscar_hoja, buscar_remito):
        self.remito.delete()
        self.hoja.delete()
        buscar_remito.return_value = [{"OidEntregaReparto": HOJA_OID, "NumeroEntregaReparto": "ER0010017635", "EstadoEntregaReparto": 2, "FechaEntregaReparto": "2026-12-05"}]
        buscar_hoja.return_value = [fila(EstadoEntregaReparto=2)]
        response = self.resolver()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["origen"], "erp")
        self.assertIsNone(Remito.objects.get(remito_uid=R1).recepcion_fisica_at)
        self.assertFalse(EventoTrazabilidad.objects.filter(tipo="recepcion_fisica").exists())

    @patch("mobile_api.resolution.buscar_hojas_por_remito")
    @patch("tracking.services.import_erp.buscar_hoja_por_numero")
    def test_importacion_no_reabre_hoja_cerrada(self, buscar_hoja, buscar_remito):
        self.remito.delete()
        HojaRuta.objects.filter(pk=self.hoja.pk).update(estado="cerrada")
        buscar_remito.return_value = [{"OidEntregaReparto": HOJA_OID, "NumeroEntregaReparto": self.hoja.nro_entrega, "EstadoEntregaReparto": 2, "FechaEntregaReparto": "2026-12-05"}]
        buscar_hoja.return_value = [fila()]
        self.assertEqual(self.resolver().status_code, 409)
        self.hoja.refresh_from_db()
        self.assertEqual(self.hoja.estado, "cerrada")
        self.assertFalse(Remito.objects.exists())

    def test_ambiguedad_requiere_elegir_hoja(self):
        otra_hoja = HojaRuta.objects.create(empresa=self.empresa, oid=uuid.uuid4(), nro_entrega="ER0010017636", fecha="2026-12-08", estado="abierta")
        Remito.objects.create(empresa=self.empresa, hoja_ruta=otra_hoja, remito_uid=R1, numero=self.remito.numero, cliente="Cliente", direccion="Calle")
        response = self.resolver()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(len(response.data["hojas"]), 2)
        self.assertEqual(self.resolver(hoja_oid=str(self.hoja.oid)).data["remito"]["id"], self.remito.pk)

    def test_carga_pendiente_con_storage_configurado_y_trazabilidad(self):
        response = self.carga()
        self.assertEqual(response.status_code, 201, response.data)
        evidencia = Evidencia.objects.get()
        self.assertEqual(evidencia.origen, "app")
        self.assertEqual(evidencia.estado_validacion, "pendiente_revision")
        self.assertEqual(evidencia.canal, "logistica")
        self.assertIn(self.empresa.slug, evidencia.archivo.name)
        self.assertTrue(evidencia.archivo.storage.exists(evidencia.archivo.name))
        self.assertIn(self.install_id, EventoTrazabilidad.objects.get(tipo="carga_evidencia").detalle)

    def test_reintento_no_duplica_y_permite_recuperar_respuesta_tras_cierre(self):
        uid = uuid.uuid4()
        first = self.carga(uid)
        HojaRuta.objects.filter(pk=self.hoja.pk).update(estado="cerrada")
        second = self.carga(uid)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.data["id"], second.data["id"])
        self.assertEqual(Evidencia.objects.count(), 1)
        self.assertEqual(EventoTrazabilidad.objects.filter(tipo="carga_evidencia").count(), 1)

    def test_identificador_reusado_con_otro_contenido_se_rechaza(self):
        uid = uuid.uuid4()
        self.carga(uid)
        self.assertEqual(self.carga(uid, content=b"otra foto").status_code, 409)
        self.assertEqual(EnvioApp.objects.count(), 1)

    def test_duplicada_se_confirma_explicitamente(self):
        self.carga()
        self.assertEqual(self.carga().status_code, 409)
        self.assertEqual(self.carga(permitir_duplicada="true").status_code, 201)
        self.assertEqual(Evidencia.objects.count(), 2)

    def test_requiere_vista_previa_y_limita_tamano_y_tipo(self):
        self.assertEqual(self.carga(confirmar_legibilidad="false").status_code, 400)
        self.assertEqual(self.carga(archivo=SimpleUploadedFile("archivo.txt", b"texto", "text/plain")).status_code, 400)
        with self.settings(EVIDENCIA_MAX_IMAGE_SIZE_MB=0):
            self.assertEqual(self.carga().status_code, 400)
        self.assertFalse(Evidencia.objects.exists())

    def test_estados_solo_del_dispositivo_actual(self):
        self.carga()
        evidencia = Evidencia.objects.get()
        evidencia.estado_validacion = "rechazada"
        evidencia.comentario = "Imagen borrosa"
        evidencia.save()
        response = self.client.get(BASE + "envios/")
        self.assertEqual(response.data["results"][0]["estado"], "rechazada")
        self.assertEqual(response.data["results"][0]["comentario"], "Imagen borrosa")
        self.install_id = str(uuid.uuid4())
        self.client.credentials()
        self.registrar()
        self.assertEqual(self.client.get(BASE + "envios/").data["count"], 0)

    def test_no_entregado_no_cierra_remito_y_es_idempotente(self):
        data = {"empresa": self.empresa.slug, "remito_id": self.remito.pk, "client_upload_id": str(uuid.uuid4()), "motivo": "cliente_ausente"}
        self.assertEqual(self.client.post(BASE + "no-entregado/", data, format="json").status_code, 201)
        self.assertEqual(self.client.post(BASE + "no-entregado/", data, format="json").status_code, 200)
        self.assertEqual(IntentoEntrega.objects.count(), 1)
        self.remito.refresh_from_db()
        self.assertEqual(self.remito.estado, "intento_fallido")

    def test_hoja_local_lista_sus_remitos(self):
        response = self.client.post(BASE + "hojas/resolver/", {"empresa": self.empresa.slug, "codigo": str(self.hoja.oid)}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["remitos"][0]["id"], self.remito.pk)

    def resolver_sin_empresa(self, **datos):
        return self.client.post(BASE + "remitos/resolver/", datos, format="json")

    @patch("mobile_api.resolution.buscar_hojas_por_remito")
    def test_sin_empresa_resuelve_local_y_queda_ligado_a_su_empresa(self, consultar):
        response = self.resolver_sin_empresa(codigo=R1)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["remito"]["empresa"], self.empresa.slug)
        consultar.assert_not_called()
        self.assertEqual(self.carga().status_code, 201)

    def test_sin_empresa_varias_coincidencias_pide_elegir_con_empresa(self):
        hoja = HojaRuta.objects.create(empresa=self.otra, oid=uuid.uuid4(), nro_entrega="ER0099999999", fecha="2026-12-08", estado="abierta")
        Remito.objects.create(empresa=self.otra, hoja_ruta=hoja, remito_uid=R1, numero=self.remito.numero, cliente="Otro", direccion="Calle")
        response = self.resolver_sin_empresa(codigo=R1)
        self.assertEqual(response.status_code, 409)
        self.assertEqual({h["empresa"] for h in response.data["hojas"]}, {self.empresa.slug, self.otra.slug})
        self.assertTrue(all(h["empresa_nombre"] for h in response.data["hojas"]))
        elegido = self.resolver_sin_empresa(codigo=R1, hoja_oid=str(hoja.oid))
        self.assertEqual(elegido.data["remito"]["empresa"], self.otra.slug)

    @patch("mobile_api.resolution.buscar_hojas_por_remito", return_value=[])
    def test_sin_empresa_inexistente_es_404(self, consultar):
        self.assertEqual(self.resolver_sin_empresa(codigo=str(uuid.uuid4())).status_code, 404)

    @patch("mobile_api.resolution.buscar_hojas_por_remito", side_effect=ErpApiUnavailableError())
    def test_sin_empresa_con_erp_caido_es_503(self, consultar):
        self.assertEqual(self.resolver_sin_empresa(codigo=str(uuid.uuid4())).status_code, 503)

    def test_hoja_sin_empresa_por_oid(self):
        response = self.client.post(BASE + "hojas/resolver/", {"codigo": str(self.hoja.oid)}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["remitos"][0]["id"], self.remito.pk)

    def test_hoja_sin_empresa_numero_repetido_pide_elegir(self):
        HojaRuta.objects.create(empresa=self.otra, oid=uuid.uuid4(), nro_entrega=self.hoja.nro_entrega, fecha="2026-12-08", estado="abierta")
        response = self.client.post(BASE + "hojas/resolver/", {"codigo": self.hoja.nro_entrega}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(len(response.data["hojas"]), 2)
        elegida = self.client.post(BASE + "hojas/resolver/", {"codigo": self.hoja.nro_entrega, "hoja_oid": str(self.hoja.oid)}, format="json")
        self.assertEqual(elegida.status_code, 200)
