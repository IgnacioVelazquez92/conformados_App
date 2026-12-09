import uuid
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from tracking.models import Empresa, EventoTrazabilidad, HojaRuta, Remito
from tracking.services.erp_client import (
    ErpApiAuthError,
    ErpApiConfigError,
    ErpApiQueryError,
    ErpApiUnavailableError,
)
from tracking.services.import_erp import (
    ErpImportError,
    build_parsed_from_erp_rows,
    import_hoja_desde_erp,
    obtener_hoja_desde_erp,
)

BUSCAR = "tracking.services.import_erp.buscar_hoja_por_numero"
HOJA_OID = "66D4FF99-0081-4D15-B04D-37B51C26DBAE"
R1 = "11111111-1111-4111-8111-111111111111"
R2 = "22222222-2222-4222-8222-222222222222"


def fila(remito_oid=R1, numero_remito="00009-00028315", **extra):
    base = {
        "OidEntregaReparto": HOJA_OID,
        "NumeroEntregaReparto": "ER0010017635",
        "FechaEntregaReparto": "2026-12-05T10:30:00",
        "TipoTransporte": "Transporte Propio",
        "Flete": "CAMION 1",
        "Chofer": "PEREZ JUAN",
        "Acompaniante": None,
        "TransporteTercero": None,
        "OidRemitoFiscal": remito_oid,
        "NumeroRemito": numero_remito,
        "Cliente": "CLIENTE SA",
        "SubCliente": None,
        "ObservacionesRemito": None,
        "Direccion": "CALLE 123",
        "FechaRemito": "2026-12-04T08:00:00",
    }
    base.update(extra)
    return base


class BuildParsedTests(TestCase):
    def test_mapea_cabecera_y_remitos(self):
        parsed = build_parsed_from_erp_rows([fila(), fila(R2, "00009-00028316")])
        self.assertEqual(parsed["oid"], uuid.UUID(HOJA_OID))
        self.assertEqual(parsed["nro_entrega"], "ER0010017635")
        self.assertEqual(parsed["fecha"].isoformat(), "2026-12-05")
        self.assertEqual(parsed["chofer"], "PEREZ JUAN")
        self.assertEqual(parsed["acompanante"], "")
        self.assertEqual(parsed["transporte"], "")
        self.assertEqual(len(parsed["remitos"]), 2)
        r = parsed["remitos"][0]
        self.assertEqual(r.remito_uid, R1)
        self.assertEqual(r.subcliente, "")
        self.assertEqual(r.observacion, "")
        self.assertEqual(r.fecha, "2026-12-04")

    def test_remito_uid_se_guarda_como_uuid_minuscula(self):
        parsed = build_parsed_from_erp_rows([fila(R1.upper())])
        self.assertEqual(parsed["remitos"][0].remito_uid, R1)

    def test_deduplica_por_oid_remito(self):
        parsed = build_parsed_from_erp_rows([fila(), fila(), fila(R2, "00009-00028316")])
        self.assertEqual([r.remito_uid for r in parsed["remitos"]], [R1, R2])

    def test_descarta_filas_sin_oid_remito(self):
        parsed = build_parsed_from_erp_rows([fila(), fila(None, None)])
        self.assertEqual(len(parsed["remitos"]), 1)

    def test_hoja_inexistente(self):
        with self.assertRaisesMessage(ErpImportError, "No se encontro la hoja ER0010017635 en Pharmacenter"):
            build_parsed_from_erp_rows([], nombre_empresa="Pharmacenter", numero="ER0010017635")

    def test_hoja_sin_remitos(self):
        fila_vacia = fila(None, None, Cliente=None, Direccion=None, FechaRemito=None)
        with self.assertRaisesMessage(ErpImportError, "no tiene remitos"):
            build_parsed_from_erp_rows([fila_vacia], nombre_empresa="Pharmacenter", numero="ER0010017635")

    def test_oid_hoja_invalido(self):
        with self.assertRaises(ErpImportError):
            build_parsed_from_erp_rows([fila(OidEntregaReparto="xx")])


class ObtenerHojaTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(code="t_pharma", name="Pharma Test", slug="pharma-test", erp_identifier="pharma")

    def test_usa_tenant_de_la_empresa(self):
        with mock.patch(BUSCAR, return_value=[fila()]) as buscar:
            parsed = obtener_hoja_desde_erp(self.empresa, " er0010017635 ")
        buscar.assert_called_once_with("pharma", "ER0010017635")
        self.assertEqual(len(parsed["remitos"]), 1)

    def test_empresa_sin_tenant_no_consulta(self):
        self.empresa.erp_identifier = ""
        with mock.patch(BUSCAR) as buscar:
            with self.assertRaisesMessage(ErpImportError, "no tiene configurado el identificador del ERP"):
                obtener_hoja_desde_erp(self.empresa, "ER0010017635")
        buscar.assert_not_called()

    def test_numero_invalido_no_consulta(self):
        with mock.patch(BUSCAR) as buscar:
            with self.assertRaises(ErpImportError):
                obtener_hoja_desde_erp(self.empresa, "1; DROP TABLE x")
        buscar.assert_not_called()

    def test_errores_del_cliente_se_traducen(self):
        casos = [
            (ErpApiUnavailableError("x"), "no esta disponible"),
            (ErpApiAuthError("x"), "rechazada"),
            (ErpApiConfigError("API_KEY_GRIBA secreta"), "no esta configurada"),
            (ErpApiQueryError("SELECT interno"), "rechazo la consulta"),
        ]
        for exc, texto in casos:
            with self.subTest(exc=type(exc).__name__), mock.patch(BUSCAR, side_effect=exc):
                with self.assertRaises(ErpImportError) as ctx:
                    obtener_hoja_desde_erp(self.empresa, "ER0010017635")
                self.assertIn(texto, str(ctx.exception))
                self.assertNotIn("secreta", str(ctx.exception))
                self.assertNotIn("SELECT", str(ctx.exception))

    def test_datos_faltantes_dan_error_de_validacion(self):
        with mock.patch(BUSCAR, return_value=[fila(Direccion=None)]):
            with self.assertRaisesMessage(ErpImportError, "falta direccion"):
                obtener_hoja_desde_erp(self.empresa, "ER0010017635")

    def test_hoja_sin_fecha(self):
        with mock.patch(BUSCAR, return_value=[fila(FechaEntregaReparto=None)]):
            with self.assertRaises(ErpImportError):
                obtener_hoja_desde_erp(self.empresa, "ER0010017635")


class ImportHojaTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(code="t_pharma", name="Pharma Test", slug="pharma-test", erp_identifier="pharma")

    def _importar(self, filas):
        with mock.patch(BUSCAR, return_value=filas):
            return import_hoja_desde_erp(self.empresa, "ER0010017635")

    def test_importa_hoja_remitos_y_eventos(self):
        hoja = self._importar([fila(), fila(R2, "00009-00028316")])
        self.assertEqual(hoja.empresa, self.empresa)
        self.assertEqual(hoja.estado, HojaRuta.Estado.ABIERTA)
        self.assertEqual(hoja.remitos.count(), 2)
        self.assertFalse(hoja.archivo_pdf_original)
        eventos = EventoTrazabilidad.objects.filter(hoja_ruta=hoja, tipo=EventoTrazabilidad.Tipo.IMPORTACION)
        self.assertEqual(eventos.count(), 3)
        self.assertTrue(all("ERP" in e.detalle for e in eventos))

    def test_reimportar_conserva_pdf_existente(self):
        hoja = self._importar([fila()])
        HojaRuta.objects.filter(pk=hoja.pk).update(archivo_pdf_original="hojas-ruta/x/original.pdf")
        hoja = self._importar([fila(), fila(R2, "00009-00028316")])
        hoja.refresh_from_db()
        self.assertEqual(hoja.archivo_pdf_original.name, "hojas-ruta/x/original.pdf")
        self.assertEqual(Remito.objects.filter(hoja_ruta=hoja).count(), 2)

    def test_hoja_anulada_no_se_reimporta(self):
        hoja = self._importar([fila()])
        HojaRuta.objects.filter(pk=hoja.pk).update(estado=HojaRuta.Estado.ANULADA)
        with self.assertRaisesMessage(ValueError, "anulada"):
            self._importar([fila()])

    def test_misma_hoja_en_otra_empresa_no_se_mezcla(self):
        otra = Empresa.objects.create(code="t_dyn", name="Dyn Test", slug="dyn-test", erp_identifier="dynamic")
        self._importar([fila()])
        with mock.patch(BUSCAR, return_value=[fila()]) as buscar:
            import_hoja_desde_erp(otra, "ER0010017635")
        buscar.assert_called_once_with("dynamic", "ER0010017635")
        self.assertEqual(HojaRuta.objects.filter(oid=HOJA_OID).count(), 2)


class PanelImportarErpViewTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(code="t_pharma", name="Pharma Test", slug="pharma-test", erp_identifier="pharma")
        self.user = User.objects.create_superuser("admin_t", "a@a.com", "x")
        self.client.force_login(self.user)
        session = self.client.session
        session["active_empresa_slug"] = self.empresa.slug
        session.save()
        self.url = "/panel/importar/erp/"

    def test_get(self):
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_preview_e_import(self):
        with mock.patch(BUSCAR, return_value=[fila()]):
            r = self.client.post(self.url, {"numero_hoja": "er0010017635", "action": "preview"})
            self.assertContains(r, "CLIENTE SA")
            self.assertContains(r, "Confirmar importacion")
            self.assertEqual(HojaRuta.objects.count(), 0)
            r = self.client.post(self.url, {"numero_hoja": "ER0010017635", "action": "import"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(HojaRuta.objects.count(), 1)

    def test_import_sin_preview_no_escribe(self):
        with mock.patch(BUSCAR, return_value=[fila()]):
            r = self.client.post(self.url, {"numero_hoja": "ER0010017635", "action": "import"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(HojaRuta.objects.count(), 0)

    def test_errores_se_muestran_sin_500(self):
        with mock.patch(BUSCAR, side_effect=ErpApiUnavailableError("x")):
            r = self.client.post(self.url, {"numero_hoja": "ER0010017635", "action": "preview"})
        self.assertContains(r, "no esta disponible")
        r = self.client.post(self.url, {"numero_hoja": "abc", "action": "preview"})
        self.assertEqual(r.status_code, 200)
        with mock.patch(BUSCAR, return_value=[]):
            r = self.client.post(self.url, {"numero_hoja": "ER0010017635", "action": "preview"})
        self.assertContains(r, "No se encontro la hoja")
