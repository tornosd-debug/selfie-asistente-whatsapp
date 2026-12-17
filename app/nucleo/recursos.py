"""Recursos: cabinas y equipos (láser, radiofrecuencia…), como en Koibox.

Cada servicio lleva los recursos que necesita y cada cita ocupa los suyos. `capacidad` es cuántas citas
admite a la vez. Mientras Koibox siga activo, los recursos que vienen de allí (con koibox_id) se cambian
en Koibox y aquí se copian; los propios de OlivIA se crean y cambian aquí.
"""

from __future__ import annotations

import re
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .api import Quien, sesion, solo_admin
from .modelos import Cita, Recurso, Servicio

router = APIRouter(prefix="/api/v1", tags=["recursos"])
COLOR = re.compile(r"^(#[0-9a-fA-F]{3,8})?$")
NO_OCUPA = re.compile(r"anulad|perdid|eliminad", re.I)


def _recurso(r: Recurso) -> dict:
    return {"id": r.id, "koibox_id": r.koibox_id, "nombre": r.nombre, "capacidad": r.capacidad, "color": r.color,
            "activo": r.activo, "de_koibox": r.koibox_id is not None,
            "servicios": [{"id": x.id, "nombre": x.nombre} for x in sorted(r.servicios, key=lambda x: x.nombre)]}


class DatosRecurso(BaseModel):
    nombre: str | None = Field(default=None, min_length=1, max_length=160)
    capacidad: int | None = Field(default=None, ge=1, le=20)
    color: str | None = Field(default=None, max_length=20)
    activo: bool | None = None
    servicio_ids: list[int] | None = None


def _aplicar(s: Session, r: Recurso, d: DatosRecurso) -> None:
    if d.nombre is not None:
        r.nombre = d.nombre.strip()
    if d.capacidad is not None:
        r.capacidad = d.capacidad
    if d.color is not None:
        if not COLOR.match(d.color.strip()):
            raise HTTPException(400, "Color no válido (usa #rrggbb)")
        r.color = d.color.strip()
    if d.activo is not None:
        r.activo = d.activo
    if d.servicio_ids is not None:
        ids = set(d.servicio_ids)
        servicios = list(s.scalars(select(Servicio).where(Servicio.id.in_(ids)))) if ids else []
        if len(servicios) != len(ids):
            raise HTTPException(400, "Algún servicio no existe")
        r.servicios = servicios


@router.get("/recursos")
def listar(s: Session = Depends(sesion)) -> list[dict]:
    q = select(Recurso).options(selectinload(Recurso.servicios)).order_by(Recurso.activo.desc(), Recurso.nombre)
    return [_recurso(r) for r in s.scalars(q)]


@router.post("/recursos", status_code=201)
def crear(d: DatosRecurso, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    if not d.nombre:
        raise HTTPException(400, "Falta el nombre")
    r = Recurso(nombre="", capacidad=1, color="", activo=True)
    _aplicar(s, r, d)
    s.add(r)
    s.commit()
    return _recurso(r)


@router.patch("/recursos/{recurso_id}")
def cambiar(recurso_id: int, d: DatosRecurso, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    r = s.get(Recurso, recurso_id)
    if r is None:
        raise HTTPException(404, "No existe")
    if r.koibox_id is not None:
        raise HTTPException(409, "Este recurso viene de Koibox: mientras sigamos con Koibox se cambia allí "
                                 "y aquí se copia solo.")
    _aplicar(s, r, d)
    s.commit()
    return _recurso(r)


# --- Ocupación ---------------------------------------------------------------------

def _minutos(t) -> int:
    return t.hour * 60 + t.minute


def _tramo(c: Cita) -> tuple[int, int] | None:
    if c.hora_inicio is None:
        return None
    ini = _minutos(c.hora_inicio)
    fin = _minutos(c.hora_fin) if c.hora_fin else ini + (sum(x.duracion_min or 0 for x in c.servicios) or 30)
    return ini, max(fin, ini + 1)


def recursos_pasados(s: Session, fechas: set[date]) -> dict[int, list[str]]:
    """cita.id -> recursos que esa cita encuentra por encima de su capacidad (más citas a la vez de las que
    admite). Se mira todo el día, aunque la agenda esté filtrada por profesional."""
    if not fechas:
        return {}
    citas = s.scalars(select(Cita).options(selectinload(Cita.recursos), selectinload(Cita.estado),
                                           selectinload(Cita.servicios))
                      .where(Cita.fecha.in_(fechas), Cita.borrada_en_koibox.is_(False))).all()
    por_recurso: dict[tuple[int, date], list[tuple[int, int, Cita]]] = {}
    capacidad: dict[int, Recurso] = {}
    for c in citas:
        if c.estado and NO_OCUPA.search(c.estado.nombre or ""):
            continue
        tramo = _tramo(c)
        if tramo is None:
            continue
        for r in c.recursos:
            capacidad[r.id] = r
            por_recurso.setdefault((r.id, c.fecha), []).append((*tramo, c))
    salida: dict[int, list[str]] = {}
    for (rid, _), lista in por_recurso.items():
        r = capacidad[rid]
        if len(lista) <= r.capacidad:
            continue
        for ini, fin, c in lista:
            # Momentos en que puede cambiar la ocupación dentro de su tramo: su inicio y los inicios ajenos
            puntos = {ini} | {i for i, _, _ in lista if ini <= i < fin}
            pico = max(sum(1 for i, f, _ in lista if i <= p < f) for p in puntos)
            if pico > r.capacidad and r.nombre not in salida.setdefault(c.id, []):
                salida[c.id].append(r.nombre)
    return {k: v for k, v in salida.items() if v}
