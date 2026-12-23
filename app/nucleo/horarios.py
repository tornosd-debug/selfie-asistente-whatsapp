"""Horarios del equipo por semana: turnos de cada profesional (con turnos partidos), bloqueos (comida, médico,
formación…), ausencias (vacaciones, asuntos propios, baja) y cuánto de su turno tiene ya ocupado con citas.

Los turnos y las ausencias se editan aquí (administración) y se pueden repetir varias semanas de golpe. Lo que se
escribe aquí gana a la copia de Koibox, que sigue llegando cada noche pero solo rellena las semanas sin horario propio.
Nada de esto rellena el registro de jornada (art. 34.9 ET): ese lo confirma cada trabajadora.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .api import Quien, sesion, solo_admin, permiso
from .modelos import Ausencia, Bloqueo, Cita, DiaEspecial, Horario, HorarioPlantilla, Profesional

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


def _num(x: str) -> int | None:
    return int(x) if (x or "").strip().isdigit() else None


def _horario_de_semana(horarios: list[Horario], anio: int, semana: int) -> Horario | None:
    """El horario que vale esa semana. Los escritos en OlivIA (sin id de Koibox) ganan a los copiados; dentro de
    cada grupo, el de esa semana gana al «por defecto» (sin año ni semana)."""
    for propios in (True, False):
        grupo = [h for h in horarios if (h.koibox_id is None) == propios]
        de_semana = [h for h in grupo if _num(h.anio) == anio and _num(h.semana) == semana]
        if de_semana:
            return de_semana[-1]
        por_defecto = [h for h in grupo if not (h.anio or "").strip() and not (h.semana or "").strip()]
        if por_defecto:
            return por_defecto[-1]
    return None


def ausentes_el(s: Session, dia: date) -> set[int]:
    """Ids de las profesionales con vacaciones, baja o asuntos propios ese día."""
    return set(s.scalars(select(Ausencia.profesional_id).where(Ausencia.desde <= dia, Ausencia.hasta >= dia)))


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
    ausencias: dict[tuple[int, date], Ausencia] = {}
    for a in s.scalars(select(Ausencia).where(Ausencia.desde <= dias[-1], Ausencia.hasta >= dias[0])
                       .order_by(Ausencia.id)):
        for d in dias:
            if a.desde <= d <= a.hasta:
                ausencias[(a.profesional_id, d)] = a
    bloqueos_cita: dict[tuple[int, date], list[Cita]] = {}
    ocupado: dict[tuple[int, date], int] = {}
    citas: dict[tuple[int, date], int] = {}
    for c in s.scalars(select(Cita).options(selectinload(Cita.estado), selectinload(Cita.servicios))
                       .where(Cita.fecha >= dias[0], Cita.fecha <= dias[-1], Cita.borrada_en_koibox.is_(False))):
        if c.profesional_id is None or c.hora_inicio is None or (c.estado and NO_OCUPA.search(c.estado.nombre or "")):
            continue
        if c.bloqueo:  # un bloqueo resta turno (como los de Koibox), no cuenta como cita
            bloqueos_cita.setdefault((c.profesional_id, c.fecha), []).append(c)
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
            base = [list(x) for x in tramos]
            aus = ausencias.get((p.id, d))
            if aus:
                tramos = []
            elif centro[d].tipo:
                tramos = [[_hhmm_min(a), _hhmm_min(b)] for a, b in centro[d].recortar(
                    [(_min(x[0]), _min(x[1])) for x in tramos if _min(x[0]) is not None and _min(x[1]) is not None])]
            minutos = sum(max((_min(b) or 0) - (_min(a) or 0), 0) for a, b in tramos)
            bl = bloqueos.get((p.id, d), [])
            bc = bloqueos_cita.get((p.id, d), [])
            min_bloqueo = sum(max(_min_t(b.hora_fin) - _min_t(b.hora_inicio), 0)
                              for b in [*bl, *bc] if b.hora_inicio and b.hora_fin)
            disponible = max(minutos - min_bloqueo, 0)
            oc = ocupado.get((p.id, d), 0)
            total_turno += disponible
            total_ocupado += oc
            celdas.append({
                "fecha": d.isoformat(), "tramos": tramos, "trabaja": bool(tramos), "tramos_base": base,
                "ausencia": {"id": aus.id, "tipo": aus.tipo, "nota": aus.nota} if aus else None,
                "centro": centro[d].texto() or None, "centro_cerrado": centro[d].cerrado,
                "bloqueos": [{"inicio": b.hora_inicio.strftime("%H:%M") if b.hora_inicio else None,
                              "fin": b.hora_fin.strftime("%H:%M") if b.hora_fin else None, "titulo": b.titulo}
                             for b in bl] + [{"inicio": b.hora_inicio.strftime("%H:%M"),
                                              "fin": b.hora_fin.strftime("%H:%M") if b.hora_fin else None,
                                              "titulo": b.titulo, "cita_id": b.id} for b in bc],
                "minutos_turno": disponible, "minutos_citas": oc, "citas": citas.get((p.id, d), 0),
                "ocupacion_pct": round(oc / disponible * 100) if disponible else None,
            })
        filas.append({"profesional_id": p.id, "profesional": p.nombre, "color": p.color,
                      "sin_horario": h is None, "horario_propio": bool(h and h.koibox_id is None), "dias": celdas, "horas_semana": round(total_turno / 60, 1),
                      "ocupacion_pct": round(total_ocupado / total_turno * 100) if total_turno else None})
    return {"semana": num_semana, "anio": anio, "dias": [d.isoformat() for d in dias], "profesionales": filas}


class DatosProfesional(BaseModel):
    activa: bool


@router.patch("/profesionales/{profesional_id}")
def cambiar_profesional(profesional_id: int, d: DatosProfesional, _: Quien = Depends(permiso("horarios_editar")),
                        s: Session = Depends(sesion)) -> dict:
    """Dar de baja (o volver a dar de alta) a una profesional que ya no trabaja en el centro. No se borra:
    sus citas y ventas pasadas siguen a su nombre y las cifras cuadran. La copia de Koibox no la reactiva."""
    p = s.get(Profesional, profesional_id)
    if p is None:
        raise HTTPException(404, "No existe")
    p.activa = d.activa
    s.commit()
    return {"id": p.id, "koibox_id": p.koibox_id, "nombre": p.nombre, "color": p.color, "activa": p.activa}


# --- Edición (administración) -----------------------------------------------------

TIPOS_AUSENCIA = ("vacaciones", "asuntos", "baja", "otro")
MAX_TURNOS_DIA = 4
MAX_SEMANAS = 104


class DatosSemana(BaseModel):
    fecha: date  # cualquier día de la semana que se edita
    # {"lunes": [["09:00", "14:00"], ["16:00", "20:00"]], ...}: varios turnos por día = horario partido
    tramos: dict[str, list[list[str]]]
    semanas: int = 1  # cuántas semanas seguidas lleva este mismo horario (1 = solo esta)
    # Semanas concretas del año (1–53), p. ej. [1, 3, 8]: cada una es la primera que cae desde la semana editada
    # (si ya pasó este año, la del año siguiente). Si se dan, `semanas` se ignora; la semana editada se incluye
    # salvo que `incluir_actual` sea false.
    numeros_semana: list[int] | None = None
    incluir_actual: bool = True


def _limpiar_tramos(tramos: dict[str, list[list[str]]]) -> dict[str, list[list[str]]]:
    limpio: dict[str, list[list[str]]] = {}
    for dia in DIAS:
        lista = []
        for t in tramos.get(dia) or []:
            if len(t) != 2 or not re.fullmatch(r"\d{1,2}:\d{2}", t[0] or "") or not re.fullmatch(r"\d{1,2}:\d{2}", t[1] or ""):
                raise HTTPException(400, f"{dia.capitalize()}: usa horas con formato 09:00")
            a, b = _min(t[0]), _min(t[1])
            if a is None or b is None or a >= 24 * 60 or b > 24 * 60 or a >= b:
                raise HTTPException(400, f"{dia.capitalize()}: el turno {t[0]}–{t[1]} no tiene sentido (la salida va después de la entrada)")
            lista.append((a, b))
        lista.sort()
        for (a1, b1), (a2, b2) in zip(lista, lista[1:]):
            if a2 < b1:
                raise HTTPException(400, f"{dia.capitalize()}: dos turnos se pisan ({_hhmm_min(a1)}–{_hhmm_min(b1)} y {_hhmm_min(a2)}–{_hhmm_min(b2)})")
        if len(lista) > MAX_TURNOS_DIA:
            raise HTTPException(400, f"{dia.capitalize()}: como mucho {MAX_TURNOS_DIA} turnos al día")
        if lista:
            limpio[dia] = [[_hhmm_min(a), _hhmm_min(b)] for a, b in lista]
    return limpio


@router.put("/horarios/profesional/{profesional_id}")
def guardar_semana(profesional_id: int, d: DatosSemana, _: Quien = Depends(permiso("horarios_editar")),
                   s: Session = Depends(sesion)) -> dict:
    """Escribe los turnos de una profesional para una semana y, si se pide, para las siguientes (repetir).
    Una semana sin ningún turno es «libra toda la semana». No cambia las semanas anteriores."""
    p = s.get(Profesional, profesional_id)
    if p is None:
        raise HTTPException(404, "No existe esa profesional")
    if not 1 <= d.semanas <= MAX_SEMANAS:
        raise HTTPException(400, f"Repite entre 1 y {MAX_SEMANAS} semanas")
    tramos = _limpiar_tramos(d.tramos)
    lunes = d.fecha - timedelta(days=d.fecha.weekday())
    existentes = list(s.scalars(select(Horario).where(Horario.profesional_id == p.id, Horario.koibox_id.is_(None))))
    if d.numeros_semana:
        lunes_de = []
        for n in sorted(set(d.numeros_semana)):
            lunes_n = None
            for anio_n in (lunes.isocalendar()[0], lunes.isocalendar()[0] + 1):
                try:
                    cand = date.fromisocalendar(anio_n, n, 1)
                except ValueError:
                    continue
                if cand >= lunes:
                    lunes_n = cand
                    break
            if lunes_n is None:
                raise HTTPException(400, f"La semana {n} no existe (usa de 1 a 53)")
            lunes_de.append(lunes_n)
        if d.incluir_actual and lunes not in lunes_de:
            lunes_de.append(lunes)
        lunes_de.sort()
    else:
        lunes_de = [lunes + timedelta(weeks=i) for i in range(d.semanas)]
    for l in lunes_de:
        anio, num, _d = l.isocalendar()
        fila = next((h for h in existentes if _num(h.anio) == anio and _num(h.semana) == num), None)
        if fila is None:
            fila = Horario(profesional_id=p.id, anio=str(anio), semana=f"{num:02d}")
            s.add(fila)
        fila.tramos = tramos
    s.commit()
    return {"ok": True, "desde": lunes_de[0].isoformat(), "hasta": (lunes_de[-1] + timedelta(days=6)).isoformat(),
            "semanas": len(lunes_de), "lunes": [x.isoformat() for x in lunes_de]}


class DatosPlantilla(BaseModel):
    nombre: str
    tramos: dict[str, list[list[str]]]


@router.get("/horarios/plantillas")
def listar_plantillas(s: Session = Depends(sesion)) -> list[dict]:
    return [{"id": p.id, "nombre": p.nombre, "tramos": p.tramos}
            for p in s.scalars(select(HorarioPlantilla).order_by(HorarioPlantilla.nombre))]


@router.post("/horarios/plantillas")
def guardar_plantilla(d: DatosPlantilla, _: Quien = Depends(permiso("horarios_editar")), s: Session = Depends(sesion)) -> dict:
    """Guarda un horario semanal con nombre para repetirlo a futuro. Mismo nombre = lo actualiza."""
    nombre = d.nombre.strip()[:80]
    if not nombre:
        raise HTTPException(400, "Ponle un nombre al horario")
    tramos = _limpiar_tramos(d.tramos)
    p = s.scalar(select(HorarioPlantilla).where(HorarioPlantilla.nombre == nombre))
    if p is None:
        p = HorarioPlantilla(nombre=nombre)
        s.add(p)
    p.tramos = tramos
    s.commit()
    return {"id": p.id, "nombre": p.nombre, "tramos": p.tramos}


@router.delete("/horarios/plantillas/{plantilla_id}")
def borrar_plantilla(plantilla_id: int, _: Quien = Depends(permiso("horarios_editar")), s: Session = Depends(sesion)) -> dict:
    p = s.get(HorarioPlantilla, plantilla_id)
    if p is None:
        raise HTTPException(404, "No existe")
    s.delete(p)
    s.commit()
    return {"ok": True}


class DatosAusencia(BaseModel):
    profesional_id: int
    desde: date
    hasta: date
    tipo: Literal["vacaciones", "asuntos", "baja", "otro"] = "vacaciones"
    nota: str = ""


def _ausencia(a: Ausencia, nombre: str = "") -> dict:
    return {"id": a.id, "profesional_id": a.profesional_id, "profesional": nombre, "desde": a.desde.isoformat(),
            "hasta": a.hasta.isoformat(), "tipo": a.tipo, "nota": a.nota}


@router.get("/ausencias")
def listar_ausencias(desde: date | None = None, hasta: date | None = None, s: Session = Depends(sesion)) -> list[dict]:
    desde = desde or date.today()
    consulta = select(Ausencia, Profesional.nombre).join(Profesional, Profesional.id == Ausencia.profesional_id).where(
        Ausencia.hasta >= desde).order_by(Ausencia.desde)
    if hasta:
        consulta = consulta.where(Ausencia.desde <= hasta)
    return [_ausencia(a, n) for a, n in s.execute(consulta)]


@router.post("/ausencias")
def crear_ausencia(d: DatosAusencia, _: Quien = Depends(permiso("horarios_editar")), s: Session = Depends(sesion)) -> dict:
    """Marca días de vacaciones (u otra ausencia). Avisa de las citas que ya tiene esa profesional en esas fechas:
    no se mueven solas, hay que cambiarlas a otra empleada o avisar a la clienta."""
    if s.get(Profesional, d.profesional_id) is None:
        raise HTTPException(404, "No existe esa profesional")
    if d.hasta < d.desde:
        raise HTTPException(400, "El último día no puede ser anterior al primero")
    if (d.hasta - d.desde).days > 366:
        raise HTTPException(400, "Una ausencia no puede pasar de un año")
    a = Ausencia(profesional_id=d.profesional_id, desde=d.desde, hasta=d.hasta, tipo=d.tipo, nota=d.nota.strip()[:200])
    s.add(a)
    citas = [c for c in s.scalars(select(Cita).options(selectinload(Cita.estado)).where(
        Cita.profesional_id == d.profesional_id, Cita.fecha >= d.desde, Cita.fecha <= d.hasta,
        Cita.borrada_en_koibox.is_(False))) if not (c.estado and NO_OCUPA.search(c.estado.nombre or ""))]
    s.commit()
    return {**_ausencia(a), "citas_afectadas": len(citas),
            "fechas_con_citas": sorted({c.fecha.isoformat() for c in citas})}


@router.delete("/ausencias/{ausencia_id}")
def borrar_ausencia(ausencia_id: int, _: Quien = Depends(permiso("horarios_editar")), s: Session = Depends(sesion)) -> dict:
    a = s.get(Ausencia, ausencia_id)
    if a is None:
        raise HTTPException(404, "No existe")
    s.delete(a)
    s.commit()
    return {"ok": True}
