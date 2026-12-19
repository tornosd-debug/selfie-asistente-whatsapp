"""Horarios del equipo por semana, como en Koibox: turnos de cada profesional, bloqueos (comida, médico,
formación…) y cuánto de su turno tiene ya ocupado con citas.

Solo lectura: mientras la agenda siga en Koibox, los horarios y bloqueos se cambian allí y aquí llegan
con la copia (semanas próximas cada noche, bloqueos de hoy a 120 días).
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .api import Quien, sesion, solo_admin
from .modelos import Bloqueo, Cita, DiaEspecial, Horario, Profesional

router = APIRouter(prefix="/api/v1", tags=["horarios"])
DIAS = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")
NO_OCUPA = re.compile(r"anulad|perdid|eliminad", re.I)


def _min(hhmm: str) -> int | None:
    try:
        h, m = hhmm[:5].split(":")
        return int(h) * 60 + int(m)
    except (ValueError, AttributeError):
        return None


def _min_t(t) -> int:
    return t.hour * 60 + t.minute


class DiaCentro:
    """Cómo abre el centro un día concreto: cerrado (festivo) o con horario reducido (media jornada)."""

    def __init__(self, tipo: str = "", nombre: str = "", apertura: int | None = None, cierre: int | None = None):
        self.tipo, self.nombre, self.apertura, self.cierre = tipo, nombre, apertura, cierre

    @property
    def cerrado(self) -> bool:
        return self.tipo == "festivo"

    def recortar(self, tramos: list[tuple[int, int]]) -> list[tuple[int, int]]:
        """Los turnos (minutos) dentro del horario del centro ese día."""
        if self.cerrado:
            return []
        ap = self.apertura if self.apertura is not None else 0
        ci = self.cierre if self.cierre is not None else 24 * 60
        return [(max(a, ap), min(b, ci)) for a, b in tramos if max(a, ap) < min(b, ci)]

    def texto(self) -> str:
        """Frase para el equipo y para OlivIA («Nochebuena: el centro cierra a las 15:00»)."""
        n = f"{self.nombre}: " if self.nombre else ""
        if self.cerrado:
            return f"{n}el centro está cerrado"
        partes = []
        if self.apertura is not None:
            partes.append(f"abre a las {_hhmm_min(self.apertura)}")
        if self.cierre is not None:
            partes.append(f"cierra a las {_hhmm_min(self.cierre)}")
        return f"{n}el centro " + " y ".join(partes) if partes else ""


def _hhmm_min(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def dia_del_centro(s: Session, dia: date) -> DiaCentro:
    """El día especial de esa fecha (la fecha concreta gana al «todos los años»; un festivo gana a una media)."""
    filas = list(s.scalars(select(DiaEspecial).where(
        (DiaEspecial.fecha == dia) | (DiaEspecial.mes_dia == dia.strftime("%m-%d")))))
    if not filas:
        return DiaCentro()
    filas.sort(key=lambda d: (d.tipo != "festivo", d.fecha is None))
    d = filas[0]
    return DiaCentro(d.tipo, d.nombre or "", _min(d.hora_apertura) if d.hora_apertura else None,
                     _min(d.hora_cierre) if d.hora_cierre else None)


def _horario_de_semana(horarios: list[Horario], anio: int, semana: int) -> Horario | None:
    """El de esa semana si lo hay; si no, el horario por defecto (sin año ni semana)."""
    def num(x: str) -> int | None:
        return int(x) if (x or "").strip().isdigit() else None
    de_semana = [h for h in horarios if num(h.anio) == anio and num(h.semana) == semana]
    if de_semana:
        return de_semana[-1]
    por_defecto = [h for h in horarios if not (h.anio or "").strip() and not (h.semana or "").strip()]
    return por_defecto[-1] if por_defecto else None


@router.get("/horarios/semana")
def semana(fecha: date | None = None, s: Session = Depends(sesion)) -> dict:
    fecha = fecha or date.today()
    lunes = fecha - timedelta(days=fecha.weekday())
    dias = [lunes + timedelta(days=i) for i in range(7)]
    anio, num_semana, _ = lunes.isocalendar()
    centro = {d: dia_del_centro(s, d) for d in dias}
    profesionales = list(s.scalars(select(Profesional).where(Profesional.activa.is_(True)).order_by(Profesional.orden.is_(None), Profesional.orden, Profesional.nombre)))
    horarios: dict[int, list[Horario]] = {}
    for h in s.scalars(select(Horario).order_by(Horario.id)):
        if h.profesional_id:
            horarios.setdefault(h.profesional_id, []).append(h)
    bloqueos: dict[tuple[int, date], list[Bloqueo]] = {}
    for b in s.scalars(select(Bloqueo).where(Bloqueo.fecha >= dias[0], Bloqueo.fecha <= dias[-1])
                       .order_by(Bloqueo.hora_inicio)):
        bloqueos.setdefault((b.profesional_id, b.fecha), []).append(b)
    ocupado: dict[tuple[int, date], int] = {}
    citas: dict[tuple[int, date], int] = {}
    for c in s.scalars(select(Cita).options(selectinload(Cita.estado), selectinload(Cita.servicios))
                       .where(Cita.fecha >= dias[0], Cita.fecha <= dias[-1], Cita.borrada_en_koibox.is_(False))):
        if c.profesional_id is None or c.hora_inicio is None or (c.estado and NO_OCUPA.search(c.estado.nombre or "")):
            continue
        ini = _min_t(c.hora_inicio)
        fin = _min_t(c.hora_fin) if c.hora_fin else ini + (sum(x.duracion_min or 0 for x in c.servicios) or 30)
        clave = (c.profesional_id, c.fecha)
        ocupado[clave] = ocupado.get(clave, 0) + max(fin - ini, 0)
        citas[clave] = citas.get(clave, 0) + 1

    filas = []
    for p in profesionales:
        h = _horario_de_semana(horarios.get(p.id, []), anio, num_semana)
        celdas, total_turno, total_ocupado = [], 0, 0
        for i, d in enumerate(dias):
            tramos = [t for t in ((h.tramos or {}).get(DIAS[i]) or []) if t and len(t) == 2] if h else []
            if centro[d].tipo:
                tramos = [[_hhmm_min(a), _hhmm_min(b)] for a, b in centro[d].recortar(
                    [(_min(x[0]), _min(x[1])) for x in tramos if _min(x[0]) is not None and _min(x[1]) is not None])]
            minutos = sum(max((_min(b) or 0) - (_min(a) or 0), 0) for a, b in tramos)
            bl = bloqueos.get((p.id, d), [])
            min_bloqueo = sum(max(_min_t(b.hora_fin) - _min_t(b.hora_inicio), 0)
                              for b in bl if b.hora_inicio and b.hora_fin)
            disponible = max(minutos - min_bloqueo, 0)
            oc = ocupado.get((p.id, d), 0)
            total_turno += disponible
            total_ocupado += oc
            celdas.append({
                "fecha": d.isoformat(), "tramos": tramos, "trabaja": bool(tramos),
                "centro": centro[d].texto() or None, "centro_cerrado": centro[d].cerrado,
                "bloqueos": [{"inicio": b.hora_inicio.strftime("%H:%M") if b.hora_inicio else None,
                              "fin": b.hora_fin.strftime("%H:%M") if b.hora_fin else None, "titulo": b.titulo}
                             for b in bl],
                "minutos_turno": disponible, "minutos_citas": oc, "citas": citas.get((p.id, d), 0),
                "ocupacion_pct": round(oc / disponible * 100) if disponible else None,
            })
        filas.append({"profesional_id": p.id, "profesional": p.nombre, "color": p.color,
                      "sin_horario": h is None, "dias": celdas, "horas_semana": round(total_turno / 60, 1),
                      "ocupacion_pct": round(total_ocupado / total_turno * 100) if total_turno else None})
    return {"semana": num_semana, "anio": anio, "dias": [d.isoformat() for d in dias], "profesionales": filas}


class DatosProfesional(BaseModel):
    activa: bool


@router.patch("/profesionales/{profesional_id}")
def cambiar_profesional(profesional_id: int, d: DatosProfesional, _: Quien = Depends(solo_admin),
                        s: Session = Depends(sesion)) -> dict:
    """Dar de baja (o volver a dar de alta) a una profesional que ya no trabaja en el centro. No se borra:
    sus citas y ventas pasadas siguen a su nombre y las cifras cuadran. La copia de Koibox no la reactiva."""
    p = s.get(Profesional, profesional_id)
    if p is None:
        raise HTTPException(404, "No existe")
    p.activa = d.activa
    s.commit()
    return {"id": p.id, "koibox_id": p.koibox_id, "nombre": p.nombre, "color": p.color, "activa": p.activa}
