"""Equipo de trabajo de la nota de venta (ERP): query, importacion, completar, filtro de la bandeja y Excel."""

import io
from unittest import mock

from django.test import TestCase
from openpyxl import load_workbook

from tracking.models import Remito
from tracking.services.control_conformados import FISICO_TODOS, FiltrosControl, equipos_de_empresa, remitos_de_control
from tracking.services.control_export import HEADERS
from tracking.services.erp_queries import HOJA_POR_NUMERO_SQL
from tracking.services.import_erp import build_parsed_from_erp_rows
from tracking.services.import_pdf import RemitoData, _import_parsed_hoja
from tracking.tests.test_completar_erp import BUSCAR_SERVICIO, crear_hoja, crear_remito as crear_remito_erp, erp_filas
from tracking.tests.test_torre_export import HOY, crear_empresa, crear_hoja as crear_hoja_ctl, crear_remito, crear_usuario
from tracking.tests.test_import_erp import R1, R2, fila


class QueryEquipoTests(TestCase):
    def test_query_trae_equipo_y_join(self):
        self.assertIn("eq.Nombre               AS EquipoTrabajo", HOJA_POR_NUMERO_SQL)
        self.assertIn("LEFT JOIN EquipoTrabajo eq     ON eq.Oid  = nv.Equipo", HOJA_POR_NUMERO_SQL)
        self.assertIn("AS NotaVenta,\n", HOJA_POR_NUMERO_SQL)

    def test_buscar_por_oid_sigue_reemplazando_el_where(self):
        from tracking.services import erp_queries

        with mock.patch.object(erp_queries, "ejecutar_sql") as m:
            m.return_value.as_dicts.return_value = []
            erp_queries.buscar_hoja_por_oid("pharma", "66D4FF99-0081-4D15-B04D-37B51C26DBAE")
        sql = m.call_args[0][1]
        self.assertIn("er.Oid = '66d4ff99-0081-4d15-b04d-37b51c26dbae'", sql)
        self.assertNotIn("{numero}", sql)
        self.assertIn("EquipoTrabajo eq", sql)


class ImportEquipoTests(TestCase):
    def setUp(self):
        self.empresa = crear_empresa(erp_identifier="pharma")

    def test_erp_trae_equipo(self):
        parsed = build_parsed_from_erp_rows([fila(EquipoTrabajo="Equipo Norte"), fila("22222222-2222-4222-8222-222222222222", "00009-00028316")])
        self.assertEqual([r.equipo_trabajo for r in parsed["remitos"]], ["Equipo Norte", ""])

    def test_pdf_o_csv_no_pisan_con_vacio(self):
        parsed = build_parsed_from_erp_rows([fila(EquipoTrabajo="Equipo Norte")])
        hoja = _import_parsed_hoja(parsed, None, self.empresa)
        self.assertEqual(Remito.objects.get(hoja_ruta=hoja).equipo_trabajo, "Equipo Norte")
        parsed["remitos"] = [RemitoData(remito_uid=parsed["remitos"][0].remito_uid, numero="00009-00028315", cliente="C", direccion="D")]
        _import_parsed_hoja(parsed, None, self.empresa)
        self.assertEqual(Remito.objects.get(hoja_ruta=hoja).equipo_trabajo, "Equipo Norte")
        parsed["remitos"][0].equipo_trabajo = "Equipo Sur"
        _import_parsed_hoja(parsed, None, self.empresa)
        self.assertEqual(Remito.objects.get(hoja_ruta=hoja).equipo_trabajo, "Equipo Sur")


class CompletarEquipoTests(TestCase):
    def setUp(self):
        from tracking.models import Empresa

        self.empresa = Empresa.objects.create(code="alfa", name="Alfa", slug="alfa", erp_identifier="alfa")
        self.hoja = crear_hoja(self.empresa, sucursal="TUCUMAN", deposito="Centro")
        # nota de venta ya cargada: solo falta el equipo -> la hoja igual se procesa
        self.r1 = crear_remito_erp(self.hoja, R1, "00009-00028315", nota_venta="NV001")
        self.r2 = crear_remito_erp(self.hoja, R2, "00009-00028316", nota_venta="NV002", equipo_trabajo="MANUAL")

    def _correr(self):
        from io import StringIO

        from django.core.management import call_command

        with mock.patch(BUSCAR_SERVICIO, return_value=erp_filas(EquipoTrabajo="Equipo Norte")):
            call_command("completar_datos_erp", "--pausa", "0", stdout=StringIO())

    def test_completa_solo_si_esta_vacio(self):
        self._correr()
        self.assertEqual(Remito.objects.get(pk=self.r1.pk).equipo_trabajo, "Equipo Norte")
        self.assertEqual(Remito.objects.get(pk=self.r2.pk).equipo_trabajo, "MANUAL")


class BandejaEquipoTests(TestCase):
    def setUp(self):
        self.empresa = crear_empresa()
        self.otra = crear_empresa("beta")
        hoja = crear_hoja_ctl(self.empresa, "ER-E1", HOY)
        self.a = crear_remito(hoja, "00009-00000001", equipo_trabajo="Equipo Norte")
        self.b = crear_remito(hoja, "00009-00000002", equipo_trabajo="Equipo Sur")
        self.c = crear_remito(hoja, "00009-00000003")
        hoja_otra = crear_hoja_ctl(self.otra, "ER-E2", HOY)
        crear_remito(hoja_otra, "00009-00000004", equipo_trabajo="Equipo Ajeno")
        self.client.force_login(crear_usuario("jefe1", "jefe", self.empresa))

    def test_opciones_distintas_y_de_la_empresa(self):
        self.assertEqual(equipos_de_empresa(self.empresa), ["Equipo Norte", "Equipo Sur"])

    def test_filtro_servicio(self):
        qs = remitos_de_control(self.empresa, FiltrosControl(fisico=FISICO_TODOS, equipo="Equipo Norte"))
        self.assertEqual([r.pk for r in qs], [self.a.pk])

    def test_bandeja_filtra_y_muestra_equipo(self):
        resp = self.client.get("/panel/control/", {"fisico": "todos", "equipo": "Equipo Sur"})
        self.assertEqual([f["remito"].pk for f in resp.context["filas"]], [self.b.pk])
        self.assertEqual(resp.context["equipos"], ["Equipo Norte", "Equipo Sur"])
        self.assertContains(resp, 'name="equipo"')
        self.assertContains(resp, "Equipo: Equipo Sur")
        self.assertEqual(self.client.get("/panel/control/", {"fisico": "todos"}).context["total"], 3)

    def test_equipo_inexistente_no_rompe(self):
        resp = self.client.get("/panel/control/", {"fisico": "todos", "equipo": "NOEXISTE"})
        self.assertEqual((resp.status_code, resp.context["total"]), (200, 0))

    def test_excel_ultima_columna_y_filtro(self):
        resp = self.client.get("/panel/control/exportar/", {"fisico": "todos", "equipo": "Equipo Norte"})
        filas = list(load_workbook(io.BytesIO(resp.content)).active.iter_rows(min_row=5, values_only=True))
        self.assertEqual(HEADERS[-1], "Equipo de trabajo")
        self.assertEqual(filas[0][-1], "Equipo de trabajo")
        self.assertEqual(len(filas), 2)
        self.assertEqual(filas[1][-1], "Equipo Norte")
