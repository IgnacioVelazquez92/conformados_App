"""Limpieza de la actividad de un usuario (p. ej. pruebas hechas por error en produccion).

Deja el sistema "como si el usuario nunca hubiera entrado" SIN borrar su cuenta, perfil ni permisos:
- Remitos: vacia `salida_*` / `recepcion_fisica_*` marcados por el, y la `fecha_posible_entrega` si la cargo el.
- Eventos: borra los EventoTrazabilidad cuyo `detalle` lo nombra como actor (patrones exactos por tipo; "alobo"
  nunca matchea "alobo2").
- Hojas importadas por sus escaneos desde el ERP: SOLO se borran si cumplen un criterio conservador (ver
  `evaluar_hoja`); las dudosas se listan para revisar a mano y nunca se borran.
- `TareaCompletarErp.creada_por` se desvincula. Los archivos del bucket NO se borran.

El dry-run es el modo por defecto (lo decide el comando); `limpiar_usuario(aplicar=True)` modifica todo en una transaccion.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Q

from tracking.models import Empresa, Evidencia, EventoTrazabilidad, HojaRuta, IntentoEntrega, Remito, TareaCompletarErp

logger = logging.getLogger(__name__)

Tipo = EventoTrazabilidad.Tipo


class UsuarioInexistenteError(ValueError):
    """El username no existe (mensaje apto para mostrar)."""


def patrones_actor(username: str) -> dict[str, re.Pattern]:
    """Regex por tipo de evento que lo identifican como ACCION del usuario (formatos reales de control_conformados).

    El username va escapado y delimitado por el texto que lo rodea en cada formato, asi `alobo` != `alobo2`.
    """
    u = re.escape(username)
    return {
        Tipo.SALIDA: re.compile(rf"^(Salida marcada por {u}\.|Reclasificado de recepcion fisica a salida \(marcado por {u} el )"),
        # "Salida fisica ..." es el formato de la primera version (11-14/12): la salida se guardaba como recepcion_fisica.
        Tipo.RECEPCION_FISICA: re.compile(rf"^(Recepcion|Salida) fisica marcada por {u}\."),
        Tipo.REVERSION_SALIDA: re.compile(rf"^Salida revertida por {u} \("),
        Tipo.REVERSION_RECEPCION: re.compile(rf"^(Recepcion|Salida) fisica revertida por {u} \("),
        Tipo.FECHA_ENTREGA: re.compile(rf"^{u}: "),
    }


def _patron_importacion_escaneo(username: str) -> re.Pattern:
    # "... desde el ERP (importacion automatica al escanear el remito N, usuario U) ..." (recepcion_erp.importar_remito_desde_erp)
    return re.compile(rf"importacion automatica al escanear el remito [^,]+, usuario {re.escape(username)}\)")


def _es_de(evento: EventoTrazabilidad, patrones: dict[str, re.Pattern]) -> bool:
    patron = patrones.get(evento.tipo)
    return bool(patron and patron.search(evento.detalle or ""))


@dataclass
class ResultadoLimpieza:
    usuario: str
    aplicado: bool = False
    remitos: list[str] = field(default_factory=list)  # "HOJA numero: que se limpia"
    remitos_fecha_conservada: list[str] = field(default_factory=list)
    eventos_a_borrar: int = 0
    eventos_detalle: list[str] = field(default_factory=list)
    eventos_a_mano: list[str] = field(default_factory=list)  # mencionan al usuario pero no como actor
    hojas_a_borrar: list[str] = field(default_factory=list)
    hojas_remitos: int = 0  # remitos que se van en cascada
    hojas_eventos: int = 0  # eventos que se van en cascada
    hojas_a_mano: list[str] = field(default_factory=list)  # dudosas: "HOJA: motivo"
    archivos_a_revisar: list[str] = field(default_factory=list)  # rutas del bucket (evidencias de hojas dudosas)
    tareas_desvinculadas: int = 0
    admin_log_entries: int = 0

    def lineas(self) -> list[str]:
        modo = "APLICADO" if self.aplicado else "DRY-RUN (no se modifico nada)"
        out = [f"Limpieza de actividad de '{self.usuario}': {modo}"]
        out.append(f"- Remitos con marcas a limpiar: {len(self.remitos)}")
        out += [f"    {x}" for x in self.remitos]
        out.append(f"- Fechas posibles de entrega que se conservan (las edito otro): {len(self.remitos_fecha_conservada)}")
        out += [f"    {x}" for x in self.remitos_fecha_conservada]
        out.append(f"- Eventos del usuario a borrar (en hojas que se conservan): {self.eventos_a_borrar}")
        out += [f"    {x}" for x in self.eventos_detalle]
        out.append(f"- Hojas importadas por sus escaneos que se borran: {len(self.hojas_a_borrar)} (con {self.hojas_remitos} remitos y {self.hojas_eventos} eventos en cascada)")
        out += [f"    {x}" for x in self.hojas_a_borrar]
        out.append(f"- Hojas DUDOSAS (NO se borran, revisar a mano): {len(self.hojas_a_mano)}")
        out += [f"    {x}" for x in self.hojas_a_mano]
        out.append(f"- Archivos del bucket a revisar a mano (no se borran): {len(self.archivos_a_revisar)}")
        out += [f"    {x}" for x in self.archivos_a_revisar]
        out.append(f"- Eventos que lo mencionan sin ser su accion (NO se borran, revisar a mano): {len(self.eventos_a_mano)}")
        out += [f"    {x}" for x in self.eventos_a_mano]
        out.append(f"- Tareas 'completar datos ERP' creadas por el (se desvincula creada_por): {self.tareas_desvinculadas}")
        out.append(f"- Registros del log del admin de Django (NO se tocan, a mano): {self.admin_log_entries}")
        out.append("- No atribuible (sin usuario guardado): validaciones de evidencia, cargas/intentos de portales publicos. A mano.")
        return out


def evaluar_hoja(hoja: HojaRuta, username: str) -> str:
    """"" si la hoja es BORRABLE; si no, el motivo (conservador: cualquier duda => no borrar).

    Se borra solo si TODO esto se cumple:
    1. La hoja esta abierta/importada (no cerrada ni anulada) y no tiene PDF original.
    2. Todas sus importaciones son de escaneo del usuario (no hay otra fuente ni otro usuario ni completado ERP).
    3. No tiene evidencias ni intentos de entrega.
    4. Ningun remito tiene salida/recepcion de otro usuario.
    5. Todos sus eventos son importaciones del usuario o acciones suyas (ninguna actividad de terceros).
    """
    if hoja.estado not in (HojaRuta.Estado.ABIERTA, HojaRuta.Estado.IMPORTADA):
        return f"estado {hoja.estado}"
    if hoja.archivo_pdf_original:
        return "tiene PDF original"
    if Evidencia.objects.filter(hoja_ruta=hoja).exists():
        return "tiene evidencias"
    if IntentoEntrega.objects.filter(hoja_ruta=hoja).exists():
        return "tiene intentos de entrega"
    ajenos = Remito.objects.filter(hoja_ruta=hoja).filter(
        Q(salida_por__isnull=False) & ~Q(salida_por__username=username) | Q(recepcion_fisica_por__isnull=False) & ~Q(recepcion_fisica_por__username=username)
    )
    if ajenos.exists():
        return "remitos marcados por otro usuario"
    patrones = patrones_actor(username)
    escaneo = _patron_importacion_escaneo(username)
    importo_el = False
    for evento in hoja.eventos.all():
        if evento.tipo == Tipo.IMPORTACION:
            if not escaneo.search(evento.detalle or ""):
                return "importacion que no es de su escaneo"
            importo_el = True
        elif not _es_de(evento, patrones):
            return f"evento de otra actividad ({evento.get_tipo_display()})"
    if not importo_el:
        return "sin importacion por escaneo del usuario"
    return ""


def limpiar_usuario(username: str, *, aplicar: bool = False, empresa_slug: str = "") -> ResultadoLimpieza:
    """Calcula (y con `aplicar=True` ejecuta, en una transaccion) la limpieza. Levanta `UsuarioInexistenteError`."""
    usuario = User.objects.filter(username=username).first()
    if usuario is None:
        raise UsuarioInexistenteError(f"El usuario '{username}' no existe.")
    empresa = None
    if empresa_slug:
        empresa = Empresa.objects.filter(slug=empresa_slug).first()
        if empresa is None:
            raise UsuarioInexistenteError(f"La empresa '{empresa_slug}' no existe.")

    res = ResultadoLimpieza(usuario=username, aplicado=aplicar)
    patrones = patrones_actor(username)
    escaneo = _patron_importacion_escaneo(username)

    def de_empresa(qs):
        return qs.filter(empresa=empresa) if empresa else qs

    with transaction.atomic():
        # 1) Hojas candidatas (importadas por sus escaneos).
        hojas_con_import = {
            e.hoja_ruta_id
            for e in de_empresa(EventoTrazabilidad.objects.filter(tipo=Tipo.IMPORTACION, detalle__contains=f"usuario {username})"))
            if escaneo.search(e.detalle or "")
        }
        borrables: list[HojaRuta] = []
        for hoja in de_empresa(HojaRuta.objects.filter(pk__in=hojas_con_import)).select_related("empresa").order_by("pk"):
            motivo = evaluar_hoja(hoja, username)
            if motivo:
                res.hojas_a_mano.append(f"{hoja.empresa.slug} {hoja.nro_entrega}: {motivo}")
                for ev in Evidencia.objects.filter(hoja_ruta=hoja):
                    if ev.archivo:
                        res.archivos_a_revisar.append(ev.archivo.name)
                if hoja.archivo_pdf_original:
                    res.archivos_a_revisar.append(hoja.archivo_pdf_original.name)
            else:
                borrables.append(hoja)
        ids_borrables = [h.pk for h in borrables]
        for hoja in borrables:
            n_rem = hoja.remitos.count()
            n_ev = hoja.eventos.count()
            res.hojas_remitos += n_rem
            res.hojas_eventos += n_ev
            res.hojas_a_borrar.append(f"{hoja.empresa.slug} {hoja.nro_entrega} ({n_rem} remitos, {n_ev} eventos)")

        # 2) Remitos marcados por el usuario (en hojas que se conservan).
        remitos = (
            de_empresa(Remito.objects.filter(Q(salida_por=usuario) | Q(recepcion_fisica_por=usuario)))
            .exclude(hoja_ruta_id__in=ids_borrables)
            .select_related("hoja_ruta")
            .order_by("pk")
        )
        for r in remitos:
            cambios = {}
            partes = []
            if r.salida_por_id == usuario.pk:
                cambios.update(salida_at=None, salida_por=None, salida_obs="")
                partes.append("salida")
            if r.recepcion_fisica_por_id == usuario.pk:
                cambios.update(recepcion_fisica_at=None, recepcion_fisica_por=None, recepcion_fisica_obs="")
                partes.append("recepcion")
            if r.fecha_posible_entrega is not None:
                fechas = list(r.eventos.filter(tipo=Tipo.FECHA_ENTREGA).order_by("fecha_evento", "pk"))
                if fechas:
                    es_suya = _es_de(fechas[-1], patrones)  # la ultima edicion decide de quien es la fecha vigente
                else:
                    es_suya = r.salida_por_id == usuario.pk  # sin rastro: se limpia igual si la salida fue de el
                if es_suya:
                    cambios["fecha_posible_entrega"] = None
                    partes.append("fecha posible de entrega")
                else:
                    res.remitos_fecha_conservada.append(f"{r.hoja_ruta.nro_entrega} {r.numero}")
            res.remitos.append(f"{r.hoja_ruta.nro_entrega} {r.numero}: {', '.join(partes) or 'sin cambios'}")
            if aplicar and cambios:
                Remito.objects.filter(pk=r.pk).update(**cambios)

        # 3) Eventos del usuario en hojas que se conservan (matching exacto por tipo) y menciones dudosas.
        candidatos = (
            de_empresa(EventoTrazabilidad.objects.filter(detalle__contains=username))
            .exclude(hoja_ruta_id__in=ids_borrables)
            .select_related("hoja_ruta", "remito")
            .order_by("pk")
        )
        ids_eventos = []
        for ev in candidatos:
            etiqueta = f"{ev.hoja_ruta.nro_entrega} {ev.remito.numero if ev.remito_id else '-'} [{ev.tipo}] {ev.detalle[:90]}"
            if _es_de(ev, patrones):
                ids_eventos.append(ev.pk)
                res.eventos_detalle.append(etiqueta)
            elif re.search(rf"(?<![\w.@+-]){re.escape(username)}(?![\w.@+-])", ev.detalle or ""):
                res.eventos_a_mano.append(etiqueta)
        res.eventos_a_borrar = len(ids_eventos)

        # 4) Tareas y log del admin.
        tareas = de_empresa(TareaCompletarErp.objects.filter(creada_por=usuario))
        res.tareas_desvinculadas = tareas.count()
        res.admin_log_entries = LogEntry.objects.filter(user=usuario).count()

        if aplicar:
            EventoTrazabilidad.objects.filter(pk__in=ids_eventos).delete()
            tareas.update(creada_por=None)
            if ids_borrables:
                HojaRuta.objects.filter(pk__in=ids_borrables).delete()  # CASCADE: remitos y eventos
        else:
            transaction.set_rollback(True)

    logger.warning("limpiar_usuario %s: %s", username, " | ".join(l.strip() for l in res.lineas()))
    return res
