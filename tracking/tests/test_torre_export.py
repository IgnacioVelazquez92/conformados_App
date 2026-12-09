"""Exportacion a Excel, nota de venta, transporte y Torre de control."""

import uuid
from datetime import date, datetime, timedelta
from io import BytesIO

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from openpyxl import load_workbook

from tracking.models import Empresa, Evidencia, HojaRuta, Remito, RoleDefinition, UserProfile
from tracking.services.control_conformados import (
    FISICO_PENDIENTES,
    FISICO_TODOS,
    FiltrosControl,
    armar_fila,
    calcular_alerta,
    categoria_transporte,
    remitos_de_control,
    transporte_para_mostrar,
)
from tracking.services.control_export import HEADERS, exportar_remitos_excel
from tracking.services.import_erp import build_parsed_from_erp_rows
from tracking.services.import_pdf import RemitoData, _import_parsed_hoja
from tracking.services.torre_control import calcular_torre, filtros_torre_desde_querydict
from tracking.tests.test_import_erp import HOJA_OID, fila

HOY = date(2026, 12, 10)


def crear_empresa(code="alfa", **extra):
    return Empresa.objects.create(code=code, name=code.title(), slug=code, **extra)


def crear_hoja(empresa, nro, fecha, estado=HojaRuta.Estado.ABIERTA, **extra):
    return HojaRuta.objects.create(empresa=empresa, oid=uuid.uuid4(), nro_entrega=nro, fecha=fecha, estado=estado, **extra)


def crear_remito(hoja, numero, recibido_el=None, validada=False, **extra):
    r = Remito.objects.create(
        hoja_ruta=hoja, empresa=hoja.empresa, remito_uid=str(uuid.uuid4()), numero=numero, cliente=extra.pop("cliente", "CLIENTE SA"), direccion="CALLE 1", **extra
    )
    if recibido_el:
        r.recepcion_fisica_at = timezone.make_aware(datetime(recibido_el.year, recibido_el.month, recibido_el.day, 12, 0))
        r.save()
    if validada:
        Evidencia.objects.create(
            hoja_ruta=hoja, empresa=hoja.empresa, remito=r, canal="logistica", archivo="c/x.jpg", estado_validacion=Evidencia.EstadoValidacion.VALIDADA
        )
    return r


def crear_usuario(username, rol, empresa, **kw):
    user = User.objects.create_user(username=username, password="x", **kw)
    UserProfile.objects.create(user=user, rol=rol, empresa_principal=empresa).empresas.set([empresa])
    return user


def dataset(empresa):
    """4 remitos activos (2 hojas) + 1 de hoja anulada. dv=2, aviso=2, hoy=2026-12-10."""
    a = crear_hoja(empresa, "ER-A", HOY - timedelta(days=10), transporte_tipo="Transporte Propio", flete="CAMION 1", chofer="PEREZ", sucursal="TUCUMAN", deposito="DEP1")
    b = crear_hoja(empresa, "ER-B", HOY - timedelta(days=1), transporte_tipo="Transporte de Terceros", transporte="ACME SRL", sucursal="CORDOBA", deposito="DEP2")
    anulada = crear_hoja(empresa, "ER-X", HOY - timedelta(days=5), estado=HojaRuta.Estado.ANULADA)
    crear_remito(a, "00009-00000001", recibido_el=HOY - timedelta(days=8), validada=True, nota_venta="NV001")
    crear_remito(a, "00009-00000002", nota_venta="NV002")  # vencido
    crear_remito(b, "00009-00000003")  # por vencer (limite = hoy+1)
    crear_remito(b, "00009-00000004", recibido_el=HOY)
    crear_remito(anulada, "00009-00000005")
    return a, b


class TorreServicioTests(TestCase):
    def setUp(self):
        self.empresa = crear_empresa()
        dataset(self.empresa)
        otra = crear_empresa("beta")
        crear_remito(crear_hoja(otra, "ER-O", HOY - timedelta(days=3), transporte_tipo="Transporte Propio"), "00009-00000099")

    def torre(self, **kw):
        filtros = FiltrosControl(fisico=FISICO_TODOS, desde=HOY - timedelta(days=60), hasta=HOY, **kw)
        return calcular_torre(self.empresa, filtros, HOY)

    def test_kpis(self):
        k = self.torre()["kpis"]
        self.assertEqual((k["total"], k["hojas"], k["recibidos"], k["pendientes"]), (4, 2, 2, 2))
        self.assertEqual((k["sin_conformar"], k["consultar"], k["alertas"]), (1, 1, 2))
        self.assertEqual((k["pct_fisico"], k["pct_digital"], k["validados"]), (50.0, 25.0, 1))
        # dias: 2 (recibido a los 2) + 10 (pendiente) + 1 (pendiente, hoja B) + 1 (hoja B recibido hoy) = 14 / 4
        self.assertAlmostEqual(k["demora"], 3.5, delta=0.06)

    def test_alertas_coinciden_con_la_regla_pura(self):
        empresa = crear_empresa("gamma")
        hoja_por_dias = {}
        for dias in range(-3, 12):
            hoja = crear_hoja(empresa, f"ER{dias}", HOY - timedelta(days=dias))
            crear_remito(hoja, f"00009-{abs(dias):08d}")
            hoja_por_dias[dias] = hoja
        esperadas = {"sin_conformar": 0, "consultar": 0}
        for hoja in hoja_por_dias.values():
            alerta = calcular_alerta(
                fecha_despacho=hoja.fecha, recibido=False, hoy=HOY, dias_vencimiento=empresa.dias_vencimiento_conformado, dias_aviso=empresa.dias_aviso_consulta
            )
            if alerta in esperadas:
                esperadas[alerta] += 1
        k = calcular_torre(empresa, FiltrosControl(fisico=FISICO_TODOS, desde=None, hasta=None), HOY)["kpis"]
        self.assertEqual((k["sin_conformar"], k["consultar"]), (esperadas["sin_conformar"], esperadas["consultar"]))

    def test_volumen_por_mes(self):
        meses = self.torre()["meses"]
        self.assertEqual([(m["mes"].month, m["total"], m["recibidos"], m["pendientes"]) for m in meses], [(11, 2, 1, 1), (12, 2, 1, 1)])
        self.assertTrue(all(0 <= m["ancho_recibidos"] + m["ancho_pendientes"] <= 100 for m in meses))

    def test_sucursal_y_deposito(self):
        por = {(f["sucursal"], f["deposito"]): f for f in self.torre()["sucursales"]}
        tuc = por[("TUCUMAN", "DEP1")]
        self.assertEqual((tuc["total"], tuc["recibidos"], tuc["validados"], tuc["pct_fisico"], tuc["pct_digital"]), (2, 1, 1, 50.0, 50.0))
        self.assertEqual(por[("CORDOBA", "DEP2")]["validados"], 0)

    def test_propio_vs_terceros_y_detalle(self):
        torre = self.torre()
        tipos = {f["grupo"]: f for f in torre["por_tipo"]}
        self.assertEqual((tipos["propio"]["total"], tipos["propio"]["pct_digital"]), (2, 50.0))
        self.assertEqual((tipos["terceros"]["total"], tipos["terceros"]["pct_fisico"], tipos["terceros"]["pct_digital"]), (2, 50.0, 0.0))
        nombres = {(f["etiqueta"], f["transporte"], f["flete"], f["chofer"]) for f in torre["por_transporte"]}
        self.assertIn(("Terceros", "ACME SRL", "-", "-"), nombres)
        self.assertIn(("Propio", "-", "CAMION 1", "PEREZ"), nombres)

    def test_filtros(self):
        self.assertEqual(self.torre(sucursal="TUCUMAN")["kpis"]["total"], 2)
        self.assertEqual(self.torre(transporte="terceros")["kpis"]["total"], 2)
        pend = calcular_torre(self.empresa, FiltrosControl(fisico=FISICO_PENDIENTES, desde=None, hasta=None), HOY)["kpis"]
        self.assertEqual((pend["total"], pend["recibidos"]), (2, 0))
        corto = calcular_torre(self.empresa, FiltrosControl(fisico=FISICO_TODOS, desde=HOY - timedelta(days=3), hasta=HOY), HOY)["kpis"]
        self.assertEqual(corto["total"], 2)  # solo la hoja B

    def test_aislamiento_por_empresa(self):
        self.assertEqual(self.torre()["kpis"]["total"], 4)
        otra = Empresa.objects.get(code="beta")
        self.assertEqual(calcular_torre(otra, FiltrosControl(fisico=FISICO_TODOS), HOY)["kpis"]["total"], 1)

    def test_sin_datos_no_rompe(self):
        vacia = crear_empresa("vacia")
        torre = calcular_torre(vacia, FiltrosControl(fisico=FISICO_TODOS), HOY)
        self.assertEqual(torre["kpis"]["total"], 0)
        self.assertEqual(torre["kpis"]["pct_fisico"], 0.0)
        self.assertIsNone(torre["kpis"]["demora"])
        self.assertEqual(torre["meses"], [])

    def test_cantidad_de_consultas_es_constante(self):
        with CaptureQueriesContext(connection) as pocas:
            self.torre()
        hoja = crear_hoja(self.empresa, "ER-N", HOY - timedelta(days=4), sucursal="OTRA")
        for i in range(30):
            crear_remito(hoja, f"00009-1{i:07d}")
        with CaptureQueriesContext(connection) as muchas:
            self.torre()
        self.assertEqual(len(pocas), len(muchas))
        self.assertLessEqual(len(muchas), 6)

    def test_filtros_desde_querydict(self):
        f = filtros_torre_desde_querydict({}, HOY)
        self.assertEqual((f.desde, f.hasta, f.fisico), (HOY - timedelta(days=60), HOY, FISICO_TODOS))
        f = filtros_torre_desde_querydict({"desde": "2026-12-05", "hasta": "2026-12-01", "transporte": "x", "fisico": "zzz"}, HOY)
        self.assertEqual((f.desde, f.hasta, f.transporte, f.fisico), (date(2026, 12, 1), date(2026, 12, 5), "", FISICO_TODOS))
        f = filtros_torre_desde_querydict({"desde": "basura", "hasta": ""}, HOY)
        self.assertEqual((f.desde, f.hasta), (HOY - timedelta(days=60), None))


class TransporteParaMostrarTests(TestCase):
    def test_categorias(self):
        for tipo, esperado in (
            ("Transporte de Terceros", "terceros"), ("Tercero", "terceros"), ("TRANSPORTE DE TERCEROS", "terceros"),
            ("Transporte Propio", "propio"), ("propio", "propio"), ("", "sin_dato"), (None, "sin_dato"), ("Otro", "sin_dato"),
        ):
            self.assertEqual(categoria_transporte(tipo), esperado, tipo)

    def test_texto_a_mostrar(self):
        self.assertEqual(transporte_para_mostrar("Transporte de Terceros", " ACME SRL "), {"categoria": "terceros", "label": "Tercero", "empresa": "ACME SRL"})
        self.assertEqual(transporte_para_mostrar("Propio", "ignorado"), {"categoria": "propio", "label": "Propio", "empresa": ""})
        self.assertEqual(transporte_para_mostrar("Otro", "X"), {"categoria": "sin_dato", "label": "Otro", "empresa": ""})
        self.assertEqual(transporte_para_mostrar("", ""), {"categoria": "sin_dato", "label": "", "empresa": ""})


class ExportacionTests(TestCase):
    def setUp(self):
        self.empresa = crear_empresa()
        dataset(self.empresa)

    def libro(self, contenido):
        return load_workbook(BytesIO(contenido)).active

    def test_columnas_y_filas(self):
        qs = remitos_de_control(self.empresa, FiltrosControl(fisico=FISICO_TODOS), hoy=HOY)
        ws = self.libro(exportar_remitos_excel(qs, self.empresa, hoy=HOY, titulo="T", filtros_texto="x"))
        self.assertEqual([c.value for c in ws[5]], HEADERS)
        filas = {row[1].value: [c.value for c in row] for row in ws.iter_rows(min_row=6)}
        self.assertEqual(set(filas), {"00009-00000001", "00009-00000002", "00009-00000003", "00009-00000004"})
        vencido = filas["00009-00000002"]
        self.assertEqual(vencido[0], "ER-A")
        self.assertEqual((vencido[4], vencido[5], vencido[6], vencido[7], vencido[8], vencido[9], vencido[10]), ("TUCUMAN", "DEP1", "Propio", None, "PEREZ", "CAMION 1", "NV002"))
        self.assertEqual((vencido[15], vencido[16], vencido[17]), ("Sin evidencia", "SIN CONFORMAR", 10))
        tercero = filas["00009-00000003"]
        self.assertEqual((tercero[6], tercero[7], tercero[8], tercero[9]), ("Tercero", "ACME SRL", None, None))
        self.assertEqual(filas["00009-00000001"][15], "Validada")
        self.assertIsNotNone(filas["00009-00000001"][13])

    def test_formulas_se_exportan_como_texto(self):
        crear_remito(crear_hoja(self.empresa, "ER-F", HOY), "00009-00000010", cliente="=HYPERLINK(\"http://x\")")
        qs = remitos_de_control(self.empresa, FiltrosControl(fisico=FISICO_TODOS, q="00009-00000010"), hoy=HOY)
        ws = self.libro(exportar_remitos_excel(qs, self.empresa, hoy=HOY, titulo="T", filtros_texto="x"))
        celda = ws.cell(row=6, column=3)
        self.assertEqual(celda.data_type, "s")

    def test_sin_n_mas_uno(self):
        def consultas():
            qs = remitos_de_control(self.empresa, FiltrosControl(fisico=FISICO_TODOS), hoy=HOY)
            with CaptureQueriesContext(connection) as ctx:
                exportar_remitos_excel(qs, self.empresa, hoy=HOY, titulo="T", filtros_texto="x")
            return len(ctx)

        antes = consultas()
        hoja = crear_hoja(self.empresa, "ER-M", HOY)
        for i in range(40):
            crear_remito(hoja, f"00009-2{i:07d}", recibido_el=HOY)
        self.assertEqual(consultas(), antes)

    def test_vista_aplica_filtros_permisos_y_empresa(self):
        otra = crear_empresa("beta")
        crear_remito(crear_hoja(otra, "ER-O", HOY), "00009-00000077")
        jefe = crear_usuario("jefe1", "jefe", self.empresa)
        self.client.force_login(jefe)
        resp = self.client.get("/panel/control/exportar/", {"fisico": "pendientes", "sucursal": "TUCUMAN"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("spreadsheetml", resp["Content-Type"])
        ws = self.libro(resp.content)
        self.assertEqual([r[1].value for r in ws.iter_rows(min_row=6)], ["00009-00000002"])
        # sin permisos -> redirige
        self.client.force_login(crear_usuario("ventas1", "ventas", self.empresa))
        self.assertEqual(self.client.get("/panel/control/exportar/").status_code, 302)
        self.client.logout()
        self.assertEqual(self.client.get("/panel/control/exportar/").status_code, 302)


class NotaVentaYBandejaTests(TestCase):
    def setUp(self):
        self.empresa = crear_empresa(erp_identifier="pharma")

    def test_erp_trae_nota_de_venta(self):
        parsed = build_parsed_from_erp_rows([fila(NotaVenta="NV0010051671"), fila("22222222-2222-4222-8222-222222222222", "00009-00028316")])
        self.assertEqual([r.nota_venta for r in parsed["remitos"]], ["NV0010051671", ""])

    def test_pdf_o_csv_no_pisan_la_nota_de_venta_cargada(self):
        parsed = build_parsed_from_erp_rows([fila(NotaVenta="NV0010051671")])
        hoja = _import_parsed_hoja(parsed, None, self.empresa)
        self.assertEqual(Remito.objects.get(hoja_ruta=hoja).nota_venta, "NV0010051671")
        parsed["remitos"] = [RemitoData(remito_uid=parsed["remitos"][0].remito_uid, numero="00009-00028315", cliente="CLIENTE SA", direccion="CALLE 123")]
        _import_parsed_hoja(parsed, None, self.empresa)
        self.assertEqual(Remito.objects.get(hoja_ruta=hoja).nota_venta, "NV0010051671")
        # un valor nuevo del ERP si actualiza
        parsed["remitos"][0].nota_venta = "NV0010051999"
        _import_parsed_hoja(parsed, None, self.empresa)
        self.assertEqual(Remito.objects.get(hoja_ruta=hoja).nota_venta, "NV0010051999")

    def test_bandeja_muestra_nv_transporte_y_busca_por_nv(self):
        dataset(self.empresa)
        self.client.force_login(crear_usuario("jefe1", "jefe", self.empresa))
        resp = self.client.get("/panel/control/", {"fisico": "todos"})
        self.assertContains(resp, "NV002")
        self.assertContains(resp, "ACME SRL")
        self.assertContains(resp, ">Propio</span>")
        self.assertContains(resp, ">Tercero</span>")
        self.assertContains(resp, "Exportar Excel")
        resp = self.client.get("/panel/control/", {"fisico": "todos", "q": "NV002"})
        self.assertEqual(resp.context["total"], 1)
        fila_ = armar_fila(remitos_de_control(self.empresa, FiltrosControl(fisico=FISICO_TODOS, q="NV002"), hoy=HOY).get(), self.empresa, HOY)
        self.assertEqual(fila_["fecha_limite"], HOY - timedelta(days=8))


class TorreVistaTests(TestCase):
    def setUp(self):
        self.empresa = crear_empresa()
        hoy = timezone.localdate()
        hoja = crear_hoja(self.empresa, "ER-T", hoy - timedelta(days=3), transporte_tipo="Transporte Propio", sucursal="TUCUMAN")
        crear_remito(hoja, "00009-00000001")
        crear_remito(hoja, "00009-00000002", recibido_el=hoy, validada=True)
        self.users = {rol: crear_usuario(rol, rol, self.empresa) for rol in ("jefe", "deposito", "ventas")}

    def test_roles_y_permiso_sembrado(self):
        self.assertTrue(RoleDefinition.permission_map("jefe")["can_ver_torre"])
        self.assertFalse(RoleDefinition.permission_map("deposito")["can_ver_torre"])

    def test_solo_jefe_y_superusuario(self):
        for rol, esperado in (("jefe", 200), ("deposito", 302), ("ventas", 302)):
            self.client.force_login(self.users[rol])
            self.assertEqual(self.client.get("/panel/control/torre/").status_code, esperado, rol)
            self.assertEqual(self.client.get("/panel/control/torre/exportar/").status_code, esperado, rol)
        self.client.force_login(User.objects.create_superuser("root", "r@r.com", "x"))
        self.assertEqual(self.client.get("/panel/control/torre/").status_code, 200)
        self.client.logout()
        self.assertEqual(self.client.get("/panel/control/torre/").status_code, 302)

    def test_pantalla_y_exportacion(self):
        self.client.force_login(self.users["jefe"])
        resp = self.client.get("/panel/control/torre/")
        self.assertContains(resp, "Torre de control de conformados")
        self.assertContains(resp, "window.print()")
        self.assertEqual(resp.context["torre"]["kpis"]["total"], 2)
        # filtros invalidos no dan 500
        self.assertEqual(self.client.get("/panel/control/torre/", {"desde": "x", "transporte": "y", "fisico": "z"}).status_code, 200)
        resp = self.client.get("/panel/control/torre/exportar/", {"transporte": "propio"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(list(load_workbook(BytesIO(resp.content)).active.iter_rows(min_row=6))), 2)

    def test_acceso_desde_panel_home(self):
        self.client.force_login(self.users["jefe"])
        self.assertContains(self.client.get("/panel/"), "/panel/control/torre/")
        self.client.force_login(self.users["deposito"])
        self.assertNotContains(self.client.get("/panel/"), "/panel/control/torre/")
        self.client.force_login(self.users["jefe"])
        self.assertContains(self.client.get("/panel/permisos/"), "Torre de control")
