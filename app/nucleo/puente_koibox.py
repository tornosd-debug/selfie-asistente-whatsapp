"""Puente OlivIA → Koibox (david, 2026-12-29): lo que se crea en OlivIA se apunta también en Koibox mientras conviven.

APAGADO de serie: se activa con PUENTE_KOIBOX=si en Railway. Solo escribe lo que la API pública de Koibox permite:
- Fichas: crea la ficha (nombre, apellidos, móvil, correo, nacimiento) y guarda su id de Koibox en `clientas.koibox_id`
  (el código de cliente lo pone Koibox y llega con la copia nocturna; OlivIA no inventa números).
- Citas: POST agenda/ con los servicios de Koibox. Un servicio de OlivIA que nació de un combinado de Koibox se manda
  como ese combinado (Koibox lo parte en una cita por servicio y calcula él las horas de fin); si no, sus servicios
  sueltos. Si algún servicio no existe en Koibox, la cita NO se manda: queda anotada «SIN PASAR A KOIBOX» en las notas
  de la cita para que recepción la apunte a mano.
La cita guarda el id de Koibox, así la copia nocturna la reconoce y no se duplica. No se escriben ventas, caja ni bonos
(la API no lo permite). Cambios y anulaciones de citas ya hechas NO se pasan: el PATCH de agenda no está documentado.
"""

from __future__ import annotations

import logging
import os
import threading

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from ..koibox import KoiboxClient, KoiboxError
from .modelos import Cita, Clienta, ahora

log = logging.getLogger("selfie.nucleo.puente")
AVISO = "SIN PASAR A KOIBOX"


def activo() -> bool:
    return os.environ.get("PUENTE_KOIBOX", "").strip().lower() in ("si", "sí", "1", "true")


def _cliente_koibox() -> KoiboxClient:
    clave = os.environ.get("KOIBOX_API_KEY", "").strip()
    if not clave:
        raise KoiboxError("Falta KOIBOX_API_KEY")
    return KoiboxClient(clave, os.environ.get("KOIBOX_BASE_URL", "https://api.koibox.cloud/api"))


def _anotar(cita: Cita, motivo: str) -> None:
    cita.notas = f"{(cita.notas or '').split(' · ' + AVISO)[0]} · {AVISO}: {motivo}"[:2000]


def pasar_ficha(sesiones: sessionmaker, clienta_id: int, koibox: KoiboxClient | None = None) -> int | None:
    """Crea la ficha en Koibox si todavía no está. Devuelve su id de Koibox."""
    with sesiones() as s:
        c = s.get(Clienta, clienta_id)
        if c is None or c.es_anonima or c.unida_a_id:
            return None
        if c.koibox_id:
            return c.koibox_id
        if not c.movil_normalizado and not c.movil:
            raise KoiboxError("La ficha no tiene móvil")
        k = koibox or _cliente_koibox()
        sexo = ""
        creada = k.crear_cliente(telefono=c.movil_normalizado or c.movil, nombre=c.nombre, apellido1=c.apellido1,
                                 apellido2=c.apellido2, email=c.email,
                                 fecha_nacimiento=c.fecha_nacimiento.isoformat() if c.fecha_nacimiento else "",
                                 sexo=sexo, origen="OlivIA")
        c.koibox_id = int(creada["id"])
        s.commit()
        return c.koibox_id


def _ids_koibox(cita: Cita) -> tuple[list[int], str]:
    """Ids para Koibox (los combinados, en negativo) y el motivo si alguno no existe allí."""
    ids: list[int] = []
    for sv in cita.servicios:
        if sv.combinado_koibox_id:
            ids.append(-int(sv.combinado_koibox_id))
        elif sv.koibox_id:
            ids.append(int(sv.koibox_id))
        else:
            return [], f"«{sv.nombre}» no existe en Koibox"
    return ids, ""


def pasar_cita(sesiones: sessionmaker, cita_id: int, koibox: KoiboxClient | None = None) -> int | None:
    with sesiones() as s:
        cita = s.get(Cita, cita_id)
        if cita is None or cita.koibox_id or cita.bloqueo or cita.origen != "olivia":
            return None
        try:
            if not cita.servicios:
                raise KoiboxError("la cita no tiene servicios")
            if cita.profesional is None or not cita.profesional.koibox_id:
                raise KoiboxError("la empleada no existe en Koibox")
            ids, motivo = _ids_koibox(cita)
            if motivo:
                raise KoiboxError(motivo)
            k = koibox or _cliente_koibox()
            cliente = pasar_ficha(sesiones, cita.clienta_id, k) if cita.clienta_id else None
            if cliente is None:
                raise KoiboxError("la clienta no tiene ficha en Koibox")
            r = k.crear_cita(fecha=cita.fecha.isoformat(), hora_inicio=cita.hora_inicio.strftime("%H:%M"),
                             servicio_ids=ids, empleada_id=int(cita.profesional.koibox_id), cliente_id=int(cliente),
                             titulo=cita.titulo or ", ".join(x.nombre for x in cita.servicios),
                             observaciones=cita.observaciones or "")
            primera = r[0] if isinstance(r, list) else r
            cita.koibox_id = int(primera["id"])
            cita.notas = (cita.notas or "").split(" · " + AVISO)[0]
            s.commit()
            return cita.koibox_id
        except (KoiboxError, Exception) as e:  # noqa: BLE001
            s.rollback()
            cita = s.get(Cita, cita_id)
            if cita is not None:
                _anotar(cita, str(e)[:200])
                s.commit()
            log.warning("Puente Koibox: cita %s sin pasar: %s", cita_id, e)
            return None


def lanzar_cita(sesiones: sessionmaker, cita_id: int) -> None:
    """Si el puente está activo, apunta la cita en Koibox sin hacer esperar a quien reserva."""
    if activo():
        threading.Thread(target=pasar_cita, args=(sesiones, cita_id), daemon=True).start()


def lanzar_ficha(sesiones: sessionmaker, clienta_id: int) -> None:
    if activo():
        def _t() -> None:
            try:
                pasar_ficha(sesiones, clienta_id)
            except Exception as e:  # noqa: BLE001
                log.warning("Puente Koibox: ficha %s sin pasar: %s", clienta_id, e)
        threading.Thread(target=_t, daemon=True).start()
