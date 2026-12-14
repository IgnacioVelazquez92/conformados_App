"""Torre de control: completar datos del ERP en segundo plano (tarea, hilo simulado, permisos, ERP mockeado) y agrupado por sucursal."""

import uuid
from datetime import date, timedelta
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from tracking.models import Empresa, EventoTrazabilidad, HojaRuta, Remito, TareaCompletarErp
from tracking.services.erp_client import ErpApiUnavailableError
from tracking.services import tarea_completar_erp as servicio
from tracking.services.import_erp import ErpImportError
from tracking.services.tarea_completar_erp import SinPendientesError, TareaActivaError
from tracking.services.torre_control import _agrupar_sucursales
from tracking.tests.test_control_conformados import crear_usuario
from tracking.tests.test_import_erp import R1, fila

BUSCAR = "tracking.services.completar_erp.buscar_hoja_por_numero"
URL = "panel-control-torre-completar-erp"
HILO = "tracking.services.tarea_completar_erp._arrancar_hilo"


def hoja(empresa, n, **extra):
    return HojaRuta.objects.create(empresa=empresa, oid=uuid.uuid4(), nro_entrega=f"ER00100176{n:02d}", fecha=date(2026, 12, 5), **extra)


def filas_erp():
    return [fila(R1, "00009-00028315", Sucursal="TUCUMAN", Deposito="Centro", NotaVenta="NV1")]


def erp_caido():
    error = ErpImportError("sin conexion")
    error.__cause__ = ErpApiUnavailableError("caido")
    return error


class TareaCompletarErpServicioTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(code="alfa", name="Alfa", slug="alfa", erp_identifier="alfa")
        self.hojas = [hoja(self.empresa, n) for n in range(3)]

    def iniciar(self):
        with mock.patch(HILO) as hilo:
            tarea = servicio.iniciar_tarea(self.empresa)
        return tarea, hilo

    def test_inicia_tarea_en_curso_y_lanza_hilo(self):
        tarea, hilo = self.iniciar()
        self.assertEqual((tarea.estado, tarea.total_inicial, tarea.procesadas), ("en_curso", 3, 0))
        hilo.assert_called_once_with(tarea.pk, tarea.ejecutor)

    def test_sin_pendientes_no_crea_tarea(self):
        HojaRuta.objects.update(sucursal="X", deposito="Y")
        Remito.objects.all().update(nota_venta="NV")
        with self.assertRaises(SinPendientesError):
            servicio.iniciar_tarea(self.empresa)
        self.assertEqual(TareaCompletarErp.objects.count(), 0)

    def test_una_sola_tarea_activa_por_empresa(self):
        self.iniciar()
        with mock.patch(HILO) as hilo, self.assertRaises(TareaActivaError):
            servicio.iniciar_tarea(self.empresa)
        hilo.assert_not_called()
        self.assertEqual(TareaCompletarErp.objects.count(), 1)

    def test_procesa_una_a_una_hasta_terminar_y_audita(self):
        tarea, _ = self.iniciar()
        with mock.patch(BUSCAR, return_value=filas_erp()) as buscar:
            servicio.ejecutar_tarea(tarea.pk, tarea.ejecutor, pausa=0)
        tarea.refresh_from_db()
        self.assertEqual((tarea.estado, tarea.procesadas, tarea.completadas), ("terminada", 3, 3))
        self.assertEqual(buscar.call_count, 3)
        self.assertIsNotNone(tarea.terminada_at)
        for h in self.hojas:
            h.refresh_from_db()
            self.assertEqual((h.sucursal, h.deposito), ("TUCUMAN", "Centro"))
        self.assertEqual(EventoTrazabilidad.objects.filter(detalle__startswith="Datos completados desde el ERP").count(), 3)
        self.assertIsNone(servicio.tarea_activa(self.empresa))

    def test_hojas_que_el_erp_no_completa_no_se_repiten(self):
        tarea, _ = self.iniciar()
        with mock.patch(BUSCAR, return_value=[fila(R1, "00009-00028315")]) as buscar:
            servicio.ejecutar_tarea(tarea.pk, tarea.ejecutor, pausa=0)
        tarea.refresh_from_db()
        self.assertEqual((tarea.estado, tarea.procesadas, tarea.sin_cambios), ("terminada", 3, 3))
        self.assertEqual(buscar.call_count, 3)

    def test_hoja_inexistente_en_erp_se_saltea_y_error_no_frena(self):
        tarea, _ = self.iniciar()
        respuestas = iter([[], filas_erp(), filas_erp()])
        with mock.patch(BUSCAR, side_effect=lambda *a, **k: next(respuestas)):
            servicio.ejecutar_tarea(tarea.pk, tarea.ejecutor, pausa=0)
        tarea.refresh_from_db()
        self.assertEqual((tarea.estado, tarea.salteadas, tarea.completadas), ("terminada", 1, 2))

    def test_cancelacion_detiene_el_hilo(self):
        tarea, _ = self.iniciar()
        llamadas = []

        def buscar(*args, **kwargs):
            llamadas.append(1)
            if len(llamadas) == 2:
                servicio.cancelar_tarea(tarea)
            return filas_erp()

        with mock.patch(BUSCAR, side_effect=buscar):
            servicio.ejecutar_tarea(tarea.pk, tarea.ejecutor, pausa=0)
        tarea.refresh_from_db()
        self.assertEqual(tarea.estado, "cancelada")
        self.assertEqual(len(llamadas), 2)  # no sigue con la tercera hoja
        self.assertEqual(tarea.procesadas, 1)  # la vuelta cancelada no pisa el estado
        self.assertIsNone(servicio.tarea_activa(self.empresa))

    def test_erp_caido_corta_con_mensaje_y_se_puede_reanudar(self):
        tarea, _ = self.iniciar()
        with mock.patch("tracking.services.completar_erp.consultar_erp", side_effect=erp_caido()):
            servicio.ejecutar_tarea(tarea.pk, tarea.ejecutor, pausa=0)
        tarea.refresh_from_db()
        self.assertEqual((tarea.estado, tarea.procesadas, tarea.ultimo_pk), ("cortada", 0, 0))
        self.assertIn("ERP no está disponible", tarea.mensaje)
        self.assertTrue(servicio.estado_tarea(tarea)["puede_reanudar"])
        with mock.patch(HILO) as hilo:
            self.assertTrue(servicio.reanudar_tarea(tarea))
        tarea.refresh_from_db()
        self.assertEqual((tarea.estado, tarea.mensaje), ("en_curso", ""))
        hilo.assert_called_once_with(tarea.pk, tarea.ejecutor)
        with mock.patch(BUSCAR, return_value=filas_erp()):
            servicio.ejecutar_tarea(tarea.pk, tarea.ejecutor, pausa=0)
        tarea.refresh_from_db()
        self.assertEqual((tarea.estado, tarea.completadas), ("terminada", 3))

    def test_huerfana_se_detecta_y_reanuda_desde_el_ultimo_pk(self):
        tarea, _ = self.iniciar()
        with mock.patch(BUSCAR, return_value=filas_erp()):
            ejecutor_viejo = tarea.ejecutor
            # Simula un proceso que murio despues de la primera hoja.
            TareaCompletarErp.objects.filter(pk=tarea.pk).update(
                procesadas=1, completadas=1, ultimo_pk=self.hojas[0].pk, actualizada_at=timezone.now() - timedelta(minutes=5)
            )
            tarea.refresh_from_db()
            self.assertTrue(servicio.es_huerfana(tarea))
            with mock.patch(HILO):
                self.assertTrue(servicio.reanudar_tarea(tarea))
            tarea.refresh_from_db()
            self.assertNotEqual(tarea.ejecutor, ejecutor_viejo)
            self.assertFalse(servicio.es_huerfana(tarea))
            servicio.ejecutar_tarea(tarea.pk, ejecutor_viejo, pausa=0)  # el ejecutor viejo ya no corre
            tarea.refresh_from_db()
            self.assertEqual(tarea.procesadas, 1)
            servicio.ejecutar_tarea(tarea.pk, tarea.ejecutor, pausa=0)
        tarea.refresh_from_db()
        self.assertEqual((tarea.estado, tarea.procesadas), ("terminada", 3))  # retoma desde la 2da hoja

    def test_no_se_reanuda_una_tarea_viva(self):
        tarea, _ = self.iniciar()
        with mock.patch(HILO) as hilo:
            self.assertFalse(servicio.reanudar_tarea(tarea))
        hilo.assert_not_called()

    def test_reanudar_no_pisa_a_otra_tarea_activa(self):
        cortada = TareaCompletarErp.objects.create(empresa=self.empresa, estado="cortada", total_inicial=3)
        self.iniciar()
        with mock.patch(HILO), self.assertRaises(TareaActivaError):
            servicio.reanudar_tarea(cortada)

    def test_estado_tarea_porcentaje(self):
        tarea, _ = self.iniciar()
        TareaCompletarErp.objects.filter(pk=tarea.pk).update(procesadas=1)
        tarea.refresh_from_db()
        datos = servicio.estado_tarea(tarea)
        self.assertEqual((datos["porcentaje"], datos["activa"], datos["puede_cancelar"], datos["puede_reanudar"]), (33, True, True, False))
        self.assertEqual(servicio.estado_tarea(None), {"existe": False})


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
