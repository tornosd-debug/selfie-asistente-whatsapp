"""Configuración › Tareas: tareas diarias y producto estrella para cada empleada.

La propietaria las crea (para todas o para algunas empleadas, ciertos días de la semana y entre dos fechas) y, al abrir
la app con su cuenta, a cada empleada le salta el aviso con lo que le toca ese día. Las tareas se marcan como hechas
(por día); el producto estrella solo se enseña.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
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
    # Repetir como en Horarios: N semanas seguidas desde la semana de «desde» (1-52), o solo las semanas nº elegidas
    # (1-53; cada una, la primera que llega desde esa semana). Sin ninguna de las dos, sigue hasta «hasta» o sin fin.
    semanas: int | None = Field(default=None, ge=1, le=52)
    numeros_semana: list[int] = Field(default_factory=list)
    activo: bool = True


def _lunes(d: date) -> date:
    return d - timedelta(days=d.weekday())


def lunes_concretos(desde: date, numeros: list[int]) -> set[date]:
    """Los lunes de las semanas nº elegidas (la primera que llega desde `desde`), más la semana de `desde`."""
    base = _lunes(desde)
    sal = {base}
    for n in numeros:
        for anio in (base.isocalendar()[0], base.isocalendar()[0] + 1):
            try:
                cand = date.fromisocalendar(anio, n, 1)
            except ValueError:
                continue
            if cand >= base:
                sal.add(cand)
                break
        else:
            raise HTTPException(400, f"La semana {n} no existe (usa de 1 a 53)")
    return sal


def aplica(a: AvisoEmpleada, profesional_id: int, dia: date) -> bool:
    if not (a.activo and (not a.profesionales or profesional_id in a.profesionales)
            and (not a.dias_semana or dia.weekday() in a.dias_semana)
            and (a.desde is None or a.desde <= dia) and (a.hasta is None or dia <= a.hasta)):
        return False
    if a.desde and a.numeros_semana:
        return _lunes(dia) in lunes_concretos(a.desde, a.numeros_semana)
    if a.desde and a.semanas:
        return _lunes(a.desde) <= dia < _lunes(a.desde) + timedelta(weeks=a.semanas)
    return True


def _aviso(a: AvisoEmpleada) -> dict:
    return {"id": a.id, "tipo": a.tipo, "titulo": a.titulo, "detalle": a.detalle, "profesionales": list(a.profesionales or []),
            "dias_semana": list(a.dias_semana or []), "desde": a.desde.isoformat() if a.desde else None,
            "hasta": a.hasta.isoformat() if a.hasta else None, "semanas": a.semanas,
            "numeros_semana": list(a.numeros_semana or []), "activo": a.activo}


def _rellenar(a: AvisoEmpleada, d: DatosAviso) -> None:
    if any(not 0 <= x <= 6 for x in d.dias_semana):
        raise HTTPException(400, "Día de la semana no válido")
    if d.desde and d.hasta and d.hasta < d.desde:
        raise HTTPException(400, "La fecha final es anterior a la inicial")
    a.tipo, a.titulo, a.detalle = d.tipo, d.titulo.strip(), d.detalle.strip()
    a.profesionales, a.dias_semana = sorted(set(d.profesionales)), sorted(set(d.dias_semana))
    if (d.semanas or d.numeros_semana) and d.desde is None:
        raise HTTPException(400, "Para repetir por semanas pon la fecha de inicio")
    if d.numeros_semana:
        if any(not 1 <= x <= 53 for x in d.numeros_semana):
            raise HTTPException(400, "Semana no válida (usa de 1 a 53)")
        lunes_concretos(d.desde, d.numeros_semana)
    a.desde, a.hasta, a.activo = d.desde, d.hasta, d.activo
    a.semanas = None if d.numeros_semana else d.semanas
    a.numeros_semana = sorted(set(d.numeros_semana))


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


@router.get("/avisos-equipo/semana", dependencies=[Depends(solo_admin)])
def semana(fecha: date | None = None, s: Session = Depends(sesion)) -> dict:
    """Cuadrícula de la semana: por cada empleada activa y cada día, qué tareas y producto estrella le tocan y si las hizo."""
    lunes = _lunes(fecha or hoy())
    dias = [lunes + timedelta(days=i) for i in range(7)]
    avisos = list(s.scalars(select(AvisoEmpleada).order_by(AvisoEmpleada.tipo, AvisoEmpleada.id)))
    hechas = {(h.aviso_id, h.profesional_id, h.fecha) for h in s.scalars(
        select(AvisoHecho).where(AvisoHecho.fecha >= dias[0], AvisoHecho.fecha <= dias[-1]))}
    profs = list(s.scalars(select(Profesional).where(Profesional.activa.is_(True)).order_by(
        Profesional.orden.is_(None), Profesional.orden, Profesional.nombre)))
    return {"lunes": lunes.isoformat(), "dias": [d.isoformat() for d in dias], "personas": [
        {"id": p.id, "nombre": p.nombre, "dias": [
            [{"id": a.id, "tipo": a.tipo, "titulo": a.titulo, "hecha": (a.id, p.id, d) in hechas}
             for a in avisos if aplica(a, p.id, d)] for d in dias]} for p in profs]}
