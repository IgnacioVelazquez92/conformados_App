import io
import json
import os
import unittest
import urllib.error
from unittest import mock

from tracking.services import erp_client
from tracking.services.erp_client import (
    ErpApiAuthError,
    ErpApiConfigError,
    ErpApiError,
    ErpApiQueryError,
    ErpApiUnavailableError,
    ejecutar_sql,
)
from tracking.services.erp_queries import buscar_hoja_por_numero, normalizar_numero_hoja

URLOPEN = "tracking.services.erp_client.urllib.request.urlopen"
ENV = {"API_KEY_GRIBA": "clave-de-prueba", "ERP_API_BASE_URL": "https://erp.test"}


class FakeResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def http_error(code, payload):
    return urllib.error.HTTPError("https://erp.test", code, "err", {}, io.BytesIO(json.dumps(payload).encode("utf-8")))


@mock.patch.dict(os.environ, ENV, clear=True)
class EjecutarSqlTests(unittest.TestCase):
    def test_devuelve_filas_como_dicts_y_acentos(self):
        payload = {"columnas": ["Nombre"], "filas": [["CENTRO DEL RI\u00d1ON SRL"]], "cantidad": 1, "truncado": False}
        with mock.patch(URLOPEN, return_value=FakeResponse(payload)) as urlopen:
            result = ejecutar_sql("pharma", "SELECT 1")
        self.assertEqual(result.as_dicts(), [{"Nombre": "CENTRO DEL RI\u00d1ON SRL"}])
        request = urlopen.call_args[0][0]
        self.assertEqual(request.full_url, "https://erp.test/api/pharma/sql/")
        self.assertEqual(request.get_header("Authorization"), "Api-Key clave-de-prueba")

    def test_sin_api_key_falla_antes_de_llamar(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch(URLOPEN) as urlopen:
            with self.assertRaises(ErpApiConfigError):
                ejecutar_sql("pharma", "SELECT 1")
        urlopen.assert_not_called()

    def test_tenant_invalido(self):
        for tenant in ("", "pharma/../x", "PH ARMA", "a" * 50):
            with self.assertRaises(ErpApiConfigError):
                ejecutar_sql(tenant, "SELECT 1")

    def test_401_y_403_son_errores_de_auth(self):
        for code in (401, 403):
            with mock.patch(URLOPEN, side_effect=http_error(code, {"detail": "no"})):
                with self.assertRaises(ErpApiAuthError):
                    ejecutar_sql("pharma", "SELECT 1")

    def test_400_con_login_timeout_es_no_disponible(self):
        body = ["Error al ejecutar la query: ('HYT00', '[HYT00] Login timeout expired (0) (SQLDriverConnect)')"]
        with mock.patch(URLOPEN, side_effect=http_error(400, body)):
            with self.assertRaises(ErpApiUnavailableError):
                ejecutar_sql("pharma", "SELECT 1")

    def test_400_de_sql_invalido_es_error_de_query(self):
        with mock.patch(URLOPEN, side_effect=http_error(400, ["Invalid column name 'x'"])):
            with self.assertRaises(ErpApiQueryError):
                ejecutar_sql("pharma", "SELECT x")

    def test_5xx_y_red_son_no_disponible(self):
        with mock.patch(URLOPEN, side_effect=http_error(502, {"detail": "bad gateway"})):
            with self.assertRaises(ErpApiUnavailableError):
                ejecutar_sql("pharma", "SELECT 1")
        with mock.patch(URLOPEN, side_effect=urllib.error.URLError("sin red")):
            with self.assertRaises(ErpApiUnavailableError):
                ejecutar_sql("pharma", "SELECT 1")
        with mock.patch(URLOPEN, side_effect=TimeoutError()):
            with self.assertRaises(ErpApiUnavailableError):
                ejecutar_sql("pharma", "SELECT 1")

    def test_respuesta_inesperada(self):
        with mock.patch(URLOPEN, return_value=FakeResponse({"otra": "cosa"})):
            with self.assertRaises(ErpApiError):
                ejecutar_sql("pharma", "SELECT 1")

    def test_la_api_key_no_aparece_en_los_errores(self):
        with mock.patch(URLOPEN, side_effect=http_error(403, {"detail": "x"})):
            with self.assertRaises(ErpApiAuthError) as ctx:
                ejecutar_sql("pharma", "SELECT 1")
        self.assertNotIn("clave-de-prueba", str(ctx.exception))


@mock.patch.dict(os.environ, ENV, clear=True)
class ConsultasTests(unittest.TestCase):
    def test_normaliza_numero(self):
        self.assertEqual(normalizar_numero_hoja(" er0010017635 "), "ER0010017635")

    def test_rechaza_numeros_peligrosos(self):
        for numero in ("", "ER12", "ER001'; DROP TABLE x;--", "XX0010017635", "ER001 0017635", "ER0010017635'"):
            with self.assertRaises(ErpApiQueryError):
                normalizar_numero_hoja(numero)

    def test_buscar_hoja_arma_el_sql_con_el_numero(self):
        payload = {"columnas": ["NumeroRemito"], "filas": [["00009-00028315"]], "truncado": False}
        with mock.patch(URLOPEN, return_value=FakeResponse(payload)) as urlopen:
            filas = buscar_hoja_por_numero("pharma", "er0010017635")
        self.assertEqual(filas, [{"NumeroRemito": "00009-00028315"}])
        sql = urlopen.call_args[0][0].data.decode("utf-8")
        self.assertIn("er.Numero = 'ER0010017635'", sql)
        self.assertIn("er.GCRecord IS NULL", sql)

    def test_buscar_hoja_no_llama_a_la_api_con_numero_invalido(self):
        with mock.patch(URLOPEN) as urlopen:
            with self.assertRaises(ErpApiQueryError):
                buscar_hoja_por_numero("pharma", "ER1'--")
        urlopen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
