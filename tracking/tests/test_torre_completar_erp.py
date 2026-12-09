"""Torre de control: boton web "Completar datos del ERP" (por lotes, con permiso y ERP mockeado) y agrupado por sucursal."""

import uuid
from datetime import date
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from tracking.models import Empresa, HojaRuta, Remito
from tracking.services.erp_client import ErpApiUnavailableError
from tracking.services.torre_control import _agrupar_sucursales
from tracking.tests.test_control_conformados import crear_usuario
from tracking.tests.test_import_erp import R1, fila

BUSCAR = "tracking.services.completar_erp.buscar_hoja_por_numero"
URL = "panel-control-torre-completar-erp"


def hoja(empresa, n, **extra):
    return HojaRuta.objects.create(empresa=empresa, oid=uuid.uuid4(), nro_entrega=f"ER00100176{n:02d}", fecha=date(2026, 12, 5), **extra)


def filas_erp():
    return [fila(R1, "00009-00028315", Sucursal="TUCUMAN", Deposito="Centro", NotaVenta="NV1")]


class CompletarErpWebTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(code="alfa", name="Alfa", slug="alfa", erp_identifier="alfa")
        self.hojas = [hoja(self.empresa, n) for n in range(3)]
        self.jefe = crear_usuario("jefe", "jefe", self.empresa)
        self.deposito = crear_usuario("deposito", "deposito", self.empresa)

    def post(self, user):
        self.client.force_login(user)
        return self.client.post(reverse(URL), follow=True)

    def textos(self, resp):
        return [m.message for m in resp.context["messages"]]

    def test_sin_permiso_no_ejecuta(self):
        with mock.patch(BUSCAR, return_value=filas_erp()) as buscar:
            resp = self.post(self.deposito)
        buscar.assert_not_called()
        self.assertTrue(any("permisos" in t for t in self.textos(resp)))

    def test_solo_post(self):
        self.client.force_login(self.jefe)
        self.assertEqual(self.client.get(reverse(URL)).status_code, 405)

    def test_completa_lote_y_avisa(self):
        with mock.patch(BUSCAR, return_value=filas_erp()):
            resp = self.post(self.jefe)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(any("Se revisaron 3 hojas" in t for t in self.textos(resp)))
        for h in self.hojas:
            h.refresh_from_db()
            self.assertEqual((h.sucursal, h.deposito), ("TUCUMAN", "Centro"))

    def test_lote_limitado_y_cursor_avanza_sin_repetir(self):
        # Hojas que el ERP tampoco tiene completas no deben trabar el avance de los lotes.
        sin_dato = [fila(R1, "00009-00028315")]
        with mock.patch("tracking.views_control.LOTE_COMPLETAR_ERP", 2), mock.patch(BUSCAR, return_value=sin_dato) as buscar:
            r1 = self.post(self.jefe)
            self.assertEqual(buscar.call_count, 2)
            self.assertTrue(any("Faltan revisar 1" in t for t in self.textos(r1)))
            r2 = self.post(self.jefe)
            self.assertEqual(buscar.call_count, 3)  # solo la hoja que faltaba
            self.assertTrue(any("Recorrido terminado" in t for t in self.textos(r2)))

    def test_erp_no_disponible_mensaje_claro_sin_500(self):
        from tracking.services.import_erp import ErpImportError

        error = ErpImportError("sin conexion")
        error.__cause__ = ErpApiUnavailableError("caido")
        with mock.patch("tracking.services.completar_erp.consultar_erp", side_effect=error):
            resp = self.post(self.jefe)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(any("ERP no está disponible" in t for t in self.textos(resp)))

    def test_torre_muestra_boton_solo_con_permiso_y_pendientes(self):
        self.client.force_login(self.jefe)
        resp = self.client.get(reverse("panel-control-torre"))
        self.assertContains(resp, "Completar datos del ERP")
        self.assertEqual(resp.context["pendientes_erp"], 3)
        self.client.force_login(self.deposito)
        self.assertEqual(self.client.get(reverse("panel-control-torre")).status_code, 302)  # sin permiso de Torre


class AgruparSucursalesTests(TestCase):
    def test_agrupa_totales_y_deja_sin_dato_al_final(self):
        def f(s, d, total, rec, val, alert, dem):
            return {"sucursal": s, "deposito": d, "total": total, "recibidos": rec, "validados": val, "alertas": alert, "demora": dem}

        grupos = _agrupar_sucursales([
            f("Sin dato", "Sin dato", 5, 0, 0, 1, None),
            f("TUCUMAN", "A", 10, 5, 2, 1, 2.0),
            f("TUCUMAN", "B", 10, 10, 4, 0, 4.0),
        ])
        self.assertEqual([g["sucursal"] for g in grupos], ["TUCUMAN", "Sin dato"])
        tuc = grupos[0]
        self.assertEqual((tuc["total"], tuc["recibidos"], tuc["pct_fisico"], tuc["pct_digital"], tuc["demora"]), (20, 15, 75.0, 30.0, 3.0))
        self.assertEqual(len(tuc["depositos"]), 2)
        self.assertTrue(grupos[1]["sin_dato"])
