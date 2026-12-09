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


class CompletarErpWebTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(code="alfa", name="Alfa", slug="alfa", erp_identifier="alfa")
        self.hojas = [hoja(self.empresa, n) for n in range(3)]
        self.jefe = crear_usuario("jefe", "jefe", self.empresa)
        self.deposito = crear_usuario("deposito", "deposito", self.empresa)

    def post(self, user, name=URL):
        self.client.force_login(user)
        return self.client.post(reverse(name), follow=True)

    def textos(self, resp):
        return [m.message for m in resp.context["messages"]]

    def test_sin_permiso_no_inicia(self):
        with mock.patch(HILO) as hilo:
            resp = self.post(self.deposito)
        hilo.assert_not_called()
        self.assertEqual(TareaCompletarErp.objects.count(), 0)
        self.assertTrue(any("permisos" in t for t in self.textos(resp)))

    def test_solo_post(self):
        self.client.force_login(self.jefe)
        self.assertEqual(self.client.get(reverse(URL)).status_code, 405)

    def test_inicia_en_segundo_plano_sin_consultar_el_erp_en_la_peticion(self):
        with mock.patch(HILO) as hilo, mock.patch(BUSCAR) as buscar:
            resp = self.post(self.jefe)
        buscar.assert_not_called()
        hilo.assert_called_once()
        tarea = TareaCompletarErp.objects.get()
        self.assertEqual((tarea.empresa, tarea.total_inicial, tarea.creada_por), (self.empresa, 3, self.jefe))
        self.assertTrue(any("segundo plano" in t for t in self.textos(resp)))

    def test_segunda_pulsacion_avisa_que_ya_hay_una(self):
        with mock.patch(HILO):
            self.post(self.jefe)
            resp = self.post(self.jefe)
        self.assertEqual(TareaCompletarErp.objects.count(), 1)
        self.assertTrue(any("Ya hay un completado en curso" in t for t in self.textos(resp)))

    def test_sin_pendientes_avisa(self):
        HojaRuta.objects.update(sucursal="X", deposito="Y")
        Remito.objects.all().update(nota_venta="NV")
        with mock.patch(HILO) as hilo:
            resp = self.post(self.jefe)
        hilo.assert_not_called()
        self.assertTrue(any("No hay hojas con datos incompletos" in t for t in self.textos(resp)))

    def test_cancelar_y_permisos(self):
        with mock.patch(HILO):
            self.post(self.jefe)
        self.post(self.deposito, "panel-control-torre-completar-erp-cancelar")
        self.assertEqual(TareaCompletarErp.objects.get().estado, "en_curso")
        resp = self.post(self.jefe, "panel-control-torre-completar-erp-cancelar")
        self.assertEqual(TareaCompletarErp.objects.get().estado, "cancelada")
        self.assertTrue(any("cancelado" in t for t in self.textos(resp)))

    def test_reanudar_tarea_huerfana(self):
        with mock.patch(HILO):
            self.post(self.jefe)
        TareaCompletarErp.objects.update(actualizada_at=timezone.now() - timedelta(minutes=5))
        with mock.patch(HILO) as hilo:
            resp = self.post(self.jefe, "panel-control-torre-completar-erp-reanudar")
        hilo.assert_called_once()
        self.assertTrue(any("reanudado" in t for t in self.textos(resp)))

    def test_reanudar_sin_tarea_avisa(self):
        resp = self.post(self.jefe, "panel-control-torre-completar-erp-reanudar")
        self.assertTrue(any("No hay un completado para reanudar" in t for t in self.textos(resp)))

    def test_endpoint_estado_json_y_permiso(self):
        estado = reverse("panel-control-torre-completar-erp-estado")
        self.client.force_login(self.jefe)
        self.assertEqual(self.client.get(estado).json()["existe"], False)
        with mock.patch(HILO):
            self.post(self.jefe)
        datos = self.client.get(estado).json()
        self.assertEqual((datos["estado"], datos["total"], datos["procesadas"], datos["pendientes"], datos["puede_cancelar"]), ("en_curso", 3, 0, 3, True))
        self.client.force_login(self.deposito)
        self.assertEqual(self.client.get(estado).status_code, 403)
        self.assertEqual(self.client.post(estado).status_code, 405)

    def test_torre_muestra_boton_o_progreso_segun_tarea(self):
        self.client.force_login(self.jefe)
        resp = self.client.get(reverse("panel-control-torre"))
        self.assertContains(resp, "Completar datos del ERP en segundo plano")
        self.assertEqual(resp.context["pendientes_erp"], 3)
        self.assertIsNone(resp.context["tarea_erp"])
        with mock.patch(HILO):
            self.post(self.jefe)
        resp = self.client.get(reverse("panel-control-torre"))
        self.assertContains(resp, 'id="tarea-erp"')
        self.assertContains(resp, "de 3 hojas")
        self.assertTrue(resp.context["tarea_erp"]["activa"])

    def test_torre_muestra_tarea_cortada_para_reanudar(self):
        TareaCompletarErp.objects.create(empresa=self.empresa, estado="cortada", total_inicial=3, mensaje="ERP caido")
        self.client.force_login(self.jefe)
        resp = self.client.get(reverse("panel-control-torre"))
        self.assertContains(resp, "ERP caido")
        self.assertTrue(resp.context["tarea_erp"]["puede_reanudar"])

    def test_torre_oculta_tarea_terminada_antigua(self):
        TareaCompletarErp.objects.create(empresa=self.empresa, estado="terminada", total_inicial=3, terminada_at=timezone.now() - timedelta(hours=1))
        self.client.force_login(self.jefe)
        self.assertIsNone(self.client.get(reverse("panel-control-torre")).context["tarea_erp"])

    def test_torre_sin_permiso_no_ve_el_boton(self):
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
