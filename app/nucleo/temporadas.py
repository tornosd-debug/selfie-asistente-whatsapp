"""Calendario de fondos de temporada.

Las fechas por defecto (incluidas las móviles: Semana Santa, Feria, Rocío) se calculan en el navegador
(app/equipo/temporada.js). Aquí solo se guardan los cambios que haga el equipo y se sirven a quien abre la app,
la web o las reservas. Formato: {"feria": {"activa": false, "2027": ["2027-04-20", "2027-04-26"]}}.
"""
from __future__ import annotations

import json
import re
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .api import Quien, nucleo_actual, permiso, sesion
from .modelos import AjustesMarketing

router = APIRouter(prefix="/api/v1/marketing/temporadas", tags=["marketing"])
publico = APIRouter(prefix="/api/v1/publico", tags=["publico"])

IDS = {"rocio", "feria", "semana-santa", "blackfriday", "rebajas-verano", "rebajas-invierno", "san-valentin", "navidad",
       "verano", "otono", "primavera"}
_ANIO = re.compile(r"^\d{4}$")


def _leer(s: Session) -> dict:
    a = s.get(AjustesMarketing, 1)
    try:
        d = json.loads(a.calendario_fondos) if a and a.calendario_fondos else {}
    except ValueError:
        d = {}
    return d if isinstance(d, dict) else {}


def _limpiar(datos: dict) -> dict:
    """Solo ids conocidos, `activa` booleana y rangos de fechas válidos (desde <= hasta) por año."""
    if not isinstance(datos, dict):
        raise HTTPException(400, "Formato no válido")
    salida: dict = {}
    for k, v in datos.items():
        if k not in IDS or not isinstance(v, dict):
            continue
        t: dict = {}
        if isinstance(v.get("activa"), bool):
            t["activa"] = v["activa"]
        for y, rango in v.items():
            if not _ANIO.match(str(y)):
                continue
            try:
                d, h = date.fromisoformat(rango[0]), date.fromisoformat(rango[1])
            except (TypeError, ValueError, IndexError):
                raise HTTPException(400, f"Fechas no válidas en «{k}»")
            if d > h:
                raise HTTPException(400, f"En «{k}» la fecha de inicio es posterior a la de fin")
            t[str(y)] = [d.isoformat(), h.isoformat()]
        if t:
            salida[k] = t
    return salida


@router.get("", dependencies=[Depends(permiso("marketing_gestion"))])
def leer(s: Session = Depends(sesion)) -> dict:
    return _leer(s)


@router.put("", dependencies=[Depends(permiso("marketing_gestion"))])
def guardar(datos: dict, s: Session = Depends(sesion)) -> dict:
    limpio = _limpiar(datos)
    a = s.get(AjustesMarketing, 1)
    if a is None:
        a = AjustesMarketing(id=1)
        s.add(a)
    a.calendario_fondos = json.dumps(limpio, ensure_ascii=False, separators=(",", ":")) if limpio else ""
    s.commit()
    return limpio


@publico.get("/temporadas")
def temporadas_publicas(n=Depends(nucleo_actual)) -> dict:
    with n.sesiones() as s:
        return _leer(s)
