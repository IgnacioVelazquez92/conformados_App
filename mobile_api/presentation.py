"""Contrato JSON sin URLs privadas de archivos ni credenciales del ERP."""


def hoja_json(hoja):
    return {"oid": str(hoja.oid), "numero": hoja.nro_entrega, "estado": hoja.estado}


def remito_json(remito):
    return {
        "id": remito.pk, "uid": remito.remito_uid, "numero": remito.numero,
        "empresa": remito.empresa.slug, "cliente": remito.cliente,
        "direccion": remito.direccion, "subcliente": remito.subcliente,
        "observacion": remito.observacion, "estado": remito.estado,
        "tiene_evidencia": remito.evidencias.exists(), "hoja": hoja_json(remito.hoja_ruta),
    }


def envio_json(envio):
    documento = envio.evidencia if envio.evidencia_id else envio.intento
    return {
        "id": envio.pk, "client_upload_id": str(envio.client_upload_id),
        "tipo": "evidencia" if envio.evidencia_id else "no_entregado",
        "estado": documento.estado_validacion if envio.evidencia_id else "intento_fallido",
        "comentario": documento.comentario,
        "motivo": "" if envio.evidencia_id else documento.motivo,
        "fecha": envio.created_at.isoformat(), "remito": remito_json(documento.remito),
    }
