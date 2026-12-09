"""Completar datos del ERP en segundo plano (hilo del proceso web, una hoja por vuelta, con progreso en la base).

Reutiliza `completar_erp.completar_empresa` (solo rellena campos vacios, deja EventoTrazabilidad). No hay worker externo:
el hilo vive dentro del proceso de gunicorn. Si el proceso se reinicia (deploy) el hilo muere; la tarea queda "en curso"
con el heartbeat viejo y se detecta como huerfana para poder reanudarla desde `ultimo_pk` (idempotente).
Solo un ejecutor a la vez: el token `ejecutor` de la fila decide quien corre y todas las escrituras de progreso filtran
por estado y token, asi una cancelacion o una reanudacion nunca se pisa.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from datetime import timedelta

from django.contrib.auth.models import User
from django.db import IntegrityError, connection, transaction
from django.db.models import F, Q
from django.utils import timezone

from tracking.models import Empresa, TareaCompletarErp
from tracking.services.completar_erp import completar_empresa, hojas_a_completar
from tracking.services.import_erp import ErpImportError

logger = logging.getLogger(__name__)

Estado = TareaCompletarErp.Estado
HEARTBEAT_TTL = timedelta(minutes=2)  # sin latido por mas tiempo: el hilo murio (reinicio/deploy)
PAUSA_ENTRE_HOJAS = 0.3  # segundos entre consultas al ERP para no saturarlo ni la operacion


class TareaActivaError(Exception):
    """Ya hay una tarea activa para la empresa (o no se puede tomar la pedida)."""


class SinPendientesError(Exception):
    """No hay hojas con datos incompletos para la empresa."""


def tarea_activa(empresa: Empresa) -> TareaCompletarErp | None:
    return TareaCompletarErp.objects.filter(empresa=empresa, estado__in=TareaCompletarErp.ACTIVAS).first()


def ultima_tarea(empresa: Empresa) -> TareaCompletarErp | None:
    return TareaCompletarErp.objects.filter(empresa=empresa).first()


def es_huerfana(tarea: TareaCompletarErp) -> bool:
    """Activa pero sin latido reciente: el hilo que la corria ya no existe."""
    return tarea.estado in TareaCompletarErp.ACTIVAS and tarea.actualizada_at < timezone.now() - HEARTBEAT_TTL


def _arrancar_hilo(tarea_id: int, ejecutor: str) -> None:
    threading.Thread(target=ejecutar_tarea, args=(tarea_id, ejecutor), name=f"completar-erp-{tarea_id}", daemon=True).start()


def iniciar_tarea(empresa: Empresa, usuario: User | None = None) -> TareaCompletarErp:
    """Crea la tarea (una activa por empresa) y lanza el hilo. Levanta SinPendientesError o TareaActivaError."""
    total = hojas_a_completar(empresa).count()
    if not total:
        raise SinPendientesError()
    ejecutor = str(uuid.uuid4())
    try:
        with transaction.atomic():
            tarea = TareaCompletarErp.objects.create(
                empresa=empresa,
                estado=Estado.EN_CURSO,
                total_inicial=total,
                ejecutor=ejecutor,
                creada_por=usuario if getattr(usuario, "is_authenticated", False) else None,
            )
    except IntegrityError as exc:
        raise TareaActivaError() from exc
    _arrancar_hilo(tarea.pk, ejecutor)
    return tarea


def reanudar_tarea(tarea: TareaCompletarErp) -> bool:
    """Toma una tarea cortada u huerfana y relanza el hilo desde `ultimo_pk`. False si no corresponde o ya la tomaron."""
    ahora = timezone.now()
    ejecutor = str(uuid.uuid4())
    try:
        with transaction.atomic():
            tomada = (
                TareaCompletarErp.objects.filter(pk=tarea.pk)
                .filter(Q(estado=Estado.CORTADA) | Q(estado__in=TareaCompletarErp.ACTIVAS, actualizada_at__lt=ahora - HEARTBEAT_TTL))
                .update(estado=Estado.EN_CURSO, ejecutor=ejecutor, actualizada_at=ahora, mensaje="", terminada_at=None)
            )
    except IntegrityError as exc:  # otra tarea activa de la misma empresa
        raise TareaActivaError() from exc
    if tomada:
        _arrancar_hilo(tarea.pk, ejecutor)
    return bool(tomada)


def cancelar_tarea(tarea: TareaCompletarErp) -> bool:
    """Cancela una tarea activa; el hilo se detiene en su proxima vuelta (lo ya completado queda guardado)."""
    ahora = timezone.now()
    return bool(
        TareaCompletarErp.objects.filter(pk=tarea.pk, estado__in=TareaCompletarErp.ACTIVAS).update(
            estado=Estado.CANCELADA, terminada_at=ahora, actualizada_at=ahora, mensaje="Cancelada por el usuario."
        )
    )


def _finalizar(tarea_id: int, ejecutor: str, estado: str, mensaje: str) -> None:
    ahora = timezone.now()
    TareaCompletarErp.objects.filter(pk=tarea_id, ejecutor=ejecutor, estado=Estado.EN_CURSO).update(
        estado=estado,
        mensaje=mensaje[:2000],
        actualizada_at=ahora,
        terminada_at=ahora if estado == Estado.TERMINADA else None,
    )


def ejecutar_tarea(tarea_id: int, ejecutor: str, pausa: float = PAUSA_ENTRE_HOJAS) -> None:
    """Rutina del hilo: una hoja por vuelta hasta terminar, cancelar o cortar. Tambien se puede llamar directo (tests)."""
    try:
        while True:
            tarea = TareaCompletarErp.objects.select_related("empresa").filter(pk=tarea_id).first()
            if tarea is None or tarea.estado != Estado.EN_CURSO or tarea.ejecutor != ejecutor:
                return  # cancelada, terminada o tomada por otro ejecutor
            try:
                res = completar_empresa(tarea.empresa, limit=1, pausa=0, desde_pk=tarea.ultimo_pk)
            except ErpImportError as exc:
                _finalizar(tarea_id, ejecutor, Estado.CORTADA, f"No se pudo consultar el ERP: {exc}")
                return
            if res.cortado:
                _finalizar(tarea_id, ejecutor, Estado.CORTADA, f"El ERP no está disponible o falta su configuración: {res.cortado}")
                return
            if res.procesadas == 0:
                _finalizar(tarea_id, ejecutor, Estado.TERMINADA, "Recorrido terminado. Las hojas que sigan sin dato no lo tienen cargado en el ERP.")
                return
            actualizado = TareaCompletarErp.objects.filter(pk=tarea_id, ejecutor=ejecutor, estado=Estado.EN_CURSO).update(
                procesadas=F("procesadas") + res.procesadas,
                completadas=F("completadas") + res.actualizadas,
                sin_cambios=F("sin_cambios") + res.sin_cambios,
                salteadas=F("salteadas") + len(res.no_encontradas) + len(res.saltadas_formato),
                con_error=F("con_error") + len(res.errores),
                ultimo_pk=res.ultimo_pk,
                actualizada_at=timezone.now(),
            )
            if not actualizado:
                return
            if pausa:
                time.sleep(pausa)
    except Exception as exc:  # el hilo nunca debe morir en silencio
        logger.exception("Error en la tarea de completar datos del ERP (id=%s)", tarea_id)
        _finalizar(tarea_id, ejecutor, Estado.CORTADA, f"Error inesperado: {exc}")
    finally:
        connection.close()  # el hilo tiene su propia conexion


def estado_tarea(tarea: TareaCompletarErp | None) -> dict:
    """Representacion JSON-friendly del progreso (la usan el endpoint de estado y la Torre)."""
    if tarea is None:
        return {"existe": False}
    activa = tarea.estado in TareaCompletarErp.ACTIVAS
    huerfana = es_huerfana(tarea)
    if tarea.total_inicial:
        porcentaje = min(100, round(tarea.procesadas * 100 / tarea.total_inicial))
    else:
        porcentaje = 0 if activa else 100
    return {
        "existe": True,
        "id": tarea.pk,
        "estado": tarea.estado,
        "estado_display": tarea.get_estado_display(),
        "activa": activa,
        "total": tarea.total_inicial,
        "procesadas": tarea.procesadas,
        "porcentaje": porcentaje,
        "completadas": tarea.completadas,
        "sin_cambios": tarea.sin_cambios,
        "salteadas": tarea.salteadas,
        "con_error": tarea.con_error,
        "mensaje": tarea.mensaje,
        "huerfana": huerfana,
        "puede_cancelar": activa,
        "puede_reanudar": huerfana or tarea.estado == Estado.CORTADA,
    }
