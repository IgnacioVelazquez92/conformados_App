from datetime import date
from io import StringIO

from django.core.management import CommandError, call_command
from django.test import TestCase

from tracking.models import EventoTrazabilidad, HojaRuta, Remito
from tracking.services.control_conformados import marcar_recepcion_fisica, marcar_salida, registrar_fecha_posible_entrega
from tracking.tests.test_control_conformados import crear_empresa, crear_evidencia, crear_hoja, crear_remito, crear_usuario

FECHA = date(2026, 12, 20)


def evento_importacion(hoja, usuario, remito="00009-00000001"):
    EventoTrazabilidad.objects.create(
        hoja_ruta=hoja,
        empresa=hoja.empresa,
        tipo="importacion",
        detalle=f"Hoja importada desde el ERP (importacion automatica al escanear el remito {remito}, usuario {usuario}) con 1 remitos.",
    )


class LimpiarUsuarioTests(TestCase):
    def setUp(self):
        self.empresa = crear_empresa("alfa")
        self.alobo = crear_usuario("alobo", "deposito", self.empresa)
        self.alobo2 = crear_usuario("alobo2", "deposito", self.empresa)
        # Hoja que ya existia (otra fuente) con remitos tocados por alobo y por alobo2.
        self.hoja = crear_hoja(self.empresa, "ER001")
        self.r1 = crear_remito(self.hoja, "00009-00000001")
        self.r2 = crear_remito(self.hoja, "00009-00000002")
        marcar_salida(remito=self.r1, user=self.alobo, fecha_posible_entrega=FECHA)
        marcar_recepcion_fisica(remito=self.r1, user=self.alobo)
        marcar_salida(remito=self.r2, user=self.alobo2, fecha_posible_entrega=FECHA)
        # Hoja candidata: importada solo por su escaneo, marcada solo por ella.
        self.cand = crear_hoja(self.empresa, "ER777")
        self.rc = crear_remito(self.cand, "00009-00000777")
        evento_importacion(self.cand, "alobo", "00009-00000777")
        marcar_salida(remito=self.rc, user=self.alobo, fecha_posible_entrega=FECHA)

    def correr(self, *args):
        out = StringIO()
        call_command("limpiar_usuario", "--usuario", "alobo", *args, stdout=out)
        return out.getvalue()

    def estado(self):
        return (
            HojaRuta.objects.count(),
            Remito.objects.count(),
            EventoTrazabilidad.objects.count(),
            list(Remito.objects.order_by("pk").values_list("salida_por_id", "recepcion_fisica_por_id", "fecha_posible_entrega")),
        )

    def test_dry_run_por_defecto_no_modifica_y_resume(self):
        antes = self.estado()
        salida = self.correr()
        self.assertEqual(self.estado(), antes)
        self.assertIn("DRY-RUN", salida)
        self.assertIn("ER777", salida)
        self.correr("--empresa", "alfa")
        self.assertEqual(self.estado(), antes)

    def test_aplicar_revierte_marcas_borra_solo_sus_eventos_y_hoja_candidata(self):
        salida = self.correr("--aplicar")
        self.assertIn("APLICADO", salida)
        self.r1.refresh_from_db()
        self.assertEqual((self.r1.salida_at, self.r1.salida_por, self.r1.recepcion_fisica_at, self.r1.fecha_posible_entrega), (None, None, None, None))
        self.assertEqual((self.r1.salida_obs, self.r1.recepcion_fisica_obs), ("", ""))
        # Lo de alobo2 queda intacto (marcas, fecha y eventos), aunque su nombre contenga "alobo".
        self.r2.refresh_from_db()
        self.assertEqual((self.r2.salida_por, self.r2.fecha_posible_entrega), (self.alobo2, FECHA))
        detalles = list(EventoTrazabilidad.objects.filter(remito=self.r2).values_list("detalle", flat=True))
        self.assertTrue(any("alobo2" in d for d in detalles))
        self.assertEqual(EventoTrazabilidad.objects.filter(remito=self.r2).count(), 2)  # salida + fecha
        self.assertFalse(EventoTrazabilidad.objects.filter(remito=self.r1).exists())
        # Hoja candidata borrada con sus remitos y eventos; la cuenta sigue.
        self.assertFalse(HojaRuta.objects.filter(nro_entrega="ER777").exists())
        self.assertFalse(Remito.objects.filter(pk=self.rc.pk).exists())
        self.assertTrue(HojaRuta.objects.filter(nro_entrega="ER001").exists())
        self.assertTrue(self.alobo.__class__.objects.filter(username="alobo").exists())

    def test_hoja_con_evidencia_no_se_borra(self):
        crear_evidencia(self.rc)
        salida = self.correr("--aplicar")
        self.assertTrue(HojaRuta.objects.filter(nro_entrega="ER777").exists())
        self.assertIn("ER777: tiene evidencias", salida)
        self.assertIn("conformados/t/x.jpg", salida)  # ruta del bucket para revisar a mano
        self.rc.refresh_from_db()
        self.assertIsNone(self.rc.salida_por)  # igual se limpian sus marcas

    def test_eventos_con_formato_viejo_salida_fisica_tambien_se_borran(self):
        for tipo, texto in (("recepcion_fisica", "Salida fisica marcada por alobo."), ("reversion_recepcion", "Salida fisica revertida por alobo (marcada por alobo el 12/12/2026 10:00). Motivo: x")):
            EventoTrazabilidad.objects.create(hoja_ruta=self.hoja, empresa=self.empresa, remito=self.r1, tipo=tipo, detalle=texto)
        EventoTrazabilidad.objects.create(hoja_ruta=self.hoja, empresa=self.empresa, remito=self.r2, tipo="recepcion_fisica", detalle="Salida fisica marcada por alobo2.")
        self.correr("--aplicar")
        self.assertFalse(EventoTrazabilidad.objects.filter(remito=self.r1).exists())
        self.assertTrue(EventoTrazabilidad.objects.filter(remito=self.r2, detalle="Salida fisica marcada por alobo2.").exists())

    def test_hoja_con_actividad_de_otro_no_se_borra(self):
        otro = crear_remito(self.cand, "00009-00000778")
        marcar_salida(remito=otro, user=self.alobo2, fecha_posible_entrega=FECHA)
        salida = self.correr("--aplicar")
        self.assertTrue(HojaRuta.objects.filter(nro_entrega="ER777").exists())
        self.assertIn("ER777", salida)
        otro.refresh_from_db()
        self.assertEqual(otro.salida_por, self.alobo2)

    def test_hoja_importada_por_otro_usuario_o_ya_existente_no_se_borra(self):
        h = crear_hoja(self.empresa, "ER888")
        evento_importacion(h, "alobo2")  # su username contiene "alobo" pero no es el
        h2 = crear_hoja(self.empresa, "ER889")
        evento_importacion(h2, "alobo")
        EventoTrazabilidad.objects.create(hoja_ruta=h2, empresa=self.empresa, tipo="importacion", detalle="Hoja importada desde PDF.")
        self.correr("--aplicar")
        self.assertTrue(HojaRuta.objects.filter(nro_entrega__in=["ER888", "ER889"]).count() == 2)

    def test_fecha_editada_por_otro_se_conserva(self):
        registrar_fecha_posible_entrega(remito=self.r1, user=self.alobo2, fecha=date(2026, 12, 30))
        salida = self.correr("--aplicar")
        self.r1.refresh_from_db()
        self.assertEqual(self.r1.fecha_posible_entrega, date(2026, 12, 30))
        self.assertIn("00009-00000001", salida)
        self.assertIsNone(self.r1.salida_por)

    def test_usuario_inexistente_error_claro(self):
        with self.assertRaisesMessage(CommandError, "no existe"):
            call_command("limpiar_usuario", "--usuario", "nadie", stdout=StringIO())
