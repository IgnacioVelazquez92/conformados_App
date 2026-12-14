import uuid
from datetime import date, datetime, timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from tracking.models import Empresa, Evidencia, EventoTrazabilidad, HojaRuta, Remito, RoleDefinition, UserProfile
from tracking.services.control_conformados import (
    ALERTA_CONSULTAR,
    ALERTA_EN_PLAZO,
    ALERTA_NINGUNA,
    ALERTA_SIN_CONFORMAR,
    DIGITAL_SIN_EVIDENCIA,
    FISICO_PENDIENTES,
    FISICO_RECIBIDOS,
    FISICO_TODOS,
    ControlConformadosError,
    FiltrosControl,
    armar_fila,
    buscar_remito_en_empresa,
    calcular_alerta,
    dias_transcurridos,
    fecha_limite,
    marcar_recepcion_fisica,
    remitos_de_control,
    revertir_recepcion_fisica,
)
from tracking.services.import_erp import build_parsed_from_erp_rows, import_hoja_desde_erp
from tracking.services.import_pdf import _import_parsed_hoja

HOY = date(2026, 12, 10)


class AlertaPuraTests(SimpleTestCase):
    def alerta(self, despacho, recibido=False, dv=2, aviso=2):
        return calcular_alerta(fecha_despacho=despacho, recibido=recibido, hoy=HOY, dias_vencimiento=dv, dias_aviso=aviso)

    def test_fecha_limite(self):
        self.assertEqual(fecha_limite(date(2026, 12, 8), 2), date(2026, 12, 10))
        self.assertIsNone(fecha_limite(None, 2))

    def test_sin_conformar_si_limite_ya_paso(self):
        self.assertEqual(self.alerta(HOY - timedelta(days=3)), ALERTA_SIN_CONFORMAR)  # limite = ayer

    def test_limite_hoy_es_consultar_no_vencido(self):
        self.assertEqual(self.alerta(HOY - timedelta(days=2)), ALERTA_CONSULTAR)  # limite = hoy

    def test_consultar_dentro_del_aviso(self):
        self.assertEqual(self.alerta(HOY), ALERTA_CONSULTAR)  # limite = hoy+2, faltan 2 <= 2

    def test_en_plazo_fuera_del_aviso(self):
        self.assertEqual(self.alerta(HOY, dv=5, aviso=2), ALERTA_EN_PLAZO)  # faltan 5 > 2

    def test_parametros_distintos(self):
        # dv=5, aviso=1: despacho hace 3 dias -> limite en 2 dias -> en plazo; hace 4 -> limite en 1 -> consultar
        self.assertEqual(self.alerta(HOY - timedelta(days=3), dv=5, aviso=1), ALERTA_EN_PLAZO)
        self.assertEqual(self.alerta(HOY - timedelta(days=4), dv=5, aviso=1), ALERTA_CONSULTAR)
        self.assertEqual(self.alerta(HOY - timedelta(days=6), dv=5, aviso=1), ALERTA_SIN_CONFORMAR)
        # aviso=0: solo consulta el dia del limite
        self.assertEqual(self.alerta(HOY - timedelta(days=4), dv=5, aviso=0), ALERTA_EN_PLAZO)
        self.assertEqual(self.alerta(HOY - timedelta(days=5), dv=5, aviso=0), ALERTA_CONSULTAR)

    def test_con_recepcion_fisica_sin_alerta(self):
        self.assertEqual(self.alerta(HOY - timedelta(days=30), recibido=True), ALERTA_NINGUNA)

    def test_sin_fecha_de_despacho_en_plazo(self):
        self.assertEqual(self.alerta(None), ALERTA_EN_PLAZO)

    def test_dias_transcurridos(self):
        self.assertEqual(dias_transcurridos(date(2026, 12, 6), None, HOY), 4)
        recibido = timezone.make_aware(datetime(2026, 12, 8, 10, 0))
        self.assertEqual(dias_transcurridos(date(2026, 12, 6), recibido, HOY), 2)
        self.assertIsNone(dias_transcurridos(None, None, HOY))


def crear_empresa(code, **extra):
    return Empresa.objects.create(code=code, name=code.title(), slug=code, **extra)


def crear_hoja(empresa, nro="ER001", fecha=HOY, estado=HojaRuta.Estado.ABIERTA, **extra):
    return HojaRuta.objects.create(empresa=empresa, oid=uuid.uuid4(), nro_entrega=nro, fecha=fecha, estado=estado, **extra)


def crear_remito(hoja, numero="00009-00000001", **extra):
    return Remito.objects.create(
        hoja_ruta=hoja,
        empresa=hoja.empresa,
        remito_uid=str(uuid.uuid4()),
        numero=numero,
        cliente=extra.pop("cliente", "CLIENTE SA"),
        direccion="CALLE 1",
        **extra,
    )


def crear_evidencia(remito, estado=Evidencia.EstadoValidacion.PENDIENTE):
    return Evidencia.objects.create(
        hoja_ruta=remito.hoja_ruta, empresa=remito.empresa, remito=remito, canal="logistica", archivo="conformados/t/x.jpg", estado_validacion=estado
    )


def crear_usuario(username, rol, empresa):
    user = User.objects.create_user(username=username, password="x")
    profile = UserProfile.objects.create(user=user, rol=rol, empresa_principal=empresa)
    profile.empresas.set([empresa])
    return user


class BandejaServicioTests(TestCase):
    def setUp(self):
        self.empresa = crear_empresa("alfa")
        self.otra = crear_empresa("beta")

    def numeros(self, filtros, empresa=None):
        return [r.numero for r in remitos_de_control(empresa or self.empresa, filtros, hoy=HOY)]

    def test_muestra_todos_los_remitos_sin_restringir_a_conformados_y_excluye_anuladas(self):
        hoja = crear_hoja(self.empresa)
        crear_remito(hoja, "00009-00000001")
        con_ev = crear_remito(hoja, "00009-00000002")
        crear_evidencia(con_ev)
        anulada = crear_hoja(self.empresa, "ER002", estado=HojaRuta.Estado.ANULADA)
        crear_remito(anulada, "00009-00000003")
        cerrada = crear_hoja(self.empresa, "ER003", estado=HojaRuta.Estado.CERRADA)
        crear_remito(cerrada, "00009-00000004")
        self.assertEqual(sorted(self.numeros(FiltrosControl(fisico=FISICO_TODOS))), ["00009-00000001", "00009-00000002", "00009-00000004"])

    def test_default_pendientes_y_recibidos(self):
        hoja = crear_hoja(self.empresa)
        r1 = crear_remito(hoja, "00009-00000001")
        crear_remito(hoja, "00009-00000002")
        user = crear_usuario("u1", "deposito", self.empresa)
        marcar_recepcion_fisica(remito=r1, user=user)
        self.assertEqual(self.numeros(FiltrosControl()), ["00009-00000002"])
        self.assertEqual(self.numeros(FiltrosControl(fisico=FISICO_RECIBIDOS)), ["00009-00000001"])

    def test_aislamiento_por_empresa(self):
        crear_remito(crear_hoja(self.empresa), "00009-00000001")
        crear_remito(crear_hoja(self.otra, "ER900"), "00009-00000999")
        self.assertEqual(self.numeros(FiltrosControl(fisico=FISICO_TODOS)), ["00009-00000001"])
        self.assertEqual(self.numeros(FiltrosControl(fisico=FISICO_TODOS), self.otra), ["00009-00000999"])
        remito, _ = buscar_remito_en_empresa(self.empresa, numero="00009-00000999")
        self.assertIsNone(remito)

    def test_filtro_alerta_coincide_con_regla_pura(self):
        # Para cada despacho posible, el filtro SQL debe devolver exactamente lo que dice calcular_alerta.
        self.empresa.dias_vencimiento_conformado = 3
        self.empresa.dias_aviso_consulta = 1
        self.empresa.save()
        esperado = {"vencido": set(), "por_vencer": set(), "en_plazo": set()}
        mapa = {ALERTA_SIN_CONFORMAR: "vencido", ALERTA_CONSULTAR: "por_vencer", ALERTA_EN_PLAZO: "en_plazo"}
        for i, delta in enumerate(range(-10, 6)):
            despacho = HOY + timedelta(days=delta)
            numero = f"00009-{i:08d}"
            crear_remito(crear_hoja(self.empresa, f"ER{i}", fecha=despacho), numero)
            alerta = calcular_alerta(fecha_despacho=despacho, recibido=False, hoy=HOY, dias_vencimiento=3, dias_aviso=1)
            esperado[mapa[alerta]].add(numero)
        for clave, valores in esperado.items():
            self.assertTrue(valores, clave)
            self.assertEqual(set(self.numeros(FiltrosControl(fisico=FISICO_TODOS, alerta=clave))), valores, clave)

    def test_recibidos_no_aparecen_en_filtros_de_alerta(self):
        hoja = crear_hoja(self.empresa, fecha=HOY - timedelta(days=10))
        remito = crear_remito(hoja)
        marcar_recepcion_fisica(remito=remito, user=crear_usuario("u1", "deposito", self.empresa))
        self.assertEqual(self.numeros(FiltrosControl(fisico=FISICO_TODOS, alerta="vencido")), [])

    def test_estado_digital_usa_la_evidencia_mas_relevante(self):
        hoja = crear_hoja(self.empresa)
        sin = crear_remito(hoja, "00009-00000001")
        rech = crear_remito(hoja, "00009-00000002")
        mixto = crear_remito(hoja, "00009-00000003")
        crear_evidencia(rech, Evidencia.EstadoValidacion.RECHAZADA)
        crear_evidencia(mixto, Evidencia.EstadoValidacion.RECHAZADA)
        crear_evidencia(mixto, Evidencia.EstadoValidacion.VALIDADA)
        todos = FiltrosControl(fisico=FISICO_TODOS)
        self.assertEqual(self.numeros(FiltrosControl(fisico=FISICO_TODOS, digital=DIGITAL_SIN_EVIDENCIA)), [sin.numero])
        self.assertEqual(self.numeros(FiltrosControl(fisico=FISICO_TODOS, digital="rechazada")), [rech.numero])
        self.assertEqual(self.numeros(FiltrosControl(fisico=FISICO_TODOS, digital="validada")), [mixto.numero])
        filas = {r.numero: armar_fila(r, self.empresa, HOY) for r in remitos_de_control(self.empresa, todos, hoy=HOY)}
        self.assertEqual(filas[mixto.numero]["digital"], "validada")
        self.assertEqual(filas[sin.numero]["digital"], DIGITAL_SIN_EVIDENCIA)
        self.assertIsNone(filas[sin.numero]["digital_evidencia_id"])
        self.assertIsNotNone(filas[mixto.numero]["digital_evidencia_id"])

    def test_sucursal_y_busqueda(self):
        h1 = crear_hoja(self.empresa, "ER100", sucursal="TUCUMAN", transporte_tipo="Transporte Propio", chofer="PEREZ JUAN")
        h2 = crear_hoja(self.empresa, "ER200", sucursal="CORDOBA", chofer="LOPEZ")
        crear_remito(h1, "00009-00000001", cliente="ACME")
        crear_remito(h2, "00009-00000002", cliente="OTRO")
        t = dict(fisico=FISICO_TODOS)
        self.assertEqual(self.numeros(FiltrosControl(sucursal="CORDOBA", **t)), ["00009-00000002"])
        self.assertEqual(self.numeros(FiltrosControl(q="perez", **t)), ["00009-00000001"])
        self.assertEqual(self.numeros(FiltrosControl(q="ER200", **t)), ["00009-00000002"])
        self.assertEqual(self.numeros(FiltrosControl(q="acme", **t)), ["00009-00000001"])

    def test_filtros_invalidos_caen_a_default(self):
        f = FiltrosControl.desde_querydict({"fisico": "xx", "digital": "yy", "alerta": "zz"})
        self.assertEqual((f.fisico, f.digital, f.alerta), (FISICO_PENDIENTES, "", ""))


class RecepcionServicioTests(TestCase):
    def setUp(self):
        self.empresa = crear_empresa("alfa")
        self.remito = crear_remito(crear_hoja(self.empresa))
        self.user = crear_usuario("dep", "deposito", self.empresa)

    def test_idempotente_y_un_solo_evento(self):
        r, creada = marcar_recepcion_fisica(remito=self.remito, user=self.user, observacion="ok")
        self.assertTrue(creada)
        primera = r.recepcion_fisica_at
        otro = crear_usuario("otro", "jefe", self.empresa)
        r2, creada2 = marcar_recepcion_fisica(remito=self.remito, user=otro)
        self.assertFalse(creada2)
        self.assertEqual(r2.recepcion_fisica_at, primera)
        self.assertEqual(r2.recepcion_fisica_por, self.user)
        self.assertEqual(EventoTrazabilidad.objects.filter(remito=self.remito, tipo=EventoTrazabilidad.Tipo.RECEPCION_FISICA).count(), 1)

    def test_no_modifica_conformado_digital(self):
        ev = crear_evidencia(self.remito)
        estado_remito = self.remito.estado
        marcar_recepcion_fisica(remito=self.remito, user=self.user)
        ev.refresh_from_db()
        self.remito.refresh_from_db()
        self.assertEqual(ev.estado_validacion, Evidencia.EstadoValidacion.PENDIENTE)
        self.assertEqual(self.remito.estado, estado_remito)

    def test_reversion_requiere_motivo_y_deja_evento(self):
        marcar_recepcion_fisica(remito=self.remito, user=self.user)
        with self.assertRaises(ControlConformadosError):
            revertir_recepcion_fisica(remito=self.remito, user=self.user, motivo="  ")
        revertir_recepcion_fisica(remito=self.remito, user=self.user, motivo="error de escaneo")
        self.remito.refresh_from_db()
        self.assertIsNone(self.remito.recepcion_fisica_at)
        self.assertIsNone(self.remito.recepcion_fisica_por)
        self.assertTrue(EventoTrazabilidad.objects.filter(remito=self.remito, tipo=EventoTrazabilidad.Tipo.REVERSION_RECEPCION).exists())
        with self.assertRaises(ControlConformadosError):
            revertir_recepcion_fisica(remito=self.remito, user=self.user, motivo="otra vez")

    def test_buscar_por_numero_y_por_uid_prefiere_pendiente(self):
        vieja = crear_hoja(self.empresa, "ER000", fecha=HOY - timedelta(days=5))
        duplicado = crear_remito(vieja, self.remito.numero)
        marcar_recepcion_fisica(remito=self.remito, user=self.user)  # el de la hoja reciente ya esta recibido
        encontrado, n = buscar_remito_en_empresa(self.empresa, numero=self.remito.numero)
        self.assertEqual((encontrado.pk, n), (duplicado.pk, 2))
        por_uid, _ = buscar_remito_en_empresa(self.empresa, remito_uid=self.remito.remito_uid.upper())
        self.assertEqual(por_uid.pk, self.remito.pk)


class PermisosVistasTests(TestCase):
    def setUp(self):
        self.empresa = crear_empresa("alfa")
        self.otra = crear_empresa("beta")
        self.hoja = crear_hoja(self.empresa)
        self.remito = crear_remito(self.hoja, "00009-00022221")
        self.users = {rol: crear_usuario(rol, rol, self.empresa) for rol in ("deposito", "jefe", "ventas", "otro")}

    def login(self, rol):
        self.client.force_login(self.users[rol])

    def test_roles_sembrados_por_migracion(self):
        self.assertTrue(RoleDefinition.permission_map("deposito")["can_recepcion_fisica"])
        self.assertTrue(RoleDefinition.permission_map("jefe")["can_recepcion_fisica"])
        self.assertFalse(RoleDefinition.permission_map("ventas")["can_recepcion_fisica"])
        self.assertFalse(RoleDefinition.permission_map("otro")["can_recepcion_fisica"])

    def test_acceso_a_bandeja_y_ruta_retirada_de_recepcion(self):
        for rol, ok in (("deposito", True), ("jefe", True), ("ventas", False), ("otro", False)):
            self.login(rol)
            self.assertEqual(self.client.get("/panel/control/").status_code, 200 if ok else 302, rol)
            # La pantalla de recepcion se eliminó: queda un redirect a la bandeja para no romper links.
            resp = self.client.get("/panel/control/recepcion/")
            self.assertEqual((resp.status_code, resp["Location"]), (302, "/panel/control/"), rol)

    def test_anonimo_redirige_a_login(self):
        self.assertEqual(self.client.get("/panel/control/").status_code, 302)

    def test_auditor_sin_recepcion_ve_bandeja_pero_no_marca(self):
        RoleDefinition.objects.create(code="auditor", label="Auditor", can_audit_remitos=True)
        self.users["auditor"] = crear_usuario("auditor", "auditor", self.empresa)
        self.login("auditor")
        resp = self.client.get("/panel/control/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["total"], 1)  # los auditores sin escaneo ven todo
        self.assertFalse(resp.context["puede_marcar"])
        self.assertEqual(self.client.post("/panel/control/escanear/", {"codigo": "00009-00022221"}).status_code, 302)
        self.client.post(f"/panel/control/remitos/{self.remito.id}/salida/", {"fecha_posible_entrega": "2026-12-20"})
        self.client.post(f"/panel/control/remitos/{self.remito.id}/recibir/")
        self.remito.refresh_from_db()
        self.assertIsNone(self.remito.salida_at)
        self.assertIsNone(self.remito.recepcion_fisica_at)

    def escanear(self, codigo="0000900022221"):
        return self.client.post("/panel/control/escanear/", {"codigo": codigo}, follow=True)

    def confirmar_salida(self, fecha="2026-12-20"):
        return self.client.post(f"/panel/control/remitos/{self.remito.id}/salida/", {"fecha_posible_entrega": fecha}, follow=True)

    def confirmar_recepcion(self):
        return self.client.post(f"/panel/control/remitos/{self.remito.id}/recibir/", follow=True)

    def test_primer_escaneo_marca_salida_y_no_apaga_alertas(self):
        self.login("deposito")
        resp = self.escanear()
        self.assertEqual(resp.context["escaneo"]["etapa"], "salida")
        self.assertContains(resp, "SALIDA")
        self.confirmar_salida()
        self.remito.refresh_from_db()
        self.assertIsNotNone(self.remito.salida_at)
        self.assertEqual(self.remito.salida_por, self.users["deposito"])
        self.assertEqual(str(self.remito.fecha_posible_entrega), "2026-12-20")
        self.assertIsNone(self.remito.recepcion_fisica_at)  # la alerta SIN CONFORMAR sigue vigente
        self.assertEqual(EventoTrazabilidad.objects.filter(remito=self.remito, tipo="salida").count(), 1)
        self.assertEqual(EventoTrazabilidad.objects.filter(remito=self.remito, tipo="recepcion_fisica").count(), 0)

    def test_segundo_escaneo_recepciona_y_tercero_avisa(self):
        self.login("deposito")
        self.escanear()
        self.confirmar_salida()
        salida = Remito.objects.get(pk=self.remito.pk).salida_at
        resp = self.escanear()
        self.assertEqual(resp.context["escaneo"]["etapa"], "recepcion")
        self.assertContains(resp, "RECEPCIÓN DEL CONFORMADO")
        self.confirmar_recepcion()
        self.remito.refresh_from_db()
        self.assertIsNotNone(self.remito.recepcion_fisica_at)
        self.assertEqual(self.remito.salida_at, salida)
        primera = self.remito.recepcion_fisica_at
        resp = self.escanear()
        self.assertEqual(resp.context["escaneo"]["etapa"], "completo")
        self.assertContains(resp, "Ya fue marcado como recibido")
        marcar = self.confirmar_recepcion()
        self.assertContains(marcar, "ya fue marcado como recibido")
        self.remito.refresh_from_db()
        self.assertEqual(self.remito.recepcion_fisica_at, primera)
        self.assertEqual(EventoTrazabilidad.objects.filter(remito=self.remito, tipo="recepcion_fisica").count(), 1)
        self.assertEqual(EventoTrazabilidad.objects.filter(remito=self.remito, tipo="salida").count(), 1)

    def test_salida_repetida_no_remarca(self):
        self.login("deposito")
        self.escanear()
        self.confirmar_salida()
        resp = self.confirmar_salida("2026-12-25")
        self.assertContains(resp, "ya tiene la salida marcada")
        self.remito.refresh_from_db()
        self.assertEqual(str(self.remito.fecha_posible_entrega), "2026-12-20")
        self.assertEqual(EventoTrazabilidad.objects.filter(remito=self.remito, tipo="salida").count(), 1)

    def test_confirmar_sin_fecha_no_marca_salida(self):
        self.login("deposito")
        self.escanear()
        self.client.post(f"/panel/control/remitos/{self.remito.id}/salida/", {"fecha_posible_entrega": ""})
        self.remito.refresh_from_db()
        self.assertIsNone(self.remito.salida_at)

    def test_escaneo_por_qr_con_oid(self):
        self.login("jefe")
        resp = self.client.post("/panel/control/escanear/", {"codigo": f"https://x/{self.remito.remito_uid}"}, follow=True)
        self.assertEqual(resp.context["escaneo"]["remito"].pk, self.remito.pk)
        self.remito.refresh_from_db()
        self.assertIsNone(self.remito.recepcion_fisica_at)  # escanear solo filtra; marcar requiere confirmar

    def test_no_encontrado_y_formato_invalido_no_dan_500(self):
        self.login("deposito")
        resp = self.client.post("/panel/control/escanear/", {"codigo": "00009-99999999"}, follow=True)
        self.assertContains(resp, "Importá primero")
        for codigo in ("123", ""):
            resp = self.client.post("/panel/control/escanear/", {"codigo": codigo}, follow=True)
            self.assertEqual(resp.status_code, 200)
            self.assertIsNone(resp.context["escaneo"])

    def test_escaneo_no_encuentra_remito_de_otra_empresa(self):
        ajeno = crear_remito(crear_hoja(self.otra, "ER900"), "00009-00077777")
        self.login("deposito")
        resp = self.client.post("/panel/control/escanear/", {"codigo": "00009-00077777"}, follow=True)
        self.assertContains(resp, "Importá primero")
        self.client.post(f"/panel/control/remitos/{ajeno.id}/recibir/", {"fecha_posible_entrega": "2026-12-20"})
        ajeno.refresh_from_db()
        self.assertIsNone(ajeno.recepcion_fisica_at)

    def test_reversion_solo_jefe(self):
        marcar_recepcion_fisica(remito=self.remito, user=self.users["deposito"])
        self.login("deposito")
        self.client.post(f"/panel/control/remitos/{self.remito.id}/revertir/", {"motivo": "x"})
        self.remito.refresh_from_db()
        self.assertIsNotNone(self.remito.recepcion_fisica_at)
        self.login("jefe")
        self.client.post(f"/panel/control/remitos/{self.remito.id}/revertir/", {"motivo": "escaneo equivocado"})
        self.remito.refresh_from_db()
        self.assertIsNone(self.remito.recepcion_fisica_at)

    def test_marcar_solo_remitos_visibles_para_usuario_comun(self):
        # Sin haberlo escaneado, el deposito no puede operar un remito ajeno; el jefe si.
        self.login("deposito")
        self.client.post(f"/panel/control/remitos/{self.remito.id}/salida/", {"fecha_posible_entrega": "2026-12-20"})
        self.remito.refresh_from_db()
        self.assertIsNone(self.remito.salida_at)
        self.login("jefe")
        self.client.post(f"/panel/control/remitos/{self.remito.id}/salida/", {"fecha_posible_entrega": "2026-12-20"})
        self.remito.refresh_from_db()
        self.assertIsNotNone(self.remito.salida_at)

    def test_ver_conformado_digital_solo_lectura_para_recepcion_fisica(self):
        ev = crear_evidencia(self.remito)
        for rol, esperado in (("deposito", 404), ("jefe", 404), ("ventas", 302), ("otro", 302)):  # 404 = permitido, archivo inexistente en test
            self.login(rol)
            self.assertEqual(self.client.get(f"/panel/evidencias/{ev.id}/descargar/").status_code, esperado, rol)
        # el deposito NO puede validar ni auditar
        self.login("deposito")
        self.assertEqual(self.client.get(f"/panel/auditoria/remitos/{self.remito.id}/").status_code, 302)
        self.client.post(f"/panel/evidencias/{ev.id}/validar/", {"estado": "validada"})
        ev.refresh_from_db()
        self.assertEqual(ev.estado_validacion, Evidencia.EstadoValidacion.PENDIENTE)

    def test_panel_home_muestra_accesos_segun_permiso(self):
        self.login("deposito")
        self.assertContains(self.client.get("/panel/"), "Escanear remitos")
        self.login("ventas")
        self.assertNotContains(self.client.get("/panel/"), "/panel/control/")


FILA_ERP = {
    "OidEntregaReparto": "66D4FF99-0081-4D15-B04D-37B51C26DBAE",
    "NumeroEntregaReparto": "ER0010017635",
    "FechaEntregaReparto": "2026-12-05T10:30:00",
    "TipoTransporte": "Transporte Propio",
    "Flete": "CAMION 1",
    "Chofer": "PEREZ JUAN",
    "Acompaniante": None,
    "TransporteTercero": None,
    "Sucursal": "TUCUMAN",
    "Deposito": "Centro de Distribución",
    "OidRemitoFiscal": "11111111-1111-4111-8111-111111111111",
    "NumeroRemito": "00009-00028315",
    "Cliente": "CLIENTE SA",
    "SubCliente": None,
    "ObservacionesRemito": None,
    "Direccion": "CALLE 123",
    "FechaRemito": "2026-12-04T08:00:00",
}


class ImportSucursalDepositoTests(TestCase):
    def setUp(self):
        self.empresa = crear_empresa("alfa", erp_identifier="pharma")

    def test_api_trae_y_guarda_sucursal_y_deposito(self):
        parsed = build_parsed_from_erp_rows([FILA_ERP])
        self.assertEqual((parsed["sucursal"], parsed["deposito"]), ("TUCUMAN", "Centro de Distribución"))
        with mock.patch("tracking.services.import_erp.buscar_hoja_por_numero", return_value=[FILA_ERP]):
            hoja = import_hoja_desde_erp(self.empresa, "ER0010017635")
        self.assertEqual((hoja.sucursal, hoja.deposito), ("TUCUMAN", "Centro de Distribución"))

    def test_sucursal_ausente_en_api_queda_vacia(self):
        parsed = build_parsed_from_erp_rows([dict(FILA_ERP, Sucursal=None, Deposito=None)])
        self.assertEqual((parsed["sucursal"], parsed["deposito"]), ("", ""))

    def test_pdf_csv_sin_claves_no_rompe_ni_pisa_valores_cargados(self):
        with mock.patch("tracking.services.import_erp.buscar_hoja_por_numero", return_value=[FILA_ERP]):
            hoja = import_hoja_desde_erp(self.empresa, "ER0010017635")
        parsed = build_parsed_from_erp_rows([FILA_ERP])
        del parsed["sucursal"], parsed["deposito"]  # el parsed de PDF/CSV no trae estas claves
        hoja2 = _import_parsed_hoja(parsed, None, self.empresa, origen="archivo")
        self.assertEqual(hoja2.pk, hoja.pk)
        self.assertEqual((hoja2.sucursal, hoja2.deposito), ("TUCUMAN", "Centro de Distribución"))
        parsed_vacio = build_parsed_from_erp_rows([dict(FILA_ERP, Sucursal=None, Deposito=None)])
        hoja3 = _import_parsed_hoja(parsed_vacio, None, self.empresa)
        self.assertEqual(hoja3.sucursal, "TUCUMAN")

    def test_reimportar_conserva_recepcion_fisica(self):
        with mock.patch("tracking.services.import_erp.buscar_hoja_por_numero", return_value=[FILA_ERP]):
            hoja = import_hoja_desde_erp(self.empresa, "ER0010017635")
            remito = hoja.remitos.get()
            marcar_recepcion_fisica(remito=remito, user=crear_usuario("dep", "deposito", self.empresa))
            import_hoja_desde_erp(self.empresa, "ER0010017635")
        remito.refresh_from_db()
        self.assertIsNotNone(remito.recepcion_fisica_at)
