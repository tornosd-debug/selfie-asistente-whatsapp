"""Configuración › Tareas: tareas diarias y producto estrella para cada empleada.

La propietaria las crea (para todas o para algunas empleadas, ciertos días de la semana y entre dos fechas) y, al abrir
la app con su cuenta, a cada empleada le salta el aviso con lo que le toca ese día. Las tareas se marcan como hechas
(por día); el producto estrella solo se enseña.
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .api import Quien, quien, sesion, solo_admin
from .modelos import AvisoEmpleada, AvisoHecho, Profesional, Usuaria

router = APIRouter(prefix="/api/v1", tags=["avisos"])
ZONA = ZoneInfo("Europe/Madrid")


def hoy() -> date:
    return datetime.now(ZONA).date()


class DatosAviso(BaseModel):
    tipo: str = Field(pattern="^(tarea|estrella)$")
    titulo: str = Field(min_length=1, max_length=200)
    detalle: str = Field(default="", max_length=2000)
    profesionales: list[int] = Field(default_factory=list)  # vacío = todas
    dias_semana: list[int] = Field(default_factory=list)  # 0 = lunes ... 6 = domingo; vacío = todos
    desde: date | None = None
    hasta: date | None = None
    activo: bool = True


def aplica(a: AvisoEmpleada, profesional_id: int, dia: date) -> bool:
    return (a.activo and (not a.profesionales or profesional_id in a.profesionales)
            and (not a.dias_semana or dia.weekday() in a.dias_semana)
            and (a.desde is None or a.desde <= dia) and (a.hasta is None or dia <= a.hasta))


def _aviso(a: AvisoEmpleada) -> dict:
    return {"id": a.id, "tipo": a.tipo, "titulo": a.titulo, "detalle": a.detalle, "profesionales": list(a.profesionales or []),
            "dias_semana": list(a.dias_semana or []), "desde": a.desde.isoformat() if a.desde else None,
            "hasta": a.hasta.isoformat() if a.hasta else None, "activo": a.activo}


def _rellenar(a: AvisoEmpleada, d: DatosAviso) -> None:
    if any(not 0 <= x <= 6 for x in d.dias_semana):
        raise HTTPException(400, "Día de la semana no válido")
    if d.desde and d.hasta and d.hasta < d.desde:
        raise HTTPException(400, "La fecha final es anterior a la inicial")
    a.tipo, a.titulo, a.detalle = d.tipo, d.titulo.strip(), d.detalle.strip()
    a.profesionales, a.dias_semana = sorted(set(d.profesionales)), sorted(set(d.dias_semana))
    a.desde, a.hasta, a.activo = d.desde, d.hasta, d.activo


@router.get("/avisos-equipo", dependencies=[Depends(solo_admin)])
def listar(s: Session = Depends(sesion)) -> list[dict]:
    return [_aviso(a) for a in s.scalars(select(AvisoEmpleada).order_by(AvisoEmpleada.tipo.desc(), AvisoEmpleada.id.desc()))]


@router.post("/avisos-equipo", status_code=201, dependencies=[Depends(solo_admin)])
def crear(d: DatosAviso, s: Session = Depends(sesion)) -> dict:
    a = AvisoEmpleada()
    _rellenar(a, d)
    s.add(a)
    s.commit()
    return _aviso(a)


@router.put("/avisos-equipo/{aviso_id}", dependencies=[Depends(solo_admin)])
def cambiar(aviso_id: int, d: DatosAviso, s: Session = Depends(sesion)) -> dict:
    a = s.get(AvisoEmpleada, aviso_id)
    if a is None:
        raise HTTPException(404, "No existe")
    _rellenar(a, d)
    s.commit()
    return _aviso(a)


@router.delete("/avisos-equipo/{aviso_id}", dependencies=[Depends(solo_admin)])
def borrar(aviso_id: int, s: Session = Depends(sesion)) -> dict:
    a = s.get(AvisoEmpleada, aviso_id)
    if a is None:
        raise HTTPException(404, "No existe")
    s.delete(a)
    s.commit()
    return {"ok": True}


def _profesional_de(q: Quien, s: Session) -> int | None:
    u = s.get(Usuaria, q.usuaria_id) if q.usuaria_id else None
    return u.profesional_id if u else None


@router.get("/mis-avisos")
def mis_avisos(q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    """Lo que le toca hoy a la empleada que ha entrado: tareas pendientes/hechas y producto estrella."""
    dia, prof = hoy(), _profesional_de(q, s)
    vacio = {"fecha": dia.isoformat(), "tareas": [], "estrella": []}
    if prof is None:
        return vacio
    hechas = set(s.scalars(select(AvisoHecho.aviso_id).where(AvisoHecho.profesional_id == prof, AvisoHecho.fecha == dia)))
    propios = [a for a in s.scalars(select(AvisoEmpleada).order_by(AvisoEmpleada.id)) if aplica(a, prof, dia)]
    return {"fecha": dia.isoformat(),
            "tareas": [{"id": a.id, "titulo": a.titulo, "detalle": a.detalle, "hecha": a.id in hechas} for a in propios if a.tipo == "tarea"],
            "estrella": [{"id": a.id, "titulo": a.titulo, "detalle": a.detalle} for a in propios if a.tipo == "estrella"]}


class DatosHecha(BaseModel):
    hecha: bool = True


@router.post("/mis-avisos/{aviso_id}/hecha")
def marcar(aviso_id: int, d: DatosHecha, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    dia, prof = hoy(), _profesional_de(q, s)
    a = s.get(AvisoEmpleada, aviso_id)
    if prof is None or a is None or a.tipo != "tarea" or not aplica(a, prof, dia):
        raise HTTPException(404, "Esa tarea no es tuya hoy")
    fila = s.scalar(select(AvisoHecho).where(AvisoHecho.aviso_id == a.id, AvisoHecho.profesional_id == prof, AvisoHecho.fecha == dia))
    if d.hecha and fila is None:
        s.add(AvisoHecho(aviso_id=a.id, profesional_id=prof, fecha=dia))
    elif not d.hecha and fila is not None:
        s.delete(fila)
    s.commit()
    return {"ok": True, "hecha": d.hecha}


@router.get("/avisos-equipo/hechas", dependencies=[Depends(solo_admin)])
def hechas_hoy(s: Session = Depends(sesion)) -> list[dict]:
    """Quién ha marcado qué tarea hoy, para que la propietaria lo vea en Configuración › Tareas."""
    dia = hoy()
    nombres = {p.id: p.nombre for p in s.scalars(select(Profesional))}
    return [{"aviso_id": h.aviso_id, "profesional": nombres.get(h.profesional_id, "")}
            for h in s.scalars(select(AvisoHecho).where(AvisoHecho.fecha == dia))]
