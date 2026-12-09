"""Servidor de demo en loopback. Todo se pierde al cerrar; nunca carga .env ni Railway."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.emulator"


def main():
    import django
    django.setup()
    from django.core.management import call_command
    from django.core.wsgi import get_wsgi_application
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from wsgiref.simple_server import make_server
    from tracking.models import Empresa
    from tracking.services import erp_queries
    from tracking.services.erp_client import SqlResult
    from tracking.services.import_erp import build_parsed_from_erp_rows
    from tracking.services.import_pdf import _import_parsed_hoja
    from tracking.tests.test_import_erp import fila, HOJA_OID, R1, R2

    call_command("migrate", verbosity=0, interactive=False)
    # DB exclusiva en memoria; no hay conexion con una base compartida.
    Empresa.objects.update(active=False)
    empresa = Empresa.objects.create(code="DEMO", slug="demo", name="DEMO - datos de prueba", erp_identifier="demo")
    rows = [fila(R1, "00009-00028315", Cliente="DEMO - Cliente de prueba", EstadoEntregaReparto=2),
            fila(R2, "00009-00028316", Cliente="DEMO - Importacion al escanear", EstadoEntregaReparto=2)]

    def consulta_demo(tenant, sql, **kwargs):
        if tenant != "demo":
            raise ValueError("Solo se permite el tenant de demo.")
        if "FROM RemitoFacturacionFiscal rff" in sql:
            matched = [r for r in rows if r["OidRemitoFiscal"].lower() in sql.lower() or r["NumeroRemito"] in sql]
            data = [{key: r[key] for key in ("OidEntregaReparto", "NumeroEntregaReparto", "EstadoEntregaReparto", "FechaEntregaReparto", "OidRemitoFiscal", "NumeroRemito")} for r in matched]
        else:
            data = rows if "ER0010017635" in sql or HOJA_OID.lower() in sql.lower() else []
        columns = list(data[0]) if data else []
        return SqlResult(columns, [[r[c] for c in columns] for r in data])

    erp_queries.ejecutar_sql = consulta_demo
    _import_parsed_hoja(build_parsed_from_erp_rows(rows[:1]), None, empresa, origen="ERP SIMULADO - DEMO SIN VALIDEZ")
    create_sample_image()
    print("DEMO lista: http://127.0.0.1:8020/demo/", flush=True)
    print("Remitos: 00009-00028315 (local), 00009-00028316 (importacion simulada).", flush=True)
    # Un solo hilo conserva la misma conexion SQLite en memoria entre migracion y requests.
    application = StaticFilesHandler(get_wsgi_application())
    with make_server("127.0.0.1", 8020, application) as server:
        server.serve_forever()


def create_sample_image():
    import cv2
    import numpy as np
    canvas = np.full((1600, 1100, 3), 255, dtype=np.uint8)
    lines = ["DEMO - SIN VALIDEZ", "CONFORMADO DE PRUEBA", "Remito 00009-00028315", "Cliente: DEMO", "Direccion: CALLE 123", "Recibi conforme", "Firma: PRUEBA EMULADOR", "NO ES UN DOCUMENTO REAL"]
    for i, line in enumerate(lines):
        cv2.putText(canvas, line, (65, 130 + i * 155), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (20, 20, 20), 3, cv2.LINE_AA)
    target = ROOT / "android-app" / ".tooling" / "conformado-demo.jpg"
    target.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(target), canvas):
        raise RuntimeError("No se pudo generar la foto de demo.")


if __name__ == "__main__":
    main()
