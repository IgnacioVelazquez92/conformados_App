"""Escaneo de un remito cuya hoja no esta importada: busqueda en el ERP + importacion automatica + recepcion fisica."""

import os
import unittest
import uuid
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from tracking.models import Empresa, EventoTrazabilidad, HojaRuta, Remito, UserProfile
from tracking.services.erp_client import ErpApiQueryError, ErpApiUnavailableError
from tracking.services.erp_queries import (
    HOJAS_POR_REMITO_SQL,
    HOJA_POR_NUMERO_SQL,
    buscar_hojas_por_remito,
    normalizar_clave_remito,
)
from tracking.services.import_erp import ErpImportError, build_parsed_from_erp_rows
from tracking.services.recepcion_erp import elegir_hoja, importar_remito_desde_erp, recibir_remito_desde_erp
from tracking.tests.test_import_erp import HOJA_OID, R1, R2, fila

BUSCAR_HOJAS = "tracking.services.recepcion_erp.buscar_hojas_por_remito"
BUSCAR_HOJA = "tracking.services.import_erp.buscar_hoja_por_numero"
URLOPEN = "tracking.services.erp_client.urllib.request.urlopen"
NUM = "00009-00028315"


def fila_remito(oid=HOJA_OID, numero="ER0010017635", estado=2, fecha="2026-12-01T16:44:23", remito_oid=R1, remito=NUM):
    return {
        "OidEntregaReparto": oid,
        "NumeroEntregaReparto": numero,
        "EstadoEntregaReparto": estado,
        "FechaEntregaReparto": fecha,
        "OidRemitoFiscal": remito_oid,
        "NumeroRemito": remito,
    }


class ConsultaPorRemitoTests(unittest.TestCase):
    def test_acepta_numero_y_oid(self):
        self.assertEqual(normalizar_clave_remito(numero=" 00009-00028315 "), ("rff.Numero", NUM))
        self.assertEqual(normalizar_clave_remito(oid=R1), ("rff.Oid", R1.upper()))

    def test_rechaza_inyeccion_y_formatos_invalidos(self):
        malos_numero = ["", "abc", "00009-00028315'; DROP TABLE x;--", "00009-00028315' OR '1'='1", "1-2", "00009 00028315", "00009-\n00028315", "00009-0002831512345"]
        for numero in malos_numero:
            with self.subTest(numero=numero), self.assertRaises(ErpApiQueryError):
                normalizar_clave_remito(numero=numero)
        for oid in ("xx", R1 + "'", "' OR 1=1 --", R1[:-1], R1 + "0"):
            with self.subTest(oid=oid), self.assertRaises(ErpApiQueryError):
                normalizar_clave_remito(oid=oid)

    def test_no_llama_a_la_api_con_valores_invalidos(self):
        with mock.patch.dict(os.environ, {"API_KEY_GRIBA": "k"}), mock.patch(URLOPEN) as urlopen:
            for kw in ({"numero": "1'--"}, {"oid": "1'--"}, {}):
                with self.assertRaises(ErpApiQueryError):
                    buscar_hojas_por_remito("pharma", **kw)
        urlopen.assert_not_called()

    def test_arma_sql_con_el_valor_validado(self):
        class Resp:
            def read(self_):
                return b'{"columnas": ["NumeroEntregaReparto"], "filas": [["ER1"]], "truncado": false}'

            def __enter__(self_):
                return self_

            def __exit__(self_, *a):
                return False

        with mock.patch.dict(os.environ, {"API_KEY_GRIBA": "k"}), mock.patch(URLOPEN, return_value=Resp()) as urlopen:
            self.assertEqual(buscar_hojas_por_remito("pharma", numero=NUM), [{"NumeroEntregaReparto": "ER1"}])
            sql = urlopen.call_args[0][0].data.decode()
        self.assertIn(f"rff.Numero = '{NUM}'", sql)
        self.assertIn("rff.GCRecord IS NULL", sql)
        self.assertIn("{condicion}", HOJAS_POR_REMITO_SQL)

    def test_query_de_hoja_trae_nota_de_venta_acotada(self):
        self.assertIn("CAST(nv.Numero AS nvarchar(50)) AS NotaVenta", HOJA_POR_NUMERO_SQL)


class ElegirHojaTests(SimpleTestCase):
    def test_sin_hojas(self):
        with self.assertRaisesMessage(ErpImportError, "no está asociado a ninguna hoja de ruta"):
            elegir_hoja([])

    def test_todas_anuladas(self):
        with self.assertRaisesMessage(ErpImportError, "anulada en el ERP"):
            elegir_hoja([fila_remito(estado=3)])

    def test_elige_la_mas_reciente_no_anulada_y_avisa(self):
        o2, o3 = str(uuid.uuid4()), str(uuid.uuid4())
        hoja, avisos = elegir_hoja(
            [
                fila_remito(oid=o3, numero="ER3", estado=3, fecha="2026-12-09T00:00:00"),
                fila_remito(oid=o2, numero="ER2", fecha="2026-12-05T00:00:00"),
                fila_remito(numero="ER1", fecha="2026-12-01T00:00:00"),
            ]
        )
        self.assertEqual(hoja["numero"], "ER2")
        self.assertEqual(len(avisos), 1)
        self.assertIn("ER1", avisos[0])


def crear_empresa(**extra):
    return Empresa.objects.create(code="t_pharma", name="Pharma Test", slug="pharma-test", erp_identifier="pharma", **extra)


def crear_usuario(username, rol, empresa):
    user = User.objects.create_user(username=username, password="x")
    UserProfile.objects.create(user=user, rol=rol, empresa_principal=empresa).empresas.set([empresa])
    return user


def hoja_erp_filas():
    return [fila(), fila(R2, "00009-00028316", NotaVenta="NV0010051671")]


class RecibirDesdeErpTests(TestCase):
    def setUp(self):
        cache.clear()
        self.empresa = crear_empresa()
        self.user = crear_usuario("deposito1", "deposito", self.empresa)

    def recibir(self, **kw):
        with mock.patch(BUSCAR_HOJAS, return_value=[fila_remito()]), mock.patch(BUSCAR_HOJA, return_value=hoja_erp_filas()):
            return recibir_remito_desde_erp(self.empresa, self.user, **(kw or {"numero": NUM}))

    def test_importa_la_hoja_y_marca_recibido_con_eventos(self):
        res = self.recibir()
        self.assertTrue(res.creada)
        self.assertFalse(res.hoja_existia)
        self.assertEqual(res.hoja.nro_entrega, "ER0010017635")
        self.assertEqual(res.hoja.estado, HojaRuta.Estado.ABIERTA)
        self.assertEqual(res.hoja.remitos.count(), 2)
        self.assertEqual(res.remito.numero, NUM)
        self.assertEqual(res.remito.recepcion_fisica_por, self.user)
        # solo ese remito queda recibido
        self.assertEqual(Remito.objects.filter(recepcion_fisica_at__isnull=False).count(), 1)
        importacion = EventoTrazabilidad.objects.filter(hoja_ruta=res.hoja, tipo="importacion", remito__isnull=True)
        self.assertEqual(importacion.count(), 1)
        self.assertIn("importacion automatica al escanear", importacion.first().detalle)
        self.assertIn("deposito1", importacion.first().detalle)
        self.assertEqual(EventoTrazabilidad.objects.filter(remito=res.remito, tipo="recepcion_fisica").count(), 1)

    def test_por_oid_de_remito(self):
        res = self.recibir(remito_uid=R1.upper())
        self.assertEqual(res.remito.remito_uid, R1)

    def test_hoja_abierta_existente_se_actualiza_sin_perder_recepciones(self):
        self.recibir()
        otro = Remito.objects.get(remito_uid=R2)
        otro.delete()  # el remito faltaba localmente
        res = self.recibir()
        self.assertTrue(res.hoja_existia)
        self.assertEqual(HojaRuta.objects.count(), 1)
        self.assertEqual(res.hoja.remitos.count(), 2)

    def test_hoja_cerrada_o_anulada_local_no_se_reimporta(self):
        hoja = self.recibir().hoja
        Remito.objects.filter(hoja_ruta=hoja).delete()
        for estado, texto in ((HojaRuta.Estado.CERRADA, "cerrada"), (HojaRuta.Estado.ANULADA, "anulada")):
            HojaRuta.objects.filter(pk=hoja.pk).update(estado=estado)
            with self.subTest(estado=estado), mock.patch(BUSCAR_HOJAS, return_value=[fila_remito()]), mock.patch(BUSCAR_HOJA) as buscar:
                with self.assertRaisesMessage(ErpImportError, texto):
                    recibir_remito_desde_erp(self.empresa, self.user, numero=NUM)
                buscar.assert_not_called()
            hoja.refresh_from_db()
            self.assertEqual(hoja.estado, estado)  # no se reabrio
            self.assertEqual(hoja.remitos.count(), 0)

    def test_hoja_anulada_en_erp_no_importa(self):
        with mock.patch(BUSCAR_HOJAS, return_value=[fila_remito(estado=3)]), mock.patch(BUSCAR_HOJA) as buscar:
            with self.assertRaisesMessage(ErpImportError, "anulada en el ERP"):
                recibir_remito_desde_erp(self.empresa, self.user, numero=NUM)
        buscar.assert_not_called()
        self.assertEqual(HojaRuta.objects.count(), 0)

    def test_remito_sin_hoja_en_erp(self):
        with mock.patch(BUSCAR_HOJAS, return_value=[]):
            with self.assertRaisesMessage(ErpImportError, "no está asociado a ninguna hoja de ruta en el ERP"):
                recibir_remito_desde_erp(self.empresa, self.user, numero=NUM)

    def test_empresa_sin_tenant_no_consulta(self):
        self.empresa.erp_identifier = ""
        with mock.patch(BUSCAR_HOJAS) as buscar:
            with self.assertRaisesMessage(ErpImportError, "identificador del ERP"):
                recibir_remito_desde_erp(self.empresa, self.user, numero=NUM)
        buscar.assert_not_called()

    def test_error_al_marcar_no_deja_la_hoja_a_medias(self):
        with mock.patch(BUSCAR_HOJAS, return_value=[fila_remito()]), mock.patch(BUSCAR_HOJA, return_value=hoja_erp_filas()):
            with mock.patch("tracking.services.recepcion_erp.marcar_recepcion_fisica", side_effect=RuntimeError("boom")):
                with self.assertRaises(RuntimeError):
                    recibir_remito_desde_erp(self.empresa, self.user, numero=NUM)
        self.assertEqual(HojaRuta.objects.count(), 0)
        self.assertEqual(Remito.objects.count(), 0)
        self.assertEqual(EventoTrazabilidad.objects.count(), 0)

    def test_el_remito_debe_figurar_en_la_hoja_del_erp(self):
        with mock.patch(BUSCAR_HOJAS, return_value=[fila_remito(remito="00009-00099999")]), mock.patch(BUSCAR_HOJA, return_value=hoja_erp_filas()):
            with self.assertRaisesMessage(ErpImportError, "no figura en la hoja"):
                recibir_remito_desde_erp(self.empresa, self.user, numero="00009-00099999")
        self.assertEqual(HojaRuta.objects.count(), 0)


class RecepcionVistaErpTests(TestCase):
    """Escaneo desde la bandeja (/panel/control/escanear/): importa la hoja SIN marcar nada y filtra al remito."""

    def setUp(self):
        cache.clear()
        self.empresa = crear_empresa()
        self.user = crear_usuario("deposito1", "deposito", self.empresa)
        self.client.force_login(self.user)

    def post(self, codigo=NUM, hojas=None, hoja_filas=None):
        with mock.patch(BUSCAR_HOJAS, return_value=[fila_remito()] if hojas is None else hojas) as m1, mock.patch(
            BUSCAR_HOJA, return_value=hoja_erp_filas() if hoja_filas is None else hoja_filas
        ):
            return self.client.post("/panel/control/escanear/", {"codigo": codigo}, follow=True), m1

    def test_escaneo_importa_hoja_completa_sin_marcar_ningun_remito(self):
        resp, _ = self.post("0000900028315")
        self.assertContains(resp, "Se importó la hoja ER0010017635 completa desde el ERP")
        self.assertGreaterEqual(Remito.objects.count(), 1)
        self.assertFalse(Remito.objects.filter(recepcion_fisica_at__isnull=False).exists())
        self.assertFalse(EventoTrazabilidad.objects.filter(tipo="recepcion_fisica").exists())
        remito = Remito.objects.get(remito_uid=R1)
        self.assertEqual(resp.context["escaneo"]["remito"].pk, remito.pk)  # la bandeja queda filtrada a ese remito
        self.assertEqual(resp.context["total"], 1)
        self.assertContains(resp, "Fecha posible de entrega")

    def test_escaneo_por_qr(self):
        resp, m = self.post(R1.upper())
        self.assertEqual(m.call_args.kwargs["oid"], R1.lower())
        self.assertEqual(resp.context["escaneo"]["remito"].remito_uid, R1)

    def test_si_ya_esta_cargado_no_consulta_el_erp(self):
        self.post()
        resp, m = self.post()
        m.assert_not_called()
        self.assertEqual(resp.context["escaneo"]["remito"].remito_uid, R1)

    def test_errores_del_erp_son_amigables(self):
        with mock.patch(BUSCAR_HOJAS, side_effect=ErpApiUnavailableError("x")):
            resp = self.client.post("/panel/control/escanear/", {"codigo": NUM}, follow=True)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "El ERP no esta disponible")
        self.assertEqual(HojaRuta.objects.count(), 0)

    def test_sin_hoja_en_erp_y_retiros(self):
        resp, _ = self.post(hojas=[])
        self.assertContains(resp, "no está asociado a ninguna hoja de ruta en el ERP")

    def test_cerrada_pide_consultar_con_un_jefe(self):
        self.post()
        Remito.objects.all().delete()
        HojaRuta.objects.update(estado=HojaRuta.Estado.CERRADA)
        resp, _ = self.post()
        self.assertContains(resp, "Consultá con un jefe")
        self.assertEqual(HojaRuta.objects.get().estado, HojaRuta.Estado.CERRADA)

    def test_entradas_peligrosas_no_llegan_al_erp(self):
        with mock.patch(BUSCAR_HOJAS) as m, mock.patch(URLOPEN) as urlopen:
            for codigo in ("1'; DROP TABLE x;--", "' OR 1=1 --", "00009-00028315' OR '1'='1"):
                resp = self.client.post("/panel/control/escanear/", {"codigo": codigo}, follow=True)
                self.assertEqual(resp.status_code, 200)
        m.assert_not_called()
        urlopen.assert_not_called()

    @override_settings(ERP_LOOKUP_RATE_LIMIT_COUNT=2, ERP_LOOKUP_RATE_LIMIT_WINDOW_SECONDS=60)
    def test_limite_de_frecuencia_por_usuario(self):
        with mock.patch(BUSCAR_HOJAS, return_value=[]) as m:
            for _ in range(3):
                resp = self.client.post("/panel/control/escanear/", {"codigo": NUM}, follow=True)
        self.assertEqual(m.call_count, 2)
        self.assertContains(resp, "Demasiadas busquedas")

    def test_importar_remito_no_marca_pero_recibir_si(self):
        with mock.patch(BUSCAR_HOJAS, return_value=[fila_remito()]), mock.patch(BUSCAR_HOJA, return_value=hoja_erp_filas()):
            res = importar_remito_desde_erp(self.empresa, self.user, numero=NUM)
        self.assertFalse(res.creada)
        self.assertIsNone(Remito.objects.get(pk=res.remito.pk).recepcion_fisica_at)
