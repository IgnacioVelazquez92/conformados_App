"""Comando `completar_datos_erp`: completa sucursal, deposito y nota de venta vacios desde el ERP (con mocks)."""

import uuid
from datetime import date
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from tracking.models import Empresa, EventoTrazabilidad, HojaRuta, Remito
from tracking.services.erp_client import ErpApiUnavailableError
from tracking.tests.test_import_erp import HOJA_OID, R1, R2, fila

BUSCAR = "tracking.services.import_erp.buscar_hoja_por_numero"
# El servicio importa buscar_hoja_por_numero en su propio modulo pero llama via consultar_erp(funcion=...)
BUSCAR_SERVICIO = "tracking.services.completar_erp.buscar_hoja_por_numero"


def erp_filas(**extra):
    return [
        fila(R1, "00009-00028315", Sucursal="TUCUMAN", Deposito="Centro de Distribucion", NotaVenta="NV001", **extra),
        fila(R2, "00009-00028316", Sucursal="TUCUMAN", Deposito="Centro de Distribucion", NotaVenta="NV002", **extra),
    ]


def crear_hoja(empresa, nro="ER0010017635", estado=HojaRuta.Estado.ABIERTA, **extra):
    return HojaRuta.objects.create(empresa=empresa, oid=uuid.uuid4(), nro_entrega=nro, fecha=date(2026, 12, 5), estado=estado, **extra)


def crear_remito(hoja, uid, numero, **extra):
    return Remito.objects.create(hoja_ruta=hoja, empresa=hoja.empresa, remito_uid=uid, numero=numero, cliente="C", direccion="D", **extra)


def correr(*args, filas=None, side_effect=None, **kw):
    out = StringIO()
    with mock.patch(BUSCAR_SERVICIO, side_effect=side_effect, return_value=filas if filas is not None else erp_filas()) as m:
        call_command("completar_datos_erp", "--pausa", "0", *args, stdout=out, **kw)
    return out.getvalue(), m


class CompletarErpTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(code="alfa", name="Alfa", slug="alfa", erp_identifier="alfa")
        self.hoja = crear_hoja(self.empresa)
        self.r1 = crear_remito(self.hoja, R1, "00009-00028315")
        self.r2 = crear_remito(self.hoja, R2.upper(), "00009-00028316")

    def test_completa_vacios_y_audita(self):
        salida, _ = correr()
        self.hoja.refresh_from_db()
        self.assertEqual((self.hoja.sucursal, self.hoja.deposito), ("TUCUMAN", "Centro de Distribucion"))
        self.assertEqual(Remito.objects.get(pk=self.r1.pk).nota_venta, "NV001")
        self.assertEqual(Remito.objects.get(pk=self.r2.pk).nota_venta, "NV002")  # emparejado sin importar mayusculas
        evento = EventoTrazabilidad.objects.get(hoja_ruta=self.hoja, tipo=EventoTrazabilidad.Tipo.IMPORTACION)
        self.assertEqual(evento.detalle, "Datos completados desde el ERP (comando): sucursal, depósito, 2 notas de venta")
        self.assertIn("Hojas actualizadas: 1", salida)

    def test_no_pisa_valores_existentes(self):
        HojaRuta.objects.filter(pk=self.hoja.pk).update(sucursal="CORDOBA")
        Remito.objects.filter(pk=self.r1.pk).update(nota_venta="MANUAL")
        correr()
        self.hoja.refresh_from_db()
        self.assertEqual((self.hoja.sucursal, self.hoja.deposito), ("CORDOBA", "Centro de Distribucion"))
        self.assertEqual(Remito.objects.get(pk=self.r1.pk).nota_venta, "MANUAL")
        self.assertEqual(Remito.objects.get(pk=self.r2.pk).nota_venta, "NV002")

    def test_hoja_cerrada_conserva_estado_y_no_crea_remitos(self):
        HojaRuta.objects.filter(pk=self.hoja.pk).update(estado=HojaRuta.Estado.CERRADA)
        correr(filas=erp_filas() + [fila("33333333-3333-4333-8333-333333333333", "00009-00099999", NotaVenta="NV9", Sucursal="X", Deposito="Y")])
        self.hoja.refresh_from_db()
        self.assertEqual(self.hoja.estado, HojaRuta.Estado.CERRADA)
        self.assertEqual(self.hoja.remitos.count(), 2)

    def test_empareja_por_numero_si_el_uid_no_coincide(self):
        Remito.objects.filter(pk=self.r1.pk).update(remito_uid="pdf-uid-viejo")
        correr()
        self.assertEqual(Remito.objects.get(pk=self.r1.pk).nota_venta, "NV001")

    def test_dry_run_no_escribe(self):
        salida, _ = correr("--dry-run")
        self.hoja.refresh_from_db()
        self.assertEqual((self.hoja.sucursal, self.hoja.deposito), ("", ""))
        self.assertEqual(Remito.objects.get(pk=self.r1.pk).nota_venta, "")
        self.assertFalse(EventoTrazabilidad.objects.exists())
        self.assertIn("DRY-RUN", salida)
        self.assertIn("Hojas que se actualizarian: 1", salida)

    def test_hoja_inexistente_en_erp(self):
        salida, _ = correr(filas=[])
        self.assertIn("No encontradas en el ERP: 1", salida)
        self.assertIn("ER0010017635", salida)
        self.assertFalse(EventoTrazabilidad.objects.exists())

    def test_numero_con_formato_invalido_se_saltea(self):
        crear_hoja(self.empresa, nro="HR-ABC")
        salida, m = correr()
        self.assertIn("Saltadas por formato de numero: 1", salida)
        self.assertIn("HR-ABC", salida)
        self.assertEqual(m.call_count, 1)

    def test_erp_no_disponible_corta_sin_cambios(self):
        with self.assertRaises(CommandError) as cm:
            correr(side_effect=ErpApiUnavailableError("caido"))
        self.assertIn("no esta disponible", str(cm.exception))
        self.hoja.refresh_from_db()
        self.assertEqual(self.hoja.sucursal, "")

    def test_error_en_una_hoja_no_frena_las_demas(self):
        otra = crear_hoja(self.empresa, nro="ER0010099999")
        otra.fecha = date(2026, 12, 6)
        otra.save()
        crear_remito(otra, "44444444-4444-4444-8444-444444444444", "00009-00000777")
        # La primera (por fecha) devuelve filas sin OID valido; la segunda funciona.
        malas = [fila(R1, "00009-00028315", OidEntregaReparto="no-es-uuid")]
        salida, _ = correr(side_effect=[malas, erp_filas()])
        self.assertIn("Con error: 1", salida)
        self.assertIn("Hojas actualizadas: 1", salida)

    def test_idempotente(self):
        correr(filas=erp_filas(EquipoTrabajo="Equipo Norte"))
        eventos = EventoTrazabilidad.objects.count()
        salida, m = correr()
        self.assertEqual(m.call_count, 0)  # ya no hay nada vacio (incluido el equipo): ni siquiera consulta
        self.assertIn("Hojas procesadas: 0", salida)
        self.assertEqual(EventoTrazabilidad.objects.count(), eventos)

    def test_sin_cambios_si_el_erp_tampoco_tiene_datos(self):
        salida, _ = correr(filas=[fila(R1, "00009-00028315"), fila(R2, "00009-00028316")])
        self.assertIn("Sin cambios: 1", salida)
        self.assertFalse(EventoTrazabilidad.objects.exists())

    def test_seleccion_por_empresa_y_por_numero(self):
        otra = Empresa.objects.create(code="beta", name="Beta", slug="beta", erp_identifier="beta")
        hoja_b = crear_hoja(otra, nro="ER0010000002")
        crear_remito(hoja_b, "55555555-5555-4555-8555-555555555555", "00009-00000555")
        _, m = correr("--empresa", "alfa")
        self.assertEqual([c.args for c in m.call_args_list], [("alfa", "ER0010017635")])
        hoja_b.refresh_from_db()
        self.assertEqual(hoja_b.sucursal, "")
        # Por numero: solo esa hoja dentro de su empresa.
        _, m = correr("--empresa", "beta", "--numero", "er0010000002")
        self.assertEqual([c.args for c in m.call_args_list], [("beta", "ER0010000002")])

    def test_todas_las_empresas_activas_con_erp_y_limit(self):
        otra = Empresa.objects.create(code="beta", name="Beta", slug="beta", erp_identifier="beta")
        crear_hoja(otra, nro="ER0010000002")
        Empresa.objects.create(code="gama", name="Gama", slug="gama")  # sin erp_identifier: se ignora
        crear_hoja(Empresa.objects.get(slug="gama"), nro="ER0010000003")
        crear_hoja(otra, nro="ER0010000004")
        _, m = correr("--limit", "1", "--dry-run")
        self.assertEqual(m.call_count, 2)  # limite por empresa: una hoja de cada una
        _, m = correr("--dry-run")
        self.assertEqual(m.call_count, 3)  # sin limite: 1 de alfa + 2 de beta; gama se ignora
