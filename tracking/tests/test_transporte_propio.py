"""Regla: chofer y vehiculo (flete) solo se muestran/exportan/agrupan/buscan si el transporte es PROPIO.

Es una regla de presentacion: los datos guardados en la hoja no se tocan (con terceros o tipo indeterminado
la hoja conserva chofer y flete; simplemente no se usan en el modulo de control).
"""

from datetime import date, timedelta
from io import BytesIO

from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase
from openpyxl import load_workbook

from tracking.models import HojaRuta
from tracking.services.control_conformados import (
    FISICO_TODOS,
    FiltrosControl,
    armar_fila,
    chofer_vehiculo_para_mostrar,
    remitos_de_control,
)
from tracking.services.control_export import exportar_remitos_excel
from tracking.services.torre_control import calcular_torre
from tracking.tests.test_torre_export import crear_empresa, crear_hoja, crear_remito, crear_usuario

HOY = date(2026, 12, 10)


class ReglaPuraTests(SimpleTestCase):
    def test_solo_propio_devuelve_datos(self):
        self.assertEqual(chofer_vehiculo_para_mostrar("Transporte Propio", " PEREZ ", "CAMION 1"), {"chofer": "PEREZ", "flete": "CAMION 1"})
        self.assertEqual(chofer_vehiculo_para_mostrar("propio", None, None), {"chofer": "", "flete": ""})
        for tipo in ("Transporte de Terceros", "Tercero", "", None, "Otro", "propio y tercero"):
            self.assertEqual(chofer_vehiculo_para_mostrar(tipo, "GOMEZ", "KANGOO"), {"chofer": "", "flete": ""}, tipo)


class TransportePropioBase(TestCase):
    def setUp(self):
        self.empresa = crear_empresa()
        self.propia = crear_hoja(self.empresa, "ER-P", HOY - timedelta(days=3), transporte_tipo="Transporte Propio", chofer="PEREZ JUAN", flete="CAMION 1")
        self.tercera = crear_hoja(
            self.empresa, "ER-T", HOY - timedelta(days=3), transporte_tipo="Transporte de Terceros", transporte="TRANSPORTE DE EJEMPLO S.R.L.",
            chofer="GOMEZ ROBERTO", flete="DUCATO AA456BB",
        )
        self.indeterminada = crear_hoja(self.empresa, "ER-I", HOY - timedelta(days=3), transporte_tipo="", chofer="LOPEZ MARIA", flete="KANGOO")
        self.r_propio = crear_remito(self.propia, "00009-00000001")
        self.r_tercero = crear_remito(self.tercera, "00009-00000002")
        self.r_indet = crear_remito(self.indeterminada, "00009-00000003")

    def fila(self, remito):
        return armar_fila(remitos_de_control(self.empresa, FiltrosControl(fisico=FISICO_TODOS, q=remito.numero), hoy=HOY).get(), self.empresa, HOY)


class BandejaTests(TransportePropioBase):
    def test_fila_propio_muestra_y_resto_oculta(self):
        propio = self.fila(self.r_propio)
        self.assertEqual((propio["chofer"], propio["flete"]), ("PEREZ JUAN", "CAMION 1"))
        for remito in (self.r_tercero, self.r_indet):
            fila = self.fila(remito)
            self.assertEqual((fila["chofer"], fila["flete"]), ("", ""))

    def test_pantalla(self):
        self.client.force_login(crear_usuario("jefe1", "jefe", self.empresa))
        resp = self.client.get("/panel/control/", {"fisico": "todos"})
        self.assertContains(resp, "PEREZ JUAN")
        self.assertContains(resp, "CAMION 1")
        self.assertContains(resp, "TRANSPORTE DE EJEMPLO S.R.L.")  # se mantiene la empresa del tercero
        for oculto in ("GOMEZ ROBERTO", "DUCATO AA456BB", "LOPEZ MARIA", "KANGOO"):
            self.assertNotContains(resp, oculto)

    def test_busqueda_libre_solo_coincide_con_chofer_propio(self):
        def buscar(texto):
            return list(remitos_de_control(self.empresa, FiltrosControl(fisico=FISICO_TODOS, q=texto), hoy=HOY).values_list("numero", flat=True))

        self.assertEqual(buscar("PEREZ"), ["00009-00000001"])
        self.assertEqual(buscar("GOMEZ"), [])  # chofer de tercero: no se busca
        self.assertEqual(buscar("LOPEZ"), [])  # tipo indeterminado: no se busca
        self.assertEqual(buscar("00009-00000002"), ["00009-00000002"])  # el resto de campos sigue funcionando

    def test_datos_guardados_intactos(self):
        self.tercera.refresh_from_db()
        self.assertEqual((self.tercera.chofer, self.tercera.flete), ("GOMEZ ROBERTO", "DUCATO AA456BB"))


class ExportacionTests(TransportePropioBase):
    def test_excel(self):
        qs = remitos_de_control(self.empresa, FiltrosControl(fisico=FISICO_TODOS), hoy=HOY)
        ws = load_workbook(BytesIO(exportar_remitos_excel(qs, self.empresa, hoy=HOY, titulo="T", filtros_texto="x"))).active
        filas = {row[1].value: [c.value for c in row] for row in ws.iter_rows(min_row=6)}
        # columnas: 6 tipo, 7 empresa, 8 chofer, 9 vehiculo
        self.assertEqual(filas["00009-00000001"][6:10], ["Propio", None, "PEREZ JUAN", "CAMION 1"])
        self.assertEqual(filas["00009-00000002"][6:10], ["Tercero", "TRANSPORTE DE EJEMPLO S.R.L.", None, None])
        self.assertEqual(filas["00009-00000003"][8:10], [None, None])


class TorreTests(TransportePropioBase):
    def test_terceros_por_empresa_y_propio_por_chofer(self):
        # Mas hojas: otro chofer del mismo tercero, otro tercero y otro chofer propio.
        crear_remito(crear_hoja(self.empresa, "ER-T2", HOY - timedelta(days=3), transporte_tipo="Transporte de Terceros", transporte="TRANSPORTE DE EJEMPLO S.R.L.", chofer="OTRO CHOFER", flete="OTRA PATENTE"), "00009-00000004")
        crear_remito(crear_hoja(self.empresa, "ER-T3", HOY - timedelta(days=3), transporte_tipo="Transporte de Terceros", transporte="LOGISTICA BETA", chofer="X", flete="Y"), "00009-00000005")
        crear_remito(crear_hoja(self.empresa, "ER-P2", HOY - timedelta(days=3), transporte_tipo="Transporte Propio", chofer="RAMIREZ", flete="IVECO"), "00009-00000006")
        torre = calcular_torre(self.empresa, FiltrosControl(fisico=FISICO_TODOS, desde=None, hasta=None), HOY)
        filas = {(f["etiqueta"], f["transporte"], f["chofer"], f["flete"]): f["total"] for f in torre["por_transporte"]}
        self.assertEqual(
            filas,
            {
                ("Terceros", "TRANSPORTE DE EJEMPLO S.R.L.", "-", "-"): 2,  # dos hojas/choferes distintos, una sola fila
                ("Terceros", "LOGISTICA BETA", "-", "-"): 1,
                ("Propio", "-", "PEREZ JUAN", "CAMION 1"): 1,
                ("Propio", "-", "RAMIREZ", "IVECO"): 1,
                ("Sin dato", "-", "-", "-"): 1,
            },
        )

    def test_pantalla_no_muestra_choferes_de_terceros(self):
        self.client.force_login(crear_usuario("jefe1", "jefe", self.empresa))
        resp = self.client.get("/panel/control/torre/", {"desde": "", "hasta": ""})
        self.assertContains(resp, "PEREZ JUAN")
        self.assertContains(resp, "TRANSPORTE DE EJEMPLO S.R.L.")
        for oculto in ("GOMEZ ROBERTO", "DUCATO AA456BB", "LOPEZ MARIA", "KANGOO"):
            self.assertNotContains(resp, oculto)
        # Con LANGUAGE_CODE es-ar los anchos de las barras no deben llevar coma decimal.
        self.assertNotRegex(resp.content.decode(), r"width: \d+,\d")


class PreviewTests(SimpleTestCase):
    def render(self, tipo):
        preview = {
            "oid": "X", "nro_entrega": "ER1", "fecha": HOY, "chofer": "GOMEZ ROBERTO", "flete": "DUCATO", "acompanante": "SUAREZ LUIS",
            "transporte": "ACME SRL", "transporte_tipo": tipo, "remitos": [],
        }
        return render_to_string("tracking/_hoja_preview.html", {"preview": preview})

    def test_solo_propio_muestra_chofer_y_flete(self):
        html = self.render("Transporte Propio")
        for visible in ("GOMEZ ROBERTO", "DUCATO", "SUAREZ LUIS"):
            self.assertIn(visible, html)
        for tipo in ("Transporte de Terceros", "", "Otro"):
            html = self.render(tipo)
            for oculto in ("GOMEZ ROBERTO", "DUCATO", "SUAREZ LUIS"):
                self.assertNotIn(oculto, html, tipo)
            self.assertIn("ACME SRL", html)
