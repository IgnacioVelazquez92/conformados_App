"""Carga idempotente, validacion reutilizada y locks para no aceptar hojas cerradas."""
import hashlib
import json

from django.db import transaction
from rest_framework.exceptions import NotFound, ValidationError
from tracking.forms import EvidenciaForm, NoEntregadoForm
from tracking.models import HojaRuta, Remito
from tracking.services.conformados import registrar_evidencia, registrar_intento_no_entregado

from .models import DispositivoApp, EnvioApp
from .resolution import Conflicto, validar_abierta


def cargar(*, dispositivo, datos, archivos, intento=False):
    archivo = archivos.get("archivo")
    if not intento and not datos["confirmar_legibilidad"]:
        raise ValidationError("Confirma que revisaste la imagen y es legible.")
    if intento and "motivo" not in datos:
        raise ValidationError({"motivo": "Indica el motivo de no entrega."})
    form_data = {**datos, "confirmar_duplicada": datos["permitir_duplicada"]}
    form = NoEntregadoForm(form_data, archivos) if intento else EvidenciaForm(form_data, archivos)
    if not form.is_valid():
        raise ValidationError(form.errors.get_json_data())
    digest = hashlib.sha256()
    if archivo:
        for chunk in archivo.chunks():
            digest.update(chunk)
        archivo.seek(0)
    payload = {k: str(v) for k, v in datos.items() if k not in {"client_upload_id", "confirmar_legibilidad", "permitir_duplicada"}}
    payload.update(tipo="intento" if intento else "evidencia", archivo=digest.hexdigest())
    huella = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    with transaction.atomic():
        # Un retry concurrente del mismo dispositivo no puede persistir dos archivos.
        DispositivoApp.objects.select_for_update().get(pk=dispositivo.pk, activo=True)
        existente = EnvioApp.objects.filter(dispositivo=dispositivo, client_upload_id=datos["client_upload_id"]).first()
        if existente:
            if existente.huella != huella:
                raise Conflicto("Ese identificador ya se uso para otro envio.")
            return existente, False
        remito = Remito.objects.select_related("hoja_ruta", "empresa").filter(
            pk=datos["remito_id"], empresa__slug=datos["empresa"], empresa__active=True,
        ).first()
        if remito is None:
            raise NotFound("Remito no disponible en esta empresa.")
        hoja = HojaRuta.objects.select_for_update().get(pk=remito.hoja_ruta_id)
        validar_abierta(hoja)
        remito = Remito.objects.select_for_update().get(pk=remito.pk)
        try:
            if intento:
                documento = registrar_intento_no_entregado(
                    hoja=hoja, remito=remito, canal=datos["canal"], motivo=datos["motivo"],
                    comentario=datos["comentario"], archivo=archivo,
                )
            else:
                documento = registrar_evidencia(
                    hoja=hoja, remito=remito, canal=datos["canal"], archivo=archivo,
                    comentario=datos["comentario"], origen="app", permitir_duplicada=datos["permitir_duplicada"],
                )
        except ValueError as exc:
            raise Conflicto(str(exc)) from exc
        envio = EnvioApp.objects.create(
            dispositivo=dispositivo, client_upload_id=datos["client_upload_id"], huella=huella,
            **({"intento": documento} if intento else {"evidencia": documento}),
        )
        # Amplia el evento que crea el servicio existente, sin duplicar la accion.
        evento = remito.eventos.order_by("-pk").first()
        if evento:
            evento.detalle = f"{'No entregado' if intento else 'Evidencia cargada'} desde app; dispositivo {dispositivo.install_id}; envio {envio.client_upload_id}."
            evento.save(update_fields=["detalle"])
        return envio, True
