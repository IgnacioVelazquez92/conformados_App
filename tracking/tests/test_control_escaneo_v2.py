"""Control de conformados v2: escaneo en la bandeja, alcance por usuario, fecha posible de entrega, filtros,
Torre solo para jefes, filtros del panel y retorno de la validacion de evidencias."""

from datetime import date, timedelta

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase

from tracking.models import Evidencia, EventoTrazabilidad, Remito, RoleDefinition
from tracking.services.authz import can_ver_torre
from tracking.services.control_conformados import (
    FISICO_TODOS,
    FiltrosControl,
    marcar_recepcion_fisica,
    marcar_salida,
    registrar_fecha_entrega_real,
    registrar_fecha_posible_entrega,
    remitos_de_control,
    resumen_hoja_salida,
)
from tracking.services.querystring import armar_querystring
from tracking.tests.test_control_conformados import crear_empresa, crear_evidencia, crear_hoja, crear_remito, crear_usuario


class QuerystringTests(SimpleTestCase):
    def test_omite_vacios_y_excluidos(self):
        self.assertEqual(armar_querystring({"q": "a b", "x": "", "y": None, "page": "2"}, excluir=("page",)), "q=a+b")


class BaseV2(TestCase):
    def setUp(self):
        self.empresa = crear_empresa("alfa")
        self.hoja = crear_hoja(self.empresa, "ER001", transporte_tipo="Transporte Propio")
        self.r1 = crear_remito(self.hoja, "00009-00000001", cliente="ACME SA")
        self.r2 = crear_remito(self.hoja, "00009-00000002", cliente="BETA SRL")
        self.r3 = crear_remito(self.hoja, "00009-00000003", cliente="ACME SA")
        self.dep = crear_usuario("dep", "deposito", self.empresa)
        self.dep2 = crear_usuario("dep2", "deposito", self.empresa)
        self.jefe = crear_usuario("jefe1", "jefe", self.empresa)


class AlcanceYFechaTests(BaseV2):
    def numeros(self, user, **kw):
        filtros = FiltrosControl(fisico=FISICO_TODOS)
        return sorted(r.numero for r in remitos_de_control(self.empresa, filtros, solo_de_usuario=user, **kw))

    def test_usuario_comun_ve_solo_lo_que_escaneo_mas_lo_recien_escaneado(self):
        marcar_recepcion_fisica(remito=self.r1, user=self.dep)
        marcar_recepcion_fisica(remito=self.r2, user=self.dep2)
        self.assertEqual(self.numeros(self.dep), ["00009-00000001"])
        self.assertEqual(self.numeros(self.dep, ids_visibles=(self.r3.pk,)), ["00009-00000001", "00009-00000003"])

    def test_filtrando_por_hoja_donde_ya_marco_ve_los_faltantes(self):
        marcar_recepcion_fisica(remito=self.r1, user=self.dep)
        filtros = FiltrosControl(fisico=FISICO_TODOS, hoja="ER001")
        vistos = [r.numero for r in remitos_de_control(self.empresa, filtros, solo_de_usuario=self.dep)]
        self.assertEqual(len(vistos), 3)
        otro = [r.numero for r in remitos_de_control(self.empresa, filtros, solo_de_usuario=self.dep2)]
        self.assertEqual(otro, [])

    def test_vista_alcance_y_filtro_de_usuario_solo_jefes(self):
        marcar_recepcion_fisica(remito=self.r1, user=self.dep)
        marcar_recepcion_fisica(remito=self.r2, user=self.dep2)
        self.client.force_login(self.dep)
        resp = self.client.get("/panel/control/")
        self.assertEqual([f["remito"].numero for f in resp.context["filas"]], ["00009-00000001"])
        # El filtro por usuario se ignora para el: no le sirve para ver lo ajeno.
        resp = self.client.get(f"/panel/control/?usuario={self.dep2.pk}")
        self.assertEqual([f["remito"].numero for f in resp.context["filas"]], ["00009-00000001"])
        self.assertNotContains(resp, 'name="usuario"')
        self.client.force_login(self.jefe)
        resp = self.client.get("/panel/control/?fisico=todos")
        self.assertEqual(resp.context["total"], 3)
        self.assertContains(resp, 'name="usuario"')
        resp = self.client.get(f"/panel/control/?fisico=todos&usuario={self.dep2.pk}")
        self.assertEqual([f["remito"].numero for f in resp.context["filas"]], ["00009-00000002"])

    def test_fecha_posible_crea_evento_en_alta_y_edicion(self):
        self.assertTrue(registrar_fecha_posible_entrega(remito=self.r1, user=self.dep, fecha=date(2026, 12, 20)))
        self.assertFalse(registrar_fecha_posible_entrega(remito=self.r1, user=self.dep, fecha=date(2026, 12, 20)))
        self.assertTrue(registrar_fecha_posible_entrega(remito=self.r1, user=self.jefe, fecha=date(2026, 12, 22)))
        detalles = list(EventoTrazabilidad.objects.filter(remito=self.r1, tipo="fecha_entrega").order_by("pk").values_list("detalle", flat=True))
        self.assertEqual(detalles, ["dep: sin fecha → 20/12/2026", "jefe1: 20/12/2026 → 22/12/2026"])
        self.r1.refresh_from_db()
        self.assertEqual(self.r1.fecha_posible_entrega, date(2026, 12, 22))

    def test_fecha_entrega_real_crea_evento_y_no_toca_recepcion(self):
        self.assertTrue(registrar_fecha_entrega_real(remito=self.r1, user=self.dep, fecha=date(2026, 12, 10)))
        self.assertFalse(registrar_fecha_entrega_real(remito=self.r1, user=self.dep, fecha=date(2026, 12, 10)))
        self.assertTrue(registrar_fecha_entrega_real(remito=self.r1, user=self.jefe, fecha=None))
        detalles = list(EventoTrazabilidad.objects.filter(remito=self.r1, tipo="fecha_entrega_real").order_by("pk").values_list("detalle", flat=True))
        self.assertEqual(detalles, ["dep: sin fecha → 10/12/2026", "jefe1: 10/12/2026 → sin fecha"])
        self.r1.refresh_from_db()
        self.assertIsNone(self.r1.fecha_entrega_real)
        self.assertIsNone(self.r1.recepcion_fisica_at)

    def test_edicion_fecha_entrega_real_por_vista(self):
        self.client.force_login(self.jefe)
        url = f"/panel/control/remitos/{self.r1.id}/fecha-entrega/"
        ayer = (date.today() - timedelta(days=1)).isoformat()
        self.client.post(url, {"fecha_posible_entrega": "2026-12-21", "fecha_entrega_real": ayer})
        self.r1.refresh_from_db()
        self.assertEqual(self.r1.fecha_posible_entrega, date(2026, 12, 21))
        self.assertEqual(self.r1.fecha_entrega_real.isoformat(), ayer)
        # Futura: se rechaza y no cambia.
        manana = (date.today() + timedelta(days=1)).isoformat()
        self.client.post(url, {"fecha_posible_entrega": "2026-12-21", "fecha_entrega_real": manana})
        self.r1.refresh_from_db()
        self.assertEqual(self.r1.fecha_entrega_real.isoformat(), ayer)
        # Solo la posible (sin el campo real) no vacia la real.
        self.client.post(url, {"fecha_posible_entrega": "2026-12-22"})
        self.r1.refresh_from_db()
        self.assertEqual(self.r1.fecha_entrega_real.isoformat(), ayer)
        # Vaciarla.
        self.client.post(url, {"fecha_posible_entrega": "2026-12-22", "fecha_entrega_real": ""})
        self.r1.refresh_from_db()
        self.assertIsNone(self.r1.fecha_entrega_real)
        self.assertEqual(EventoTrazabilidad.objects.filter(remito=self.r1, tipo="fecha_entrega_real").count(), 2)
        self.assertIsNone(self.r1.recepcion_fisica_at)

    def test_edicion_por_vista_y_detalle_con_todos_los_datos(self):
        self.client.force_login(self.jefe)
        resp = self.client.post(
            f"/panel/control/remitos/{self.r1.id}/fecha-entrega/",
            {"fecha_posible_entrega": "2026-12-21", "next": "https://evil.example/"},
        )
        self.assertEqual(resp["Location"], "/panel/control/")
        self.assertEqual(EventoTrazabilidad.objects.filter(remito=self.r1, tipo="fecha_entrega").count(), 1)
        self.client.post(f"/panel/control/remitos/{self.r1.id}/fecha-entrega/", {"fecha_posible_entrega": "no"})
        self.assertEqual(EventoTrazabilidad.objects.filter(remito=self.r1, tipo="fecha_entrega").count(), 1)
        resp = self.client.get(f"/panel/auditoria/remitos/{self.r1.id}/")
        for texto in ("ACME SA", "00009-00000001", "ER001", "Transporte Propio", "21/12/2026", "Fecha posible de entrega", "20261221"[:0] + "jefe1: sin fecha"):
            self.assertContains(resp, texto)

    def test_resumen_hoja_lista_faltantes(self):
        marcar_salida(remito=self.r1, user=self.dep, fecha_posible_entrega=date(2026, 12, 20))
        res = resumen_hoja_salida(self.hoja, self.dep)
        self.assertEqual((res["escaneados"], res["faltantes"]), (1, ["00009-00000002", "00009-00000003"]))

    def test_confirmacion_redirige_con_aviso_de_hoja_incompleta(self):
        self.client.force_login(self.dep)
        self.client.post("/panel/control/escanear/", {"codigo": "00009-00000001"})
        resp = self.client.post(
            f"/panel/control/remitos/{self.r1.id}/salida/", {"fecha_posible_entrega": "2026-12-20"}, follow=True
        )
        aviso = resp.context["aviso_hoja"]
        self.assertEqual(aviso["faltantes"], ["00009-00000002", "00009-00000003"])
        self.assertContains(resp, "Escaneaste")
        self.assertContains(resp, "00009-00000002, 00009-00000003")
        # El link de "ver los que faltan" muestra los pendientes de esa hoja aunque no sean suyos.
        resp = self.client.get("/panel/control/?hoja=ER001&fisico=sin_salida")
        self.assertEqual(resp.context["total"], 2)

    def test_eventos_de_fecha_en_cronologia_del_detalle(self):
        registrar_fecha_posible_entrega(remito=self.r2, user=self.dep, fecha=date(2026, 12, 20))
        self.client.force_login(self.jefe)
        resp = self.client.get(f"/panel/auditoria/remitos/{self.r2.id}/")
        self.assertContains(resp, "dep: sin fecha")


class FiltrosBandejaTests(BaseV2):
    def numeros(self, **kw):
        return sorted(r.numero for r in remitos_de_control(self.empresa, FiltrosControl(fisico=FISICO_TODOS, **kw)))

    def test_cliente_transportista_y_rango_de_entrega(self):
        tercero = crear_hoja(self.empresa, "ER002", transporte_tipo="Transporte de Terceros", transporte="TRANSPORTES XYZ")
        r4 = crear_remito(tercero, "00009-00000004", cliente="OTRO")
        registrar_fecha_posible_entrega(remito=self.r1, user=self.jefe, fecha=date(2026, 12, 20))
        registrar_fecha_posible_entrega(remito=r4, user=self.jefe, fecha=date(2026, 12, 30))
        self.assertEqual(self.numeros(cliente="acme"), ["00009-00000001", "00009-00000003"])
        self.assertEqual(self.numeros(transportista="transportes xyz"), ["00009-00000004"])
        self.assertEqual(self.numeros(transporte="terceros"), ["00009-00000004"])
        self.assertEqual(self.numeros(entrega_desde=date(2026, 12, 25)), ["00009-00000004"])
        self.assertEqual(self.numeros(entrega_hasta=date(2026, 12, 25)), ["00009-00000001"])

    def test_querydict_y_paginacion_conservan_filtros(self):
        self.client.force_login(self.jefe)
        resp = self.client.get("/panel/control/?cliente=ACME&entrega_desde=2026-12-01&transporte=propio&fisico=todos")
        self.assertEqual(resp.context["total"], 0)  # ningun remito tiene fecha posible de entrega todavia
        qs = resp.context["querystring_exportar"]
        for parte in ("cliente=ACME", "entrega_desde=2026-12-01", "transporte=propio"):
            self.assertIn(parte, qs)
        exp = self.client.get("/panel/control/exportar/?cliente=ACME&fisico=todos")
        self.assertEqual(exp.status_code, 200)


class TorreSoloJefesTests(BaseV2):
    URLS_GET = ("/panel/control/torre/", "/panel/control/torre/exportar/")
    URLS_POST = ()
    # El completado de datos del ERP ya no se maneja desde la Torre (solo admin / comando).
    URLS_RETIRADAS = (
        "/panel/control/torre/completar-erp/",
        "/panel/control/torre/completar-erp/estado/",
        "/panel/control/torre/completar-erp/cancelar/",
        "/panel/control/torre/completar-erp/reanudar/",
    )

    def test_roles_sembrados_solo_jefe_tiene_torre(self):
        for rol in RoleDefinition.objects.exclude(code="jefe"):
            self.assertFalse(rol.can_ver_torre, rol.code)
        self.assertTrue(RoleDefinition.permission_map("jefe")["can_ver_torre"])

    def test_otros_roles_no_acceden_ni_con_el_flag_activo(self):
        RoleDefinition.objects.create(code="supervisor", label="Sup", can_ver_torre=True, can_recepcion_fisica=True)
        sup = crear_usuario("sup", "supervisor", self.empresa)
        self.assertFalse(can_ver_torre(sup))
        for usuario in (self.dep, sup):
            self.client.force_login(usuario)
            for url in self.URLS_GET:
                resp = self.client.get(url)
                self.assertIn(resp.status_code, (302, 403), url)
                self.assertNotEqual(resp.status_code, 200, url)
            for url in self.URLS_POST:
                self.assertEqual(self.client.post(url).status_code, 302, url)
            self.assertNotContains(self.client.get("/panel/"), "Torre de control")
            self.assertNotContains(self.client.get("/panel/control/"), "Torre de control")

    def test_torre_sin_completar_datos_del_erp(self):
        self.client.force_login(self.jefe)
        for url in self.URLS_RETIRADAS:
            self.assertEqual(self.client.post(url).status_code, 404, url)
        resp = self.client.get("/panel/control/torre/")
        self.assertNotContains(resp, "Completar datos del ERP")
        self.assertNotContains(resp, "tarea-erp")

    def test_jefe_y_superusuario_si(self):
        admin = User.objects.create_superuser("root", "r@x.com", "x")
        for usuario in (self.jefe, admin):
            self.client.force_login(usuario)
            self.assertEqual(self.client.get("/panel/control/torre/").status_code, 200)
        self.client.force_login(self.jefe)
        self.assertContains(self.client.get("/panel/"), "Torre de control")


class PanelFiltrosTests(BaseV2):
    def setUp(self):
        super().setUp()
        self.tercero = crear_hoja(self.empresa, "ER002", transporte_tipo="Transporte de Terceros", transporte="TX")
        crear_remito(self.tercero, "00009-00000009", cliente="ZETA")
        self.client.force_login(self.jefe)

    def nros(self, qs=""):
        resp = self.client.get(f"/panel/?{qs}")
        return sorted(h.nro_entrega for h in resp.context["hojas"]), resp

    def test_filtros_transporte_y_cliente(self):
        self.assertEqual(self.nros("transporte=propio")[0], ["ER001"])
        self.assertEqual(self.nros("transporte=terceros")[0], ["ER002"])
        self.assertEqual(self.nros("cliente=zeta")[0], ["ER002"])
        nros, resp = self.nros("cliente=acme")
        self.assertEqual(nros, ["ER001"])
        self.assertEqual(resp.context["hojas"][0].remitos_total, 3)  # el filtro de cliente no altera los conteos
        self.assertEqual(self.nros("transporte=xx")[0], ["ER001", "ER002"])
        self.assertContains(resp, "Propio")

    def test_querystring_unificado_en_links_estado_y_exportar(self):
        _, resp = self.nros("transporte=propio&cliente=acme&q=ER&estado=abierta")
        self.assertIn("transporte=propio", resp.context["qs_estado"]["cerrada"])
        self.assertIn("cliente=acme", resp.context["qs_estado"]["cerrada"])
        self.assertContains(resp, 'name="transporte" value="propio"')
        self.assertContains(resp, 'name="cliente" value="acme"')
        exp = self.client.get("/panel/exportar/excel/?transporte=terceros&cliente=zeta")
        self.assertEqual(exp.status_code, 200)


class EvidenciasRetornoTests(BaseV2):
    def setUp(self):
        super().setUp()
        self.ev = crear_evidencia(self.r1)
        self.client.force_login(self.jefe)

    def test_link_validar_lleva_next_y_vuelve_a_la_misma_url(self):
        listado = "/panel/evidencias/?remito=0000&estado=pendiente_revision&page=1"
        resp = self.client.get(listado.replace("0000", "00009"))
        self.assertContains(resp, "validar/?next=")
        destino = "/panel/evidencias/?remito=00009&estado=pendiente_revision&page=1"
        resp = self.client.get(f"/panel/evidencias/{self.ev.id}/validar/", {"next": destino})
        self.assertContains(resp, f'name="next" value="{destino.replace("&", "&amp;")}"')
        resp = self.client.post(
            f"/panel/evidencias/{self.ev.id}/validar/", {"estado": "validada", "comentario": "", "next": destino}
        )
        self.assertEqual(resp["Location"], destino)
        self.ev.refresh_from_db()
        self.assertEqual(self.ev.estado_validacion, Evidencia.EstadoValidacion.VALIDADA)

    def test_next_malicioso_cae_al_listado(self):
        resp = self.client.post(
            f"/panel/evidencias/{self.ev.id}/validar/", {"estado": "validada", "comentario": "", "next": "https://evil.example/x"}
        )
        self.assertEqual(resp["Location"], "/panel/evidencias/")

    def test_pagina_vacia_tras_validar_cae_a_la_anterior(self):
        # 26 evidencias pendientes -> la pagina 2 tiene 1; al validarla (filtro por pendientes) la pagina 2 deja de existir.
        for i in range(25):
            crear_evidencia(self.r2)
        self.assertEqual(Evidencia.objects.filter(estado_validacion="pendiente_revision").count(), 26)
        ultima = Evidencia.objects.order_by("fecha_carga").first()  # la mas antigua queda ultima (orden -fecha_carga)
        destino = "/panel/evidencias/?estado=pendiente_revision&page=2"
        resp = self.client.post(
            f"/panel/evidencias/{ultima.id}/validar/", {"estado": "validada", "comentario": "", "next": destino}
        )
        self.assertEqual(resp["Location"], "/panel/evidencias/?estado=pendiente_revision&page=1")


from django.core.management import call_command  # noqa: E402
from django.utils import timezone  # noqa: E402

from tracking.services.control_conformados import (  # noqa: E402
    ControlConformadosError,
    calcular_alerta,
    calcular_entrega,
    revertir_recepcion_fisica,
    revertir_salida,
)


class EntregaPurosTests(SimpleTestCase):
    HOY = date(2026, 12, 14)

    def nivel(self, fecha, recibido=False):
        return calcular_entrega(fecha_posible=fecha, recibido=recibido, hoy=self.HOY)

    def test_reglas(self):
        self.assertEqual(self.nivel(date(2026, 12, 15))["label"], "Entrega mañana")
        self.assertEqual(self.nivel(date(2026, 12, 14))["label"], "Entrega hoy")
        self.assertEqual(self.nivel(date(2026, 12, 14))["clase"], "table-warning")
        v = self.nivel(date(2026, 12, 11))
        self.assertEqual((v["nivel"], v["clase"], v["label"]), ("vencida", "table-danger", "Entrega vencida hace 3 d"))
        self.assertEqual(self.nivel(date(2026, 12, 16))["nivel"], "")  # faltan 2 dias
        self.assertEqual(self.nivel(date(2026, 12, 11), recibido=True)["nivel"], "")  # con conformado no resalta
        self.assertEqual(self.nivel(None)["nivel"], "")


class DosEtapasTests(BaseV2):
    def test_salida_no_toca_alertas_y_recepcion_si(self):
        marcar_salida(remito=self.r1, user=self.dep, fecha_posible_entrega=date(2026, 12, 20))
        self.r1.refresh_from_db()
        hoy = date(2026, 12, 14)
        kw = dict(fecha_despacho=date(2026, 12, 1), hoy=hoy, dias_vencimiento=2, dias_aviso=2)
        self.assertEqual(calcular_alerta(recibido=self.r1.recepcion_fisica_at is not None, **kw), "sin_conformar")
        marcar_recepcion_fisica(remito=self.r1, user=self.dep)
        self.r1.refresh_from_db()
        self.assertEqual(calcular_alerta(recibido=self.r1.recepcion_fisica_at is not None, **kw), "")

    def test_filtros_de_estado_y_entrega_proxima(self):
        hoy = timezone.localdate()
        marcar_salida(remito=self.r1, user=self.dep, fecha_posible_entrega=hoy)  # en calle, entrega hoy
        marcar_salida(remito=self.r2, user=self.dep, fecha_posible_entrega=hoy + timedelta(days=5))
        marcar_recepcion_fisica(remito=self.r2, user=self.dep)  # recibido
        def nums(**kw):
            return sorted(r.numero for r in remitos_de_control(self.empresa, FiltrosControl(**kw), hoy=hoy))
        self.assertEqual(nums(fisico="sin_salida"), ["00009-00000003"])
        self.assertEqual(nums(fisico="en_calle"), ["00009-00000001"])
        self.assertEqual(nums(fisico="recibidos"), ["00009-00000002"])
        self.assertEqual(nums(fisico="todos"), ["00009-00000001", "00009-00000002", "00009-00000003"])
        self.assertEqual(nums(fisico="todos", entrega="proxima"), ["00009-00000001"])
        self.assertEqual(nums(fisico="todos", usuario=self.dep.pk), ["00009-00000001", "00009-00000002"])

    def test_fila_resaltada_en_la_bandeja(self):
        hoy = timezone.localdate()
        marcar_salida(remito=self.r1, user=self.dep, fecha_posible_entrega=hoy - timedelta(days=2))
        marcar_salida(remito=self.r2, user=self.dep, fecha_posible_entrega=hoy + timedelta(days=1))
        self.client.force_login(self.jefe)
        resp = self.client.get("/panel/control/?fisico=en_calle")
        self.assertContains(resp, 'class="table-danger"')
        self.assertContains(resp, 'class="table-warning"')
        self.assertContains(resp, "Entrega vencida hace 2 d")
        self.assertContains(resp, "Entrega mañana")
        resp = self.client.get("/panel/control/?fisico=todos&entrega=proxima")
        self.assertEqual(resp.context["total"], 2)

    def test_confirmar_recepcion_deja_el_renglon_visible(self):
        marcar_salida(remito=self.r1, user=self.dep, fecha_posible_entrega=date(2026, 12, 20))
        self.client.force_login(self.dep)
        resp = self.client.post(f"/panel/control/remitos/{self.r1.id}/recibir/", follow=True)
        self.assertEqual(resp.redirect_chain[-1][0], f"/panel/control/?remito={self.r1.id}&fisico=todos")
        self.assertIn("00009-00000001", [f["remito"].numero for f in resp.context["filas"]])

    def test_revertir_cada_etapa_solo_con_motivo_y_en_orden(self):
        marcar_salida(remito=self.r1, user=self.dep, fecha_posible_entrega=date(2026, 12, 20))
        marcar_recepcion_fisica(remito=self.r1, user=self.dep)
        with self.assertRaises(ControlConformadosError):
            revertir_salida(remito=self.r1, user=self.jefe, motivo="x")  # primero la recepcion
        revertir_recepcion_fisica(remito=self.r1, user=self.jefe, motivo="error")
        with self.assertRaises(ControlConformadosError):
            revertir_salida(remito=self.r1, user=self.jefe, motivo="")
        revertir_salida(remito=self.r1, user=self.jefe, motivo="escaneo equivocado")
        self.r1.refresh_from_db()
        self.assertIsNone(self.r1.salida_at)
        self.assertEqual(EventoTrazabilidad.objects.filter(remito=self.r1, tipo="reversion_salida").count(), 1)

    def test_vistas_de_reversion_solo_jefe(self):
        marcar_salida(remito=self.r1, user=self.dep, fecha_posible_entrega=date(2026, 12, 20))
        self.client.force_login(self.dep)
        self.client.post(f"/panel/control/remitos/{self.r1.id}/revertir-salida/", {"motivo": "x"})
        self.r1.refresh_from_db()
        self.assertIsNotNone(self.r1.salida_at)
        self.client.force_login(self.jefe)
        self.client.post(f"/panel/control/remitos/{self.r1.id}/revertir-salida/", {"motivo": "x"})
        self.r1.refresh_from_db()
        self.assertIsNone(self.r1.salida_at)

    def test_usuario_comun_ve_lo_que_dio_salida_y_detalle_muestra_ambas_etapas(self):
        marcar_salida(remito=self.r1, user=self.dep, fecha_posible_entrega=date(2026, 12, 20))
        self.client.force_login(self.dep)
        self.assertEqual([f["remito"].numero for f in self.client.get("/panel/control/").context["filas"]], ["00009-00000001"])
        self.client.force_login(self.jefe)
        resp = self.client.get(f"/panel/auditoria/remitos/{self.r1.id}/")
        self.assertContains(resp, "Recepcion del conformado")
        self.assertContains(resp, "Salio")

    def test_excel_y_torre_siguen_la_recepcion(self):
        marcar_salida(remito=self.r1, user=self.dep, fecha_posible_entrega=date(2026, 12, 20))
        self.client.force_login(self.jefe)
        self.assertEqual(self.client.get("/panel/control/exportar/?fisico=en_calle").status_code, 200)
        self.assertEqual(self.client.get("/panel/control/torre/").status_code, 200)
        # La Torre/Excel miden la recepcion del conformado: una salida sin recepcion sigue pendiente.
        pendientes = remitos_de_control(self.empresa, FiltrosControl(fisico="pendientes"), para_agregar=True).count()
        self.assertEqual(pendientes, 3)


class ReclasificarSalidasTests(BaseV2):
    def test_dry_run_y_aplicar(self):
        ahora = timezone.now()
        Remito.objects.filter(pk=self.r1.pk).update(recepcion_fisica_at=ahora, recepcion_fisica_por=self.dep, fecha_posible_entrega=date(2026, 12, 20))
        Remito.objects.filter(pk=self.r2.pk).update(recepcion_fisica_at=ahora, recepcion_fisica_por=self.dep)  # sin fecha: no es del flujo nuevo
        desde = (timezone.localdate() - timedelta(days=1)).isoformat()
        call_command("reclasificar_salidas", desde=desde, dry_run=True)
        self.r1.refresh_from_db()
        self.assertIsNotNone(self.r1.recepcion_fisica_at)
        self.assertIsNone(self.r1.salida_at)
        call_command("reclasificar_salidas", desde=desde)
        self.r1.refresh_from_db()
        self.r2.refresh_from_db()
        self.assertIsNone(self.r1.recepcion_fisica_at)
        self.assertEqual(self.r1.salida_por, self.dep)
        self.assertIsNotNone(self.r2.recepcion_fisica_at)
        self.assertEqual(EventoTrazabilidad.objects.filter(remito=self.r1, tipo="salida").count(), 1)
