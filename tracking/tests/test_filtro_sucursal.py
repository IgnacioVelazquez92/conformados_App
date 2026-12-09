"""Filtro de sucursal en hojas del panel, dashboard, evidencias, auditoria de remitos y exportacion Excel."""

import io
import uuid
from datetime import date

from django.core.files.base import ContentFile
from django.test import TestCase
from openpyxl import load_workbook

from tracking.models import Empresa, Evidencia, HojaRuta
from tracking.tests.test_control_conformados import crear_remito, crear_usuario


def hoja(empresa, n, sucursal):
    return HojaRuta.objects.create(
        empresa=empresa, oid=uuid.uuid4(), nro_entrega=f"ER00100180{n:02d}", fecha=date(2026, 12, 5), sucursal=sucursal
    )


class FiltroSucursalTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(code="alfa", name="Alfa", slug="alfa", erp_identifier="alfa")
        self.tuc = hoja(self.empresa, 1, "TUCUMAN")
        self.cba = hoja(self.empresa, 2, "CORDOBA")
        self.sin = hoja(self.empresa, 3, "")
        self.r_tuc = crear_remito(self.tuc, "00001-00000001")
        self.r_cba = crear_remito(self.cba, "00001-00000002")
        for remito in (self.r_tuc, self.r_cba):
            ev = Evidencia(hoja_ruta=remito.hoja_ruta, empresa=self.empresa, remito=remito, canal=Evidencia.Canal.LOGISTICA)
            ev.archivo.save("x.jpg", ContentFile(b"x"), save=False)
            ev.save()
        self.jefe = crear_usuario("jefe", "jefe", self.empresa)
        self.client.force_login(self.jefe)

    def test_panel_home_filtra_y_ofrece_opciones(self):
        resp = self.client.get("/panel/", {"sucursal": "TUCUMAN"})
        self.assertEqual([h.nro_entrega for h in resp.context["hojas"]], [self.tuc.nro_entrega])
        self.assertEqual(resp.context["sucursales"], ["CORDOBA", "TUCUMAN"])
        self.assertContains(resp, 'name="sucursal"')

    def test_panel_home_sin_filtro_lista_todas(self):
        self.assertEqual(self.client.get("/panel/").context["total_hojas"], 3)

    def test_dashboard_filtra_metricas(self):
        resp = self.client.get("/dashboard/", {"sucursal": "CORDOBA", "desde": "2020-01-01", "hasta": "2030-01-01"})
        self.assertEqual(resp.context["kpis"]["hojas_cargadas_periodo"], 1)
        self.assertEqual(resp.context["kpis"]["remitos_total_periodo"], 1)
        self.assertEqual(resp.context["sucursal"], "CORDOBA")

    def test_evidencias_filtra(self):
        resp = self.client.get("/panel/evidencias/", {"sucursal": "TUCUMAN"})
        self.assertEqual([e.remito_id for e in resp.context["evidencias"]], [self.r_tuc.pk])
        self.assertEqual(len(self.client.get("/panel/evidencias/").context["evidencias"]), 2)

    def test_auditoria_remitos_filtra(self):
        resp = self.client.get("/panel/auditoria/remitos/", {"sucursal": "CORDOBA"})
        self.assertEqual([r.pk for r in resp.context["remitos"]], [self.r_cba.pk])

    def test_exportar_excel_respeta_sucursal(self):
        resp = self.client.get("/panel/exportar/excel/", {"sucursal": "TUCUMAN"})
        filas = list(load_workbook(io.BytesIO(resp.content)).active.iter_rows(values_only=True))
        texto = " ".join(str(c) for fila in filas[1:] for c in fila if c)
        self.assertIn(self.tuc.nro_entrega, texto)
        self.assertNotIn(self.cba.nro_entrega, texto)

    def test_sucursal_inexistente_no_rompe(self):
        for url in ("/panel/", "/dashboard/", "/panel/evidencias/", "/panel/auditoria/remitos/"):
            self.assertEqual(self.client.get(url, {"sucursal": "NOEXISTE"}).status_code, 200)
