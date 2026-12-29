"""Limpieza de las fichas y citas de prueba creadas solo en OlivIA (david, 2026-12-29: todas fueron de prueba).

Solo la propietaria. Primero se LISTA (solo lectura); borrar pide confirmar y antes hace una copia cifrada en Dropbox:
si la copia falla, no se borra nada. No se borran fichas con ventas, bonos, firmas de consentimiento, tickets ni uniones.
- Fichas de prueba: sin koibox_id, creadas desde el 18-dic-2026 (las del 17-dic son de la importación: reales), no anónimas ni unidas.
- Citas de prueba: origen «olivia» y sin koibox_id, que no sean bloqueos de franja.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from .api import Quien, nucleo_actual, sesion, solo_admin
from .modelos import (Base, BonoVendido, Cita, Clienta, FirmaConsentimiento, UnionClienta, Venta,
                      cita_servicios)
from .nucleo import Nucleo

log = logging.getLogger("selfie.nucleo.limpieza")
ORIGEN = "olivia"

router = APIRouter(prefix="/api/v1/limpieza-pruebas", tags=["limpieza"])

# Tablas que impiden borrar una ficha: tienen valor legal o económico
BLOQUEAN = (("ventas", Venta), ("bonos", BonoVendido), ("consentimientos firmados", FirmaConsentimiento))


def _citas(s: Session) -> list[Cita]:
    return list(s.scalars(select(Cita).where(
        Cita.origen == ORIGEN, Cita.koibox_id.is_(None), Cita.bloqueo.is_(False)).order_by(Cita.fecha, Cita.hora_inicio)))


def _motivo_bloqueo(s: Session, c: Clienta) -> str:
    for nombre, M in BLOQUEAN:
        if s.scalar(select(func.count()).select_from(M).where(M.clienta_id == c.id)):
            return nombre
    if s.scalar(select(func.count()).select_from(UnionClienta).where(
            (UnionClienta.principal_id == c.id) | (UnionClienta.absorbida_id == c.id))):
        return "unión de fichas"
    if s.scalar(select(func.count()).select_from(Cita).where(Cita.clienta_id == c.id, Cita.koibox_id.is_not(None))):
        return "citas de Koibox"
    return ""


# Las fichas sin koibox_id creadas el 17-dic son de la importación del JSON (clientas reales): nunca son pruebas
DESDE_OLIVIA = datetime(2026, 12, 18, tzinfo=timezone.utc)


def _fichas(s: Session) -> list[Clienta]:
    return list(s.scalars(select(Clienta).where(
        Clienta.koibox_id.is_(None), Clienta.es_anonima.is_(False), Clienta.unida_a_id.is_(None),
        Clienta.creado >= DESDE_OLIVIA).order_by(Clienta.id)))


def _resumen(s: Session) -> dict:
    fichas = _fichas(s)
    return {
        "fichas": [{"id": c.id, "codigo": c.codigo or "", "nombre": f"{c.nombre} {c.apellido1} {c.apellido2}".strip(),
                    "creada": c.creado.date().isoformat() if c.creado else "", "bloqueada": _motivo_bloqueo(s, c)}
                   for c in fichas],
        "citas": [{"id": c.id, "fecha": c.fecha.isoformat(), "hora": c.hora_inicio.strftime("%H:%M") if c.hora_inicio else "",
                   "servicios": ", ".join(x.nombre for x in c.servicios) or c.titulo,
                   "clienta": (f"{c.clienta.codigo + ' ' if c.clienta and c.clienta.codigo else ''}"
                               f"{c.clienta.nombre if c.clienta else ''}").strip()} for c in _citas(s)],
    }


@router.get("")
def listar(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    return _resumen(s)


def _desvincular(s: Session, ids: list[int]) -> None:
    """Toda tabla que apunte a una ficha a borrar: si la columna admite NULL se vacía; si no, se borran esas filas."""
    for tabla in Base.metadata.sorted_tables:
        for fk in tabla.foreign_keys:
            if fk.column.table.name != "clientas" or tabla.name == "clientas":
                continue
            col = fk.parent
            if col.nullable:
                s.execute(update(tabla).where(col.in_(ids)).values({col.name: None}))
            else:
                s.execute(delete(tabla).where(col.in_(ids)))


@router.post("/borrar")
async def borrar(q: Quien = Depends(solo_admin), n: Nucleo = Depends(nucleo_actual)) -> dict:
    from .copias import hacer_copia
    with n.sesiones() as s:
        previo = _resumen(s)
    if not previo["fichas"] and not previo["citas"]:
        return {"citas": 0, "fichas": 0, "bloqueadas": [], "copia": "no hacía falta"}
    # Sin copia no se borra
    r = await run_in_threadpool(hacer_copia, n)
    if not r.get("ok"):
        raise HTTPException(409, f"No se pudo hacer la copia, así que no se ha borrado nada: {r}")
    with n.sesiones() as s:
        citas = _citas(s)
        n_citas = len(citas)
        for c in citas:
            s.delete(c)
        s.flush()
        borrables, bloqueadas = [], []
        for c in _fichas(s):
            m = _motivo_bloqueo(s, c)
            if m:
                bloqueadas.append(f"{c.codigo or c.id} {c.nombre} ({m})")
            else:
                borrables.append(c)
        ids = [c.id for c in borrables]
        if ids:
            s.execute(delete(Cita).where(Cita.clienta_id.in_(ids), Cita.koibox_id.is_(None)))
            _desvincular(s, ids)
            s.execute(delete(Clienta).where(Clienta.id.in_(ids)))
        log.warning("Limpieza de pruebas por %s: %s citas y %s fichas borradas", q.nombre, n_citas, len(ids))
        s.commit()
    return {"citas": n_citas, "fichas": len(ids), "bloqueadas": bloqueadas, "copia": "hecha"}
